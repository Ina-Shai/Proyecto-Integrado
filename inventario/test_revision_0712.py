"""Pruebas de los ajustes pedidos en la revisión del 07/12/2026."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from cuentas.models import Cuenta

from .models import Categoria, Lote, Marca, Movimiento, Ubicacion, normalizar_nombre
from .testutils import crear_lote_con_stock, crear_producto, crear_usuario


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
        self.assertEqual(r.json()["nombre"], "TRATAMIENTOS")
        r = self.client.post(reverse("marca_rapida"), {"nombre": "Etnika"})
        self.assertTrue(Marca.objects.filter(nombre="ETNIKA").exists())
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


class FichaProductoYReportesTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario()
        self.client.force_login(self.usuario)

    def _png(self):
        import io

        from PIL import Image

        b = io.BytesIO()
        Image.new("RGB", (1600, 1200), (200, 30, 30)).save(b, format="PNG")
        b.seek(0)
        b.name = "foto.png"
        return b

    def test_sube_imagen_y_se_sirve_reducida(self):
        from .models import Producto

        categoria = Categoria.objects.create(nombre="Cuidado")
        r = self.client.post(reverse("producto_create"), {
            "nombre": "Con foto", "categoria": categoria.pk, "precio_venta": 100, "stock_minimo": 1,
            "esta_activo": "on", "descripcion": "Una crema", "modo_uso": "Aplicar", "composicion": "WATER, ALOE",
            "imagen": self._png(),
        })
        self.assertEqual(r.status_code, 302)
        p = Producto.objects.get()
        self.assertTrue(p.tiene_imagen)
        img = self.client.get(reverse("producto_imagen", args=[p.pk]))
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img["Content-Type"], "image/webp")
        from io import BytesIO

        from PIL import Image

        self.assertLessEqual(max(Image.open(BytesIO(img.content)).size), 900)
        ficha = self.client.get(reverse("producto_detalle", args=[p.pk]))
        self.assertContains(ficha, "WATER, ALOE")

    def test_archivo_que_no_es_imagen_se_rechaza(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile

        categoria = Categoria.objects.create(nombre="Cuidado")
        r = self.client.post(reverse("producto_create"), {
            "nombre": "Falso", "categoria": categoria.pk, "precio_venta": 100, "stock_minimo": 1,
            "esta_activo": "on", "imagen": SimpleUploadedFile("x.png", b"no soy una imagen"),
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn("imagen", r.context["form"].errors)

    def test_reportes_xlsx_y_csv(self):
        import io

        import openpyxl

        from .models import ubicacion_tienda
        from .testutils import crear_lote_con_stock

        p = crear_producto("=CMD()", stock_minimo=2)
        crear_lote_con_stock(p, 5, self.usuario)
        for nombre in ("exportar_productos", "exportar_inventario", "exportar_lotes"):
            x = self.client.get(reverse(nombre))
            self.assertEqual(x.status_code, 200, nombre)
            libro = openpyxl.load_workbook(io.BytesIO(x.content))
            filas = list(libro.active.iter_rows(values_only=True))
            self.assertGreaterEqual(len(filas), 2, nombre)
            self.assertNotIn("=CMD()", [c for f in filas for c in f])  # neutralizada
            c = self.client.get(reverse(nombre), {"formato": "csv"})
            self.assertIn("text/csv", c["Content-Type"])

    def test_reportes_exigen_permiso(self):
        self.client.force_login(crear_usuario("sin", superusuario=False))
        for nombre in ("exportar_productos", "exportar_inventario", "exportar_lotes"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 403)


class ParametrosAlertasTests(TestCase):
    def setUp(self):
        self.admin = crear_usuario("jefa")
        self.client.force_login(self.admin)

    def test_valores_por_defecto_conservan_los_textos(self):
        from datetime import date, timedelta

        from .servicios_vencimientos import clasificar_vencimiento

        hoy = date(2026, 12, 7)
        self.assertEqual(clasificar_vencimiento(hoy + timedelta(days=30), hoy)["estado"], "Por vencer · dentro de 30 días")
        self.assertEqual(clasificar_vencimiento(hoy + timedelta(days=151), hoy)["estado"], "Vigente · después de 5 meses")

    def test_cambiar_plazos_cambia_la_clasificacion_y_queda_en_bitacora(self):
        from datetime import date, timedelta

        from cuentas.models import Bitacora

        from .servicios_vencimientos import clasificar_vencimiento, obtener_umbrales

        r = self.client.post(reverse("parametros"), {"dias_alerta_1": 15, "dias_alerta_2": 45, "dias_alerta_3": 100})
        self.assertEqual(r.status_code, 302)
        hoy = date(2026, 12, 7)
        self.assertEqual(clasificar_vencimiento(hoy + timedelta(days=20), hoy, obtener_umbrales())["tipo"], "tres_meses")
        self.assertEqual(clasificar_vencimiento(hoy + timedelta(days=101), hoy, obtener_umbrales())["tipo"], "vigente")
        self.assertTrue(Bitacora.objects.filter(accion="actualizar_parametros").exists())
        self.assertContains(self.client.get(reverse("alertas")), "dentro de 15 días")

    def test_plazos_desordenados_se_rechazan(self):
        r = self.client.post(reverse("parametros"), {"dias_alerta_1": 60, "dias_alerta_2": 45, "dias_alerta_3": 100})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "de menor a mayor")

    def test_solo_administradores(self):
        self.client.force_login(crear_usuario("operador2", superusuario=False))
        self.assertEqual(self.client.get(reverse("parametros")).status_code, 403)


class ContenidoYMayusculasTests(TestCase):
    def setUp(self):
        from .models import UnidadMedida

        self.client.force_login(crear_usuario())
        self.categoria = Categoria.objects.create(nombre="TRATAMIENTO")
        self.marca = Marca.objects.create(nombre="ETNIKER")
        self.g = UnidadMedida.objects.get_or_create(nombre="Gramo", defaults={"simbolo": "g"})[0]
        self.kg = UnidadMedida.objects.get_or_create(nombre="Kilogramo", defaults={"simbolo": "kg"})[0]

    def _post(self, **extra):
        datos = {"nombre": "Tratamiento Caribe", "marca": self.marca.pk, "categoria": self.categoria.pk,
                 "precio_venta": 1000, "stock_minimo": 1, "esta_activo": "on"}
        datos.update(extra)
        return self.client.post(reverse("producto_create"), datos)

    def test_conversion_de_unidades(self):
        from decimal import Decimal

        from .contenido import normalizar_contenido

        self.assertEqual(normalizar_contenido(Decimal(1000), "g"), (Decimal(1), "kg"))
        self.assertEqual(normalizar_contenido(Decimal("0.5"), "kg"), (Decimal(500), "g"))
        self.assertEqual(normalizar_contenido(Decimal(1500), "ml"), (Decimal("1.5"), "l"))
        self.assertEqual(normalizar_contenido(Decimal(300), "ml"), (Decimal(300), "ml"))

    def test_producto_se_guarda_en_mayusculas_y_con_contenido_normalizado(self):
        r = self._post(subcategoria="hidratación", formato="pote", contenido_neto=1000, unidad_medida=self.g.pk)
        self.assertEqual(r.status_code, 302)
        from .models import Producto

        p = Producto.objects.get()
        self.assertEqual((p.nombre, p.subcategoria, p.formato), ("TRATAMIENTO CARIBE", "HIDRATACIÓN", "POTE"))
        self.assertEqual((p.contenido_neto, p.unidad_medida.simbolo), (1, "kg"))
        self.assertEqual(p.contenido_texto, "1 kg (pote)")

    def test_mismo_producto_en_otra_unidad_o_con_contenido_en_el_nombre_se_rechaza(self):
        crear_producto("TRATAMIENTO CARIBE 1KL", marca=self.marca, categoria=self.categoria,
                       contenido_neto=1, unidad_medida=self.kg)
        r = self._post(contenido_neto=1000, unidad_medida=self.g.pk)
        self.assertContains(r, "Ya existe este producto")
        r = self._post(nombre="tratamiento caribe 1 kg", contenido_neto=1, unidad_medida=self.kg.pk)
        self.assertContains(r, "Ya existe este producto")

    def test_otro_tamano_si_es_un_producto_distinto(self):
        crear_producto("TRATAMIENTO CARIBE", marca=self.marca, categoria=self.categoria,
                       contenido_neto=1, unidad_medida=self.kg)
        r = self._post(contenido_neto=250, unidad_medida=self.g.pk)
        self.assertEqual(r.status_code, 302)

    def test_contenido_sin_unidad_pide_la_unidad(self):
        r = self._post(contenido_neto=300)
        self.assertContains(r, "Indica la unidad del contenido")


class ListasSubcategoriaYReportesTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario()
        self.client.force_login(self.usuario)
        self.a = crear_producto("CREMA A", subcategoria="HIDRATACIÓN", contenido_neto=300)
        self.b = crear_producto("CREMA B", subcategoria="DEFINICIÓN")

    def test_filtro_por_subcategoria_en_productos_e_inventario(self):
        r = self.client.get(reverse("producto_list"), {"subcategoria": "HIDRATACIÓN"})
        self.assertEqual([p.nombre for p in r.context["productos"]], ["CREMA A"])
        self.assertContains(r, "Contenido")
        self.assertContains(r, "300 ml")
        crear_lote_con_stock(self.a, 3, self.usuario)
        crear_lote_con_stock(self.b, 3, self.usuario)
        r = self.client.get(reverse("inventario"), {"subcategoria": "DEFINICIÓN"})
        self.assertEqual([p.nombre for p in r.context["productos_general"]], ["CREMA B"])
        self.assertContains(r, "Categoría")

    def test_check_activo_cambia_el_estado_con_mensaje(self):
        r = self.client.post(reverse("producto_desactivar", args=[self.a.pk]), {"activo": "0"}, follow=True)
        self.a.refresh_from_db()
        self.assertFalse(self.a.esta_activo)
        self.assertContains(r, "ha sido desactivado")
        self.client.post(reverse("producto_desactivar", args=[self.a.pk]), {"activo": "1"})
        self.a.refresh_from_db()
        self.assertTrue(self.a.esta_activo)

    def test_listas_ya_no_tienen_botones_csv_y_reportes_los_ofrece(self):
        for nombre in ("producto_list", "inventario", "lotes", "historial_movimientos"):
            self.assertNotContains(self.client.get(reverse(nombre)), "⬇ CSV")
        r = self.client.get(reverse("reportes"))
        self.assertContains(r, "Catálogo de productos")
        self.assertContains(r, "Bitácora de auditoría")
        self.assertContains(self.client.get(reverse("inicio")), "Reportes")

    def test_exportar_inventario_incluye_contenido_y_subcategoria(self):
        crear_lote_con_stock(self.a, 3, self.usuario)
        r = self.client.get(reverse("exportar_inventario"), {"formato": "csv", "subcategoria": "HIDRATACIÓN"})
        texto = r.content.decode("utf-8-sig")
        self.assertIn("Contenido", texto)
        self.assertIn("CREMA A", texto)
        self.assertNotIn("CREMA B", texto)

    def test_reportes_sin_permisos_se_deniega(self):
        self.client.force_login(crear_usuario("sinpermisos", superusuario=False))
        self.assertEqual(self.client.get(reverse("reportes")).status_code, 403)


class NormalizarCatalogoComandoTests(TestCase):
    def test_simulacion_no_guarda_y_aplicar_si(self):
        from io import StringIO

        from django.core.management import call_command

        from .models import Producto, UnidadMedida

        g = UnidadMedida.objects.get_or_create(nombre="Gramo", defaults={"simbolo": "g"})[0]
        marca = Marca.objects.create(nombre="Etniker")
        p1 = crear_producto("Tratamiento Caribe 1KL", marca=marca, contenido_neto=1000, unidad_medida=g)
        p2 = crear_producto("TRATAMIENTO CARIBE", marca=marca, contenido_neto=1000, unidad_medida=g)
        salida = StringIO()
        call_command("normalizar_catalogo", stdout=salida)
        p1.refresh_from_db()
        self.assertEqual(p1.nombre, "Tratamiento Caribe 1KL")
        self.assertIn("Posible duplicado", salida.getvalue())
        call_command("normalizar_catalogo", "--aplicar", "--quitar-contenido-del-nombre", stdout=StringIO())
        p1.refresh_from_db()
        self.assertEqual((p1.nombre, p1.contenido_neto, p1.unidad_medida.simbolo), ("TRATAMIENTO CARIBE", 1, "kg"))
        self.assertEqual(Marca.objects.get().nombre, "ETNIKER")


class FlujoLotesYProductosTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario()
        self.client.force_login(self.usuario)
        self.producto = crear_producto("CREMA FLUJO")
        self.tienda = Ubicacion.objects.get(tipo=Ubicacion.Tipo.VENTA, activa=True)

    def _mercaderia(self, **extra):
        datos = {"submission_key": __import__("uuid").uuid4(), "producto": self.producto.pk, "destino": self.tienda.pk,
                 "cantidad": 5, "motivo": "compra", "fecha_vencimiento": "2027-06-30", "codigo_fabricante": "L-123"}
        datos.update(extra)
        return self.client.post(reverse("lotes_create"), datos)

    def test_mismo_codigo_y_vencimiento_pregunta_y_permite_sumar(self):
        self._mercaderia()
        self.assertEqual(Lote.objects.count(), 1)
        r = self._mercaderia(cantidad=3)
        self.assertContains(r, "Ya existe un lote con este código y vencimiento")
        self.assertEqual(Lote.objects.count(), 1)
        r = self._mercaderia(cantidad=3, decision="sumar", codigo_fabricante="l-123")
        self.assertEqual(r.status_code, 302)
        lote = Lote.objects.get()
        self.assertEqual(lote.existencias, 8)

    def test_mismo_codigo_permite_crear_lote_nuevo_si_se_decide(self):
        self._mercaderia()
        self._mercaderia(decision="nuevo")
        self.assertEqual(Lote.objects.count(), 2)

    def test_otro_vencimiento_crea_lote_sin_preguntar(self):
        self._mercaderia()
        r = self._mercaderia(fecha_vencimiento="2028-01-31")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Lote.objects.count(), 2)

    def test_eliminar_solo_sin_historial(self):
        r = self.client.post(reverse("producto_eliminar", args=[self.producto.pk]))
        self.assertEqual(r.status_code, 302)
        from .models import Producto

        self.assertFalse(Producto.objects.filter(pk=self.producto.pk).exists())
        from cuentas.models import Bitacora

        self.assertTrue(Bitacora.objects.filter(accion="eliminar_producto").exists())
        con_historial = crear_producto("CON HISTORIAL")
        crear_lote_con_stock(con_historial, 2, self.usuario)
        r = self.client.post(reverse("producto_eliminar", args=[con_historial.pk]))
        self.assertTrue(Producto.objects.filter(pk=con_historial.pk).exists())
        self.assertContains(self.client.get(reverse("producto_update", args=[con_historial.pk])), "tiene historial")
        self.assertContains(self.client.get(reverse("producto_update", args=[self.producto.pk or 0])) if False else self.client.get(reverse("producto_update", args=[crear_producto("LIBRE").pk])), "Eliminar producto")

    def test_eliminar_exige_permiso(self):
        self.client.force_login(crear_usuario("sinborrar", superusuario=False))
        self.assertEqual(self.client.get(reverse("producto_eliminar", args=[self.producto.pk])).status_code, 403)

    def test_inventarios_muestran_lotes_y_enlace_a_la_ficha(self):
        crear_lote_con_stock(self.producto, 4, self.usuario, vence_en_dias=40, codigo_fabricante="A")
        crear_lote_con_stock(self.producto, 2, self.usuario, vence_en_dias=90, codigo_fabricante="B")
        r = self.client.get(reverse("inventario"))
        self.assertContains(r, "2 lotes")
        self.assertContains(r, reverse("producto_detalle", args=[self.producto.pk]))
        self.assertContains(r, "<th>Lotes</th>", count=3)

    def test_movimientos_marca_stock_y_lotes_para_filtrar(self):
        r = self.client.get(reverse("movimiento_nuevo"))
        self.assertContains(r, 'data-stock="0"')
        self.assertContains(r, 'data-lotes="0"')
        self.assertContains(r, "aviso-sin-lotes")


class VistaMovilYTextosTests(TestCase):
    def setUp(self):
        self.client.force_login(crear_usuario())

    def test_formularios_sin_textos_en_ingles(self):
        for nombre in ("producto_create", "lotes_create"):
            r = self.client.get(reverse(nombre))
            self.assertNotContains(r, "Select an option")
        self.assertContains(self.client.get(reverse("producto_create")), "Selecciona una categoría")

    def test_tablas_tienen_script_de_tarjetas_para_movil(self):
        r = self.client.get(reverse("producto_list"))
        self.assertContains(r, "tabla-tarjetas")


class StockNoSeDuplicaAlBuscarTests(TestCase):
    def test_buscar_por_lote_no_multiplica_el_stock(self):
        usuario = crear_usuario()
        self.client.force_login(usuario)
        p = crear_producto("PRODUCTO DOS LOTES")
        crear_lote_con_stock(p, 10, usuario, codigo_fabricante="AAA")
        crear_lote_con_stock(p, 5, usuario, codigo_fabricante="AAB")
        for params in ({}, {"q": "AA"}, {"q": "producto"}):
            r = self.client.get(reverse("inventario"), params)
            self.assertEqual(r.context["productos_general"][0].stock_total, 15, params)
        r = self.client.get(reverse("exportar_inventario"), {"formato": "csv", "q": "AA"})
        self.assertIn(";15;", r.content.decode("utf-8-sig"))
