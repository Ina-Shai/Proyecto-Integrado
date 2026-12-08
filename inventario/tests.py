import threading
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from .models import (
    Lote, Marca, Movimiento, Producto, SaldoLote, Ubicacion, ubicacion_peluqueria, ubicacion_tienda,
)
from .servicios import corregir_movimiento, registrar_movimiento
from .testutils import crear_lote_con_stock, crear_producto, crear_usuario

E, S, T = Movimiento.Tipo.ENTRADA, Movimiento.Tipo.SALIDA, Movimiento.Tipo.TRASLADO
M = Movimiento.Motivo


def saldo(lote, ubicacion):
    s = SaldoLote.objects.filter(lote=lote, ubicacion=ubicacion).first()
    return s.cantidad if s else 0


class SaldosYMovimientosTests(TestCase):
    """RNF01: los saldos y el libro de movimientos coinciden siempre."""

    def setUp(self):
        self.usuario = crear_usuario()
        self.producto = crear_producto()
        self.tienda, self.peluqueria = ubicacion_tienda(), ubicacion_peluqueria()
        self.lote = crear_lote_con_stock(self.producto, 10, self.usuario)

    def mov(self, tipo, cantidad, motivo, **kw):
        return registrar_movimiento(
            tipo=tipo, producto=self.producto, lote=self.lote, cantidad=cantidad,
            responsable=self.usuario, motivo=motivo, **kw,
        )

    def test_diez_mas_cinco_menos_cuatro_da_once(self):
        self.mov(E, 5, M.COMPRA, destino=self.tienda)
        self.mov(S, 4, M.VENTA, origen=self.tienda)
        self.assertEqual(saldo(self.lote, self.tienda), 11)
        self.assertEqual(self.producto.stock, 11)

    def test_salida_mayor_al_saldo_se_rechaza_sin_cambiar_nada(self):
        with self.assertRaises(ValidationError):
            self.mov(S, 11, M.VENTA, origen=self.tienda)
        self.assertEqual(saldo(self.lote, self.tienda), 10)
        self.assertEqual(Movimiento.objects.count(), 1)  # solo la entrada inicial

    def test_cantidades_invalidas_se_rechazan(self):
        for cantidad in (0, -3):
            with self.assertRaises(ValidationError):
                self.mov(S, cantidad, M.VENTA, origen=self.tienda)
        self.assertEqual(saldo(self.lote, self.tienda), 10)

    def test_lote_de_otro_producto_se_rechaza(self):
        otro = crear_producto("Otro producto")
        with self.assertRaises(ValidationError):
            registrar_movimiento(
                tipo=S, producto=otro, lote=self.lote, cantidad=1, responsable=self.usuario,
                motivo=M.VENTA, origen=self.tienda,
            )
        self.assertEqual(saldo(self.lote, self.tienda), 10)

    def test_repetir_el_mismo_envio_no_duplica_el_efecto(self):
        clave = uuid4()
        primero, creado1 = self.mov(S, 2, M.VENTA, origen=self.tienda, idempotency_key=clave)
        segundo, creado2 = self.mov(S, 2, M.VENTA, origen=self.tienda, idempotency_key=clave)
        self.assertTrue(creado1)
        self.assertFalse(creado2)
        self.assertEqual(primero.pk, segundo.pk)
        self.assertEqual(saldo(self.lote, self.tienda), 8)

    def test_traslado_conserva_el_total_y_el_vencimiento(self):
        self.mov(T, 4, M.TRASLADO_INTERNO, origen=self.tienda, destino=self.peluqueria)
        self.assertEqual(saldo(self.lote, self.tienda), 6)
        self.assertEqual(saldo(self.lote, self.peluqueria), 4)
        self.assertEqual(self.producto.stock, 10)
        self.lote.refresh_from_db()
        self.assertIsNotNone(self.lote.fecha_vencimiento)

    def test_traslado_a_mismo_origen_y_destino_se_rechaza(self):
        with self.assertRaises(ValidationError):
            self.mov(T, 1, M.TRASLADO_INTERNO, origen=self.tienda, destino=self.tienda)

    def test_volver_a_venta_exige_confirmar_envase_sellado(self):
        self.mov(T, 4, M.TRASLADO_INTERNO, origen=self.tienda, destino=self.peluqueria)
        with self.assertRaises(ValidationError):
            self.mov(T, 2, M.TRASLADO_INTERNO, origen=self.peluqueria, destino=self.tienda)
        self.mov(
            T, 2, M.TRASLADO_INTERNO, origen=self.peluqueria, destino=self.tienda,
            confirma_envase_sellado=True,
        )
        self.assertEqual(saldo(self.lote, self.peluqueria), 2)

    def test_no_se_vende_un_lote_vencido_ni_sin_fecha(self):
        sin_fecha = crear_lote_con_stock(self.producto, 5, self.usuario, vence_en_dias=None)
        vence_hoy = crear_lote_con_stock(self.producto, 5, self.usuario, vence_en_dias=0)
        vencido = crear_lote_con_stock(self.producto, 5, self.usuario, vence_en_dias=-10)
        for lote in (sin_fecha, vence_hoy, vencido):
            with self.assertRaises(ValidationError):
                registrar_movimiento(
                    tipo=S, producto=self.producto, lote=lote, cantidad=1, responsable=self.usuario,
                    motivo=M.VENTA, origen=self.tienda,
                )
            self.assertEqual(saldo(lote, self.tienda), 5)

    def test_un_lote_sin_fecha_si_permite_registrar_la_entrada_y_la_merma(self):
        sin_fecha = crear_lote_con_stock(self.producto, 5, self.usuario, vence_en_dias=None)
        registrar_movimiento(
            tipo=S, producto=self.producto, lote=sin_fecha, cantidad=2, responsable=self.usuario,
            motivo=M.MERMA, origen=self.tienda, observaciones="Envase dañado",
        )
        self.assertEqual(saldo(sin_fecha, self.tienda), 3)

    def test_merma_exige_observaciones(self):
        with self.assertRaises(ValidationError):
            self.mov(S, 1, M.MERMA, origen=self.tienda, observaciones="   ")

    def test_correccion_registra_el_movimiento_contrario_y_no_se_repite(self):
        salida, _ = self.mov(S, 3, M.VENTA, origen=self.tienda)
        correccion = corregir_movimiento(salida, responsable=self.usuario)
        self.assertEqual(correccion.corrige_a_id, salida.pk)
        self.assertEqual(saldo(self.lote, self.tienda), 10)
        with self.assertRaises(ValidationError):
            corregir_movimiento(salida, responsable=self.usuario)

    def test_los_movimientos_no_se_editan_ni_se_borran(self):
        movimiento = Movimiento.objects.get()
        movimiento.cantidad = 99
        with self.assertRaises(ValidationError):
            movimiento.save()
        with self.assertRaises(ValidationError):
            movimiento.delete()

    def test_no_se_puede_borrar_un_lote_con_movimientos(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.lote.delete()

    def test_el_saldo_nunca_queda_negativo_a_nivel_de_base_de_datos(self):
        from django.db import IntegrityError, transaction
        s = SaldoLote.objects.get(lote=self.lote, ubicacion=self.tienda)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SaldoLote.objects.filter(pk=s.pk).update(cantidad=-1)

    def test_los_saldos_coinciden_con_la_suma_de_movimientos(self):
        self.mov(E, 5, M.COMPRA, destino=self.tienda)
        self.mov(S, 4, M.VENTA, origen=self.tienda)
        self.mov(T, 3, M.TRASLADO_INTERNO, origen=self.tienda, destino=self.peluqueria)
        for ubic in (self.tienda, self.peluqueria):
            entra = sum(m.cantidad for m in Movimiento.objects.filter(lote=self.lote, destino=ubic))
            sale = sum(m.cantidad for m in Movimiento.objects.filter(lote=self.lote, origen=ubic))
            self.assertEqual(saldo(self.lote, ubic), entra - sale)


class SalidasSimultaneasTests(TransactionTestCase):
    """Con saldo 10, dos salidas simultáneas de 6 unidades: una se rechaza y el saldo no queda negativo."""

    def test_dos_salidas_simultaneas(self):
        usuario = crear_usuario()
        producto = crear_producto()
        lote = crear_lote_con_stock(producto, 10, usuario)
        tienda = ubicacion_tienda()
        resultados = []

        def salida():
            try:
                registrar_movimiento(
                    tipo=S, producto=producto, lote=lote, cantidad=6, responsable=usuario,
                    motivo=M.VENTA, origen=tienda,
                )
                resultados.append("ok")
            except ValidationError:
                resultados.append("rechazada")
            finally:
                connection.close()

        hilos = [threading.Thread(target=salida) for _ in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        self.assertEqual(sorted(resultados), ["ok", "rechazada"])
        self.assertEqual(saldo(lote, tienda), 4)


class CodigosAutomaticosTests(TestCase):
    def test_codigo_de_marca_de_tres_letras_y_colision(self):
        a = Marca.objects.create(nombre="Etniker")
        b = Marca.objects.create(nombre="Etnika")
        self.assertEqual(a.codigo, "ETN")
        self.assertEqual(b.codigo, "ETNI")

    def test_sku_usa_el_codigo_de_marca_y_un_correlativo(self):
        marca = Marca.objects.create(nombre="Etniker")
        p1 = crear_producto("Uno", marca=marca)
        p2 = crear_producto("Dos", marca=marca)
        sin_marca = crear_producto("Tres")
        self.assertEqual((p1.codigo, p2.codigo), ("ETN-001", "ETN-002"))
        self.assertTrue(sin_marca.codigo.startswith("GEN-"))

    def test_sku_no_se_reutiliza_aunque_se_archive_el_producto(self):
        marca = Marca.objects.create(nombre="Etniker")
        p1 = crear_producto("Uno", marca=marca)
        p1.esta_activo = False
        p1.save()
        p2 = crear_producto("Dos", marca=marca)
        self.assertNotEqual(p1.codigo, p2.codigo)

    def test_numero_de_lote_automatico_y_distinto(self):
        usuario = crear_usuario()
        producto = crear_producto()
        a = crear_lote_con_stock(producto, 1, usuario)
        b = crear_lote_con_stock(producto, 1, usuario)
        self.assertRegex(a.identificador, r"^L-\d{6}$")
        self.assertNotEqual(a.identificador, b.identificador)

    def test_codigo_de_producto_no_distingue_mayusculas(self):
        from django.db import IntegrityError, transaction
        crear_producto("Uno", codigo="ABC-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            crear_producto("Dos", codigo="abc-1")

    def test_un_producto_nuevo_puede_o_no_tener_codigo_de_barras(self):
        a = crear_producto("Uno", codigo_barras="7801234567890")
        b = crear_producto("Dos")
        self.assertIsNone(b.codigo_barras)
        self.assertEqual(a.codigo_barras, "7801234567890")


class StockDerivadoTests(TestCase):
    def test_stock_y_estado_se_calculan_desde_los_saldos(self):
        usuario = crear_usuario()
        producto = crear_producto(stock_minimo=10)
        self.assertEqual(producto.estado, Producto.Estado.SIN_STOCK)
        crear_lote_con_stock(producto, 5, usuario)
        self.assertEqual(producto.estado, Producto.Estado.STOCK_BAJO)
        crear_lote_con_stock(producto, 8, usuario)
        self.assertEqual(producto.stock, 13)
        self.assertEqual(producto.estado, Producto.Estado.DISPONIBLE)

    def test_archivar_no_depende_del_stock(self):
        usuario = crear_usuario()
        producto = crear_producto()
        crear_lote_con_stock(producto, 5, usuario)
        producto.esta_activo = False
        producto.save()
        producto.refresh_from_db()
        self.assertFalse(producto.esta_activo)
        producto.esta_activo = True
        producto.save()
        self.assertTrue(Producto.objects.get(pk=producto.pk).esta_activo)

    def test_filtro_por_estado_de_stock(self):
        usuario = crear_usuario()
        bajo = crear_producto("Bajo", stock_minimo=10)
        ok = crear_producto("Ok", stock_minimo=10)
        vacio = crear_producto("Vacío", stock_minimo=10)
        crear_lote_con_stock(bajo, 3, usuario)
        crear_lote_con_stock(ok, 30, usuario)
        self.assertEqual(list(Producto.objects.con_estado_stock("stock_bajo")), [bajo])
        self.assertEqual(list(Producto.objects.con_estado_stock("disponible")), [ok])
        self.assertEqual(list(Producto.objects.con_estado_stock("sin_stock")), [vacio])


class PantallasMovimientosTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario()
        self.client.force_login(self.usuario)
        self.producto = crear_producto()
        self.lote = crear_lote_con_stock(self.producto, 10, self.usuario)
        self.tienda = ubicacion_tienda()

    def post(self, **extra):
        datos = {
            "tipo": "salida", "submission_key": uuid4(), "producto": self.producto.pk,
            "lote": self.lote.pk, "cantidad": 2, "motivo": M.VENTA, "origen": self.tienda.pk,
        }
        datos.update(extra)
        return self.client.post(reverse("movimiento_nuevo"), datos)

    def test_formulario_muestra_motivos_traslado_y_ubicaciones(self):
        respuesta = self.client.get(reverse("movimiento_nuevo"))
        self.assertEqual(respuesta.status_code, 200)
        for texto in ("Ajuste de inventario", "Uso en salón", "Merma", "Traslado entre ubicaciones", "Tienda", "Peluquería"):
            self.assertContains(respuesta, texto)
        self.assertContains(respuesta, 'name="submission_key"')

    def test_registrar_salida(self):
        respuesta = self.post()
        self.assertRedirects(respuesta, reverse("movimientos"))
        self.assertEqual(saldo(self.lote, self.tienda), 8)

    def test_doble_envio_descuenta_una_sola_vez(self):
        clave = uuid4()
        self.post(submission_key=clave)
        self.post(submission_key=clave)
        self.assertEqual(saldo(self.lote, self.tienda), 8)
        self.assertEqual(Movimiento.objects.filter(tipo="salida").count(), 1)

    def test_salida_excesiva_muestra_el_motivo_y_no_cambia_el_saldo(self):
        respuesta = self.post(cantidad=11)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Stock insuficiente")
        self.assertEqual(saldo(self.lote, self.tienda), 10)

    def test_merma_sin_observaciones_se_rechaza(self):
        respuesta = self.post(motivo=M.MERMA)
        self.assertContains(respuesta, "Ingresa las observaciones de la merma.")
        self.assertEqual(saldo(self.lote, self.tienda), 10)

    def test_registrar_traslado_por_pantalla(self):
        respuesta = self.post(
            tipo="traslado", motivo=M.TRASLADO_INTERNO, destino=ubicacion_peluqueria().pk, cantidad=4,
        )
        self.assertRedirects(respuesta, reverse("movimientos"))
        self.assertEqual(saldo(self.lote, ubicacion_peluqueria()), 4)

    def test_alta_de_mercaderia_crea_lote_y_entrada(self):
        respuesta = self.client.post(reverse("lotes_create"), {
            "submission_key": uuid4(), "producto": self.producto.pk, "destino": self.tienda.pk,
            "cantidad": 7, "motivo": M.COMPRA, "fecha_vencimiento": "2030-01-01",
            "codigo_fabricante": "FAB-9", "costo_unitario": "1500",
        })
        self.assertRedirects(respuesta, reverse("lotes"))
        nuevo = Lote.objects.exclude(pk=self.lote.pk).get()
        self.assertEqual(nuevo.codigo_fabricante, "FAB-9")
        self.assertEqual(saldo(nuevo, self.tienda), 7)
        self.assertTrue(nuevo.identificador.startswith("L-"))

    def test_listados_cargan(self):
        for nombre in ("inventario", "producto_list", "lotes", "alertas", "historial_movimientos", "inicio"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 200, nombre)

    def test_corregir_desde_el_historial(self):
        self.post()
        movimiento = Movimiento.objects.get(tipo="salida")
        respuesta = self.client.post(reverse("corregir_movimiento", args=[movimiento.pk]))
        self.assertRedirects(respuesta, reverse("historial_movimientos"))
        self.assertEqual(saldo(self.lote, self.tienda), 10)

    def test_historial_y_exportacion_muestran_motivo_y_observaciones(self):
        self.post(motivo=M.MERMA, observaciones="Envase dañado", cantidad=1)
        respuesta = self.client.get(reverse("historial_movimientos"))
        self.assertContains(respuesta, "Envase dañado")
        exportacion = self.client.get(reverse("exportar_historial_movimientos"))
        contenido = b"".join(exportacion.streaming_content).decode("utf-8-sig")
        self.assertIn("Merma", contenido)
        self.assertIn("Origen", contenido)


class ProductoPantallaTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario()
        self.client.force_login(self.usuario)

    def test_crear_producto_asigna_sku_automatico(self):
        marca = Marca.objects.create(nombre="Etniker")
        categoria = crear_producto("auxiliar").categoria
        respuesta = self.client.post(reverse("producto_create"), {
            "nombre": "Crema de peinar", "marca": marca.pk, "categoria": categoria.pk,
            "stock_minimo": 5, "esta_activo": "on",
        })
        self.assertRedirects(respuesta, reverse("producto_list"))
        self.assertEqual(Producto.objects.get(nombre="Crema de peinar").codigo, "ETN-001")

    def test_la_lista_pagina_de_a_25(self):
        for i in range(30):
            crear_producto(f"Producto {i:02d}")
        respuesta = self.client.get(reverse("producto_list"))
        self.assertEqual(len(respuesta.context["productos"]), 25)

    def test_crear_marca_genera_codigo(self):
        respuesta = self.client.post(reverse("marca_create"), {"nombre": "Skala"})
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(Marca.objects.get(nombre="Skala").codigo, "SKA")
        respuesta = self.client.post(reverse("marca_create"), {"nombre": "skala"})
        self.assertContains(respuesta, "Ya existe una marca")
