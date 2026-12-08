from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Movimiento, ubicacion_tienda
from .servicios import registrar_movimiento
from .testutils import crear_lote_con_stock, crear_producto, crear_usuario

M = Movimiento.Motivo


class HistorialMovimientosTests(TestCase):
    def setUp(self):
        self.administrador = crear_usuario("admin-inventario")
        self.sin_permisos = crear_usuario("otro-usuario", superusuario=False)
        self.producto = crear_producto("Producto historial")
        self.lote = crear_lote_con_stock(self.producto, 20, self.administrador)
        self.tienda = ubicacion_tienda()
        self.client.force_login(self.administrador)

    def salida(self, cantidad=1, motivo=M.VENTA, **extra):
        return registrar_movimiento(
            tipo="salida", producto=self.producto, lote=self.lote, cantidad=cantidad,
            responsable=self.administrador, motivo=motivo, origen=self.tienda, **extra,
        )[0]

    def test_historial_en_orden_cronologico_inverso(self):
        salida = self.salida(1, M.MERMA, observaciones="Producto dañado")
        Movimiento.objects.filter(tipo="entrada").update(fecha=timezone.now() - timedelta(days=1))
        respuesta = self.client.get(reverse("historial_movimientos"))
        movimientos = list(respuesta.context["page_obj"].object_list)
        self.assertEqual([m["tipo"] for m in movimientos], ["salida", "entrada"])
        self.assertEqual(movimientos[0]["responsable_texto"], self.administrador.username)
        self.assertEqual(movimientos[0]["categoria_texto"], "Cuidado")
        self.assertEqual(movimientos[0]["motivo_texto"], "Merma")
        self.assertEqual(movimientos[0]["observaciones_texto"], "Producto dañado")
        self.assertEqual(movimientos[0]["movimiento_id"], salida.pk)

    def test_filtros_paginacion_y_exportacion_csv(self):
        for _ in range(26):
            registrar_movimiento(
                tipo="entrada", producto=self.producto, lote=self.lote, cantidad=1,
                responsable=self.administrador, motivo=M.COMPRA, destino=self.tienda,
            )
        self.salida()
        filtros = {
            "tipo": "salida",
            "producto": str(self.producto.pk),
            "categoria": str(self.producto.categoria.pk),
            "lote": self.lote.identificador,
            "fecha_desde": timezone.localdate().isoformat(),
            "fecha_hasta": timezone.localdate().isoformat(),
        }
        respuesta = self.client.get(reverse("historial_movimientos"), filtros)
        self.assertEqual(respuesta.context["total_movimientos"], 1)
        self.assertEqual(respuesta.context["page_obj"][0]["tipo"], "salida")

        pagina_dos = self.client.get(reverse("historial_movimientos"), {"page": 2})
        self.assertEqual(pagina_dos.context["total_movimientos"], 28)
        self.assertEqual(pagina_dos.context["page_obj"].number, 2)
        self.assertEqual(len(pagina_dos.context["page_obj"]), 3)

        exportacion = self.client.get(reverse("exportar_historial_movimientos"), filtros)
        contenido_bytes = b"".join(exportacion.streaming_content)
        contenido = contenido_bytes.decode("utf-8-sig")
        self.assertEqual(exportacion.status_code, 200)
        self.assertTrue(contenido_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn("Tipo de movimiento;Fecha/Hora", contenido)
        self.assertIn("\r\n", contenido)
        for texto in ("Usuario Responsable", "Categoría", "Motivo", "Venta", "Observaciones", "Salida"):
            self.assertIn(texto, contenido)
        self.assertNotIn("Entrada", contenido)

    def test_el_filtro_incluye_traslados(self):
        from .models import ubicacion_peluqueria
        registrar_movimiento(
            tipo="traslado", producto=self.producto, lote=self.lote, cantidad=2,
            responsable=self.administrador, motivo=M.TRASLADO_INTERNO,
            origen=self.tienda, destino=ubicacion_peluqueria(),
        )
        respuesta = self.client.get(reverse("historial_movimientos"), {"tipo": "traslado"})
        self.assertEqual(respuesta.context["total_movimientos"], 1)
        fila = respuesta.context["page_obj"][0]
        self.assertEqual((fila["origen_texto"], fila["destino_texto"]), ("Tienda", "Peluquería"))

    def test_movimientos_registrados_usan_el_usuario_de_sesion(self):
        url = reverse("movimiento_nuevo")
        datos = {
            "tipo": "salida", "submission_key": uuid4(), "producto": self.producto.pk,
            "lote": self.lote.pk, "cantidad": 2, "motivo": M.VENTA, "origen": self.tienda.pk,
            "responsable": self.sin_permisos.pk,
        }
        self.assertRedirects(self.client.post(url, datos), reverse("movimientos"))
        self.assertEqual(Movimiento.objects.filter(tipo="salida").get().responsable, self.administrador)

    def test_historial_requiere_sesion(self):
        self.client.logout()
        respuesta = self.client.get(reverse("historial_movimientos"))
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn("/login/", respuesta["Location"])

    def test_usuario_sin_permisos_no_ve_historial_ni_movimientos(self):
        self.client.force_login(self.sin_permisos)
        for nombre in ("historial_movimientos", "movimientos", "exportar_historial_movimientos"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 403, nombre)
