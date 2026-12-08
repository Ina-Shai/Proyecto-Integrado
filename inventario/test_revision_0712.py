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
