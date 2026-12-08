"""Ningún rol debe ver en pantalla un botón o enlace que lo lleve a un "403 Forbidden"."""
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cuentas.models import Cuenta

from .testutils import crear_lote_con_stock, crear_producto, crear_usuario

ENLACE = re.compile(r'href="(/[^"#]*)"')
IGNORAR = ("/logout", "/static/", "/admin/")


class EnlacesVisiblesNoLlevanAUnBloqueoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.jefe = crear_usuario("jefe")
        cls.producto = crear_producto("Mascarilla")
        cls.lote = crear_lote_con_stock(cls.producto, 10, cls.jefe, vence_en_dias=20)

    def _usuario_con_rol(self, rol):
        usuario = get_user_model().objects.create_user(
            username=f"u_{rol.lower()}", email=f"{rol.lower()}@example.com", password="clave-segura-123"
        )
        Cuenta.objects.create(usuario=usuario, correo=usuario.email, correo_verificado=True)
        usuario.groups.add(Group.objects.get(name=rol))
        return usuario

    def test_ningun_enlace_visible_da_403(self):
        paginas = [
            reverse("inicio"), reverse("inventario"), reverse("producto_list"), reverse("lotes"),
            reverse("alertas"), reverse("movimientos"), reverse("historial_movimientos"), reverse("reportes"),
            reverse("producto_detalle", args=(self.producto.pk,)),
        ]
        for rol in ("AUDITOR", "CONSULTA", "OPERADOR", "GESTOR_OP"):
            usuario = self._usuario_con_rol(rol)
            self.client.force_login(usuario)
            for pagina in paginas:
                respuesta = self.client.get(pagina)
                if respuesta.status_code == 403:
                    continue  # el rol no tiene esa pantalla; el menú tampoco se la muestra
                self.assertEqual(respuesta.status_code, 200, f"{rol} {pagina}")
                for destino in set(ENLACE.findall(respuesta.content.decode())):
                    if destino.startswith(IGNORAR):
                        continue
                    siguiente = self.client.get(destino)
                    self.assertNotEqual(
                        siguiente.status_code, 403,
                        f"El rol {rol} ve en {pagina} un enlace a {destino} que le da 403",
                    )

    def test_pantalla_amable_cuando_falta_permiso(self):
        auditor = self._usuario_con_rol("AUDITOR")
        self.client.force_login(auditor)
        respuesta = self.client.get(reverse("producto_create"))
        self.assertEqual(respuesta.status_code, 403)
        self.assertContains(respuesta, "No tienes permiso para esta acción", status_code=403)
        self.assertContains(respuesta, "Ir al inicio", status_code=403)

    def test_formulario_caducado_muestra_mensaje_claro(self):
        from django.test import Client

        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.jefe)
        respuesta = cliente.post(reverse("producto_create"), {"nombre": "X"})
        self.assertContains(respuesta, "El formulario caducó", status_code=403)
