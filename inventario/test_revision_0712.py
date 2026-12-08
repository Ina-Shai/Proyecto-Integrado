"""Pruebas de los ajustes pedidos en la revisión del 07/12/2026."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from cuentas.models import Cuenta

from .models import Categoria, Lote, Marca, Movimiento, Ubicacion, normalizar_nombre
from .testutils import crear_producto, crear_usuario


class NormalizacionNombresTests(TestCase):
    def test_normaliza_tildes_mayusculas_y_simbolos(self):
        self.assertEqual(normalizar_nombre("Shampoo  LOREnzo. Rivera"), "shampoo lorenzo rivera")
        self.assertEqual(normalizar_nombre("Acondicionador Ñandú"), normalizar_nombre("acondicionador nandu!"))

    def test_categoria_duplicada_con_otro_formato_se_rechaza(self):
        usuario = crear_usuario()
        Categoria.objects.create(nombre="Cuidado Capilar")
        self.client.force_login(usuario)
        r = self.client.post(reverse("categoria_rapida"), {"nombre": "  cuidado   CAPILAR. "})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Categoria.objects.count(), 1)

    def test_producto_duplicado_se_rechaza(self):
        usuario = crear_usuario()
        marca = Marca.objects.create(nombre="Etnika")
        crear_producto("Shampoo Rizos", marca=marca, formato="Botella")
        self.client.force_login(usuario)
        r = self.client.post(reverse("producto_create"), {
            "nombre": "SHAMPOO  rizos.", "marca": marca.pk, "categoria": Categoria.objects.first().pk,
            "formato": "botella", "precio_venta": 1000, "stock_minimo": 1, "esta_activo": "on",
        })
        self.assertContains(r, "Ya existe este producto")


class ValidacionNumericaTests(TestCase):
    def test_precio_y_stock_minimo_negativos_se_rechazan(self):
        usuario = crear_usuario()
        self.client.force_login(usuario)
        categoria = Categoria.objects.create(nombre="Cuidado")
        r = self.client.post(reverse("producto_create"), {
            "nombre": "Mascarilla", "categoria": categoria.pk, "precio_venta": -3000, "stock_minimo": -1,
            "contenido_neto": -5, "esta_activo": "on",
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["form"].errors.keys() >= {"precio_venta", "stock_minimo", "contenido_neto"}, True)


class AltaRapidaYStockInicialTests(TestCase):
    def test_alta_rapida_de_categoria_y_marca(self):
        self.client.force_login(crear_usuario())
        r = self.client.post(reverse("categoria_rapida"), {"nombre": "Tratamientos"})
        self.assertEqual(r.json()["nombre"], "Tratamientos")
        r = self.client.post(reverse("marca_rapida"), {"nombre": "Etnika"})
        self.assertTrue(Marca.objects.filter(nombre="Etnika").exists())
        self.assertEqual(r.status_code, 200)

    def test_alta_rapida_exige_permiso(self):
        usuario = crear_usuario("sinpermiso", superusuario=False)
        self.client.force_login(usuario)
        r = self.client.post(reverse("marca_rapida"), {"nombre": "Otra"})
        self.assertEqual(r.status_code, 403)

    def test_producto_nuevo_con_stock_inicial_crea_lote_y_movimiento(self):
        usuario = crear_usuario()
        self.client.force_login(usuario)
        categoria = Categoria.objects.create(nombre="Cuidado")
        tienda = Ubicacion.objects.get(nombre="Tienda")
        r = self.client.post(reverse("producto_create"), {
            "nombre": "Crema de peinar", "categoria": categoria.pk, "precio_venta": 5000, "stock_minimo": 2,
            "esta_activo": "on", "stock_inicial": 7, "ubicacion_inicial": tienda.pk,
        })
        self.assertEqual(r.status_code, 302)
        lote = Lote.objects.get()
        self.assertEqual(lote.existencias, 7)
        self.assertEqual(Movimiento.objects.get().motivo, Movimiento.Motivo.APERTURA)

    def test_crear_producto_vuelve_al_formulario_de_mercaderia(self):
        self.client.force_login(crear_usuario())
        categoria = Categoria.objects.create(nombre="Cuidado")
        destino = reverse("lotes_create")
        r = self.client.post(reverse("producto_create"), {
            "nombre": "Aceite", "categoria": categoria.pk, "precio_venta": 100, "stock_minimo": 1,
            "esta_activo": "on", "next": destino,
        })
        self.assertTrue(r["Location"].startswith(destino + "?producto="))

    def test_next_externo_se_ignora(self):
        self.client.force_login(crear_usuario())
        categoria = Categoria.objects.create(nombre="Cuidado")
        r = self.client.post(reverse("producto_create"), {
            "nombre": "Aceite", "categoria": categoria.pk, "precio_venta": 100, "stock_minimo": 1,
            "esta_activo": "on", "next": "https://malo.example/x",
        })
        self.assertEqual(r["Location"], reverse("producto_list"))


class CreacionUsuarioConClaveTests(TestCase):
    def test_usuario_nuevo_puede_ingresar_con_la_clave_definida(self):
        admin = crear_usuario("jefa")
        self.client.force_login(admin)
        from cuentas.forms import roles_sistema_asignables

        rol = roles_sistema_asignables().first()
        datos = {
            "nombre": "María", "apellidos": "Torres", "correo": "maria@example.com", "username": "maria.torres",
            "rol": rol.pk, "password1": "Clave-Segura-2026", "password2": "Clave-Segura-2026", "activo": "on",
        }
        r = self.client.post(reverse("crear_usuario"), datos)
        self.assertEqual(r.status_code, 302)
        usuario = get_user_model().objects.get(username="maria.torres")
        self.assertTrue(usuario.check_password("Clave-Segura-2026"))
        self.assertTrue(Cuenta.objects.get(usuario=usuario).correo_verificado)

    def test_claves_distintas_se_rechazan(self):
        self.client.force_login(crear_usuario("jefa"))
        from cuentas.forms import roles_sistema_asignables

        rol = roles_sistema_asignables().first()
        r = self.client.post(reverse("crear_usuario"), {
            "nombre": "Ana", "apellidos": "Pérez", "correo": "ana@example.com", "username": "ana.perez",
            "rol": rol.pk, "password1": "Clave-Segura-2026", "password2": "otra", "activo": "on",
        })
        self.assertContains(r, "no coinciden")
        self.assertFalse(get_user_model().objects.filter(username="ana.perez").exists())

    def test_nombre_de_usuario_repetido_da_mensaje_claro(self):
        self.client.force_login(crear_usuario("jefa"))
        from cuentas.forms import roles_sistema_asignables

        rol = roles_sistema_asignables().first()
        r = self.client.post(reverse("crear_usuario"), {
            "nombre": "Ana", "apellidos": "Pérez", "correo": "ana@example.com", "username": "jefa",
            "rol": rol.pk, "password1": "Clave-Segura-2026", "password2": "Clave-Segura-2026", "activo": "on",
        })
        self.assertContains(r, "ya está en uso")


class ExportarBitacoraTests(TestCase):
    def test_exporta_csv(self):
        self.client.force_login(crear_usuario())
        r = self.client.get(reverse("exportar_bitacora"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r["Content-Type"])


class FlujoTresInventariosTests(TestCase):
    """Escenario descrito por la Product Owner: general = tienda + peluquería."""

    def test_general_tienda_y_peluqueria(self):
        from .models import ubicacion_peluqueria, ubicacion_tienda
        from .servicios import registrar_entrada_con_lote, registrar_movimiento
        from .testutils import crear_usuario

        usuario = crear_usuario()
        tienda, pelu = ubicacion_tienda(), ubicacion_peluqueria()
        rizos = crear_producto("Shampoo Rizos Dorados")
        romani = crear_producto("Shampoo Giorgio Romani")
        mov, _ = registrar_entrada_con_lote(producto=rizos, cantidad=10, destino=tienda, responsable=usuario)
        registrar_movimiento(tipo="traslado", producto=rizos, lote=mov.lote, cantidad=2, responsable=usuario,
                             motivo=Movimiento.Motivo.TRASLADO_INTERNO, origen=tienda, destino=pelu)
        registrar_entrada_con_lote(producto=romani, cantidad=10, destino=pelu, responsable=usuario)

        self.client.force_login(usuario)
        r = self.client.get(reverse("inventario"))
        general = {p.nombre: p.stock for p in r.context["productos_general"]}
        en_tienda = {p.nombre: p.stock_tienda for p in r.context["productos_tienda"]}
        en_pelu = {p.nombre: p.stock_peluqueria for p in r.context["productos_peluqueria"]}
        self.assertEqual(general, {"Shampoo Rizos Dorados": 10, "Shampoo Giorgio Romani": 10})
        self.assertEqual(en_tienda, {"Shampoo Rizos Dorados": 8})
        self.assertEqual(en_pelu, {"Shampoo Rizos Dorados": 2, "Shampoo Giorgio Romani": 10})


class StockMinimoPorUbicacionTests(TestCase):
    def setUp(self):
        from .models import ubicacion_peluqueria, ubicacion_tienda

        self.usuario = crear_usuario()
        self.tienda, self.pelu = ubicacion_tienda(), ubicacion_peluqueria()

    def _con_stock(self, producto, en_tienda=0, en_pelu=0):
        from .servicios import registrar_entrada_con_lote

        if en_tienda:
            registrar_entrada_con_lote(producto=producto, cantidad=en_tienda, destino=self.tienda, responsable=self.usuario)
        if en_pelu:
            registrar_entrada_con_lote(producto=producto, cantidad=en_pelu, destino=self.pelu, responsable=self.usuario)

    def test_estado_se_calcula_por_ubicacion(self):
        p = crear_producto("Shampoo", stock_minimo=5, stock_minimo_peluqueria=3)
        self._con_stock(p, en_tienda=8, en_pelu=2)
        p = type(p).objects.con_stock().get(pk=p.pk)
        self.assertEqual(p.estado_tienda, "disponible")
        self.assertEqual(p.estado_peluqueria, "stock_bajo")
        self.assertEqual(p.estado, "disponible")  # 10 de 8 mínimas en total

    def test_peluqueria_sin_minimo_no_genera_aviso(self):
        from .models import resumen_alertas_stock

        p = crear_producto("Crema", stock_minimo=2, stock_minimo_peluqueria=0)
        self._con_stock(p, en_tienda=10)
        self.assertEqual(resumen_alertas_stock()["total"], 0)

    def test_resumen_cuenta_agotados_y_bajos_solo_con_historial(self):
        from .models import resumen_alertas_stock

        crear_producto("Nunca tuvo stock")  # sin lotes: no cuenta
        bajo = crear_producto("Stock bajo", stock_minimo=5)
        self._con_stock(bajo, en_tienda=2)
        agotado = crear_producto("Agotado en tienda", stock_minimo=5)
        self._con_stock(agotado, en_tienda=3)
        from .models import Lote
        from .servicios import registrar_movimiento
        registrar_movimiento(tipo="salida", producto=agotado, lote=Lote.objects.get(producto=agotado), cantidad=3,
                             responsable=self.usuario, motivo=Movimiento.Motivo.USO_SALON, origen=self.tienda)
        crear_producto("Solo peluquería", stock_minimo=5)  # nunca en tienda: no se marca agotado
        self.assertEqual(resumen_alertas_stock(), {"agotados": 1, "bajos": 1, "total": 2})

    def test_aviso_en_pantalla_y_lista_de_tienda_muestra_agotados(self):
        p = crear_producto("Agotado en tienda", stock_minimo=5)
        self._con_stock(p, en_tienda=3, en_pelu=4)
        from .servicios import registrar_movimiento
        from .models import Lote
        lote = Lote.objects.filter(producto=p).first()
        registrar_movimiento(tipo="salida", producto=p, lote=lote, cantidad=3, responsable=self.usuario,
                             motivo=Movimiento.Motivo.USO_SALON, origen=self.tienda)
        solo_pelu = crear_producto("Nunca en tienda", stock_minimo=5)
        self._con_stock(solo_pelu, en_pelu=4)
        self.client.force_login(self.usuario)
        r = self.client.get(reverse("inventario"))
        self.assertContains(r, "Hay productos que requieren reposición")
        self.assertContains(r, "estado-sin_stock")
        self.assertIn("Agotado en tienda", [x.nombre for x in r.context["productos_tienda"]])
        self.assertNotIn("Nunca en tienda", [x.nombre for x in r.context["productos_tienda"]])

    def test_formulario_guarda_minimo_de_peluqueria(self):
        self.client.force_login(self.usuario)
        categoria = Categoria.objects.create(nombre="Cuidado")
        self.client.post(reverse("producto_create"), {
            "nombre": "Mascarilla", "categoria": categoria.pk, "precio_venta": 100, "stock_minimo": 4,
            "stock_minimo_peluqueria": 2, "esta_activo": "on",
        })
        from .models import Producto

        self.assertEqual(Producto.objects.get().stock_minimo_peluqueria, 2)
