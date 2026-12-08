from datetime import datetime, timedelta
from smtplib import SMTPAuthenticationError
from unittest.mock import patch
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import admin as django_admin
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.models import Group, Permission
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlsafe_base64_encode

from .models import (
    Bitacora,
    Cuenta,
    GrupoOrganizacional,
    IntentoInicioSesion,
    RolSistema,
)
from .tokens import email_verification_token_generator


class InactividadAdministrativaTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="admin_inactividad",
            email="admin_inactividad@example.com",
            password="Admin2026!",
        )

    def test_sesion_administrativa_sigue_activa_antes_15_minutos(self):
        self.client.force_login(self.admin)
        sesion = self.client.session
        sesion["administrador_ultima_actividad"] = (
            timezone.now() - timedelta(minutes=14)
        ).isoformat()
        sesion.save()

        response = self.client.get(reverse("gestion_roles"))

        self.assertEqual(response.status_code, 200)
        self.assertTrue("_auth_user_id" in self.client.session)

    def test_sesion_administrativa_expira_despues_15_minutos(self):
        self.client.force_login(self.admin)
        sesion = self.client.session
        sesion["administrador_ultima_actividad"] = (
            timezone.now() - timedelta(minutes=16)
        ).isoformat()
        sesion.save()

        response = self.client.get(reverse("gestion_roles"))

        self.assertIn(response.status_code, (302, 403))
        self.assertFalse("_auth_user_id" in self.client.session)

    def test_logout_elimina_marca_de_inactividad(self):
        self.client.force_login(self.admin)
        sesion = self.client.session
        sesion["administrador_ultima_actividad"] = timezone.now().isoformat()
        sesion.save()

        response = self.client.post(reverse("logout"))

        self.assertRedirects(
            response,
            reverse("login"),
            fetch_redirect_response=False,
        )
        self.assertFalse(
            "administrador_ultima_actividad" in self.client.session
        )


class BitacoraTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="admin_auditoria",
            email="admin_auditoria@example.com",
            password="Admin2026!",
        )
        self.normal = get_user_model().objects.create_user(
            username="normal_auditoria",
            email="normal_auditoria@example.com",
            password="Normal2026!",
        )
        Cuenta.objects.create(
            usuario=self.normal,
            correo="normal_auditoria@example.com",
            activa=True,
            correo_verificado=True,
        )

    def test_usuario_normal_no_puede_ver_bitacora(self):
        self.client.force_login(self.normal)
        response = self.client.get(reverse("bitacora"))
        self.assertEqual(response.status_code, 403)

    def test_administrador_puede_ver_bitacora_y_registro_es_inmutable(self):
        registro = Bitacora.objects.create(
            ejecutor=self.admin,
            accion="editar_usuario",
            entidad="Usuario",
            entidad_id="10",
            valor_anterior={"activo": True},
            valor_nuevo={"activo": False},
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("bitacora"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "editar_usuario")
        self.assertContains(
            response,
            f'href="{reverse("gestion_roles")}" class="active"',
        )

        with self.assertRaises(ValidationError):
            registro.delete()
        with self.assertRaises(ValidationError):
            registro.accion = "modificado"
            registro.save()

    def test_accion_bitacora_se_filtra_con_selector_y_muestra_cambios(self):
        Bitacora.objects.create(
            ejecutor=self.admin,
            accion="crear_usuario",
            entidad="Usuario",
            entidad_id="10",
            valor_nuevo={"correo": "nuevo@example.com"},
        )
        Bitacora.objects.create(
            ejecutor=self.admin,
            accion="editar_grupo",
            entidad="Grupo organizacional",
            entidad_id="2",
        )
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("bitacora"),
            {"accion": "crear_usuario"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<select", html=False)
        self.assertContains(response, "Crear usuario")
        self.assertContains(response, "nuevo@example.com")
        self.assertNotContains(response, "Grupo organizacional 2")

    def test_bitacora_filtra_por_usuario_afectado_y_rol_actual_o_historico(self):
        rol_auditor = RolSistema.objects.get(codigo="AUDITOR")
        rol_consulta = RolSistema.objects.get(codigo="CONSULTA")
        self.normal.groups.add(rol_auditor.grupo)
        otro_usuario = get_user_model().objects.create_user(
            username="otro_auditoria",
            email="otro_auditoria@example.com",
            password="Normal2026!",
        )
        otro_usuario.groups.add(rol_consulta.grupo)

        Bitacora.objects.create(
            ejecutor=self.admin,
            accion="editar_usuario",
            entidad="Usuario",
            entidad_id=str(self.normal.pk),
            valor_anterior={"rol": "OPERADOR"},
            valor_nuevo={"rol": "AUDITOR"},
        )
        Bitacora.objects.create(
            ejecutor=self.admin,
            accion="editar_usuario",
            entidad="Usuario",
            entidad_id=str(otro_usuario.pk),
            valor_anterior={"rol": "AUDITOR"},
            valor_nuevo={"rol": "CONSULTA"},
        )

        self.client.force_login(self.admin)
        response_por_rol = self.client.get(
            reverse("bitacora"),
            {"rol": str(rol_auditor.pk)},
        )
        self.assertEqual(response_por_rol.status_code, 200)
        self.assertEqual(len(response_por_rol.context["registros"]), 2)

        response = self.client.get(
            reverse("bitacora"),
            {"usuario": str(self.normal.pk), "rol": str(rol_auditor.pk)},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["registros"]), 1)
        self.assertEqual(
            response.context["registros"][0].entidad_id,
            str(self.normal.pk),
        )
        self.assertContains(response, "Usuario afectado")
        self.assertContains(response, "Rol del usuario")

    def test_bitacora_muestra_resumen_legible_de_quien_y_que_cambio(self):
        Bitacora.objects.create(
            ejecutor=self.admin,
            accion="editar_usuario",
            entidad="Usuario",
            entidad_id=str(self.normal.pk),
            valor_anterior={"rol": "OPERADOR", "activo": True},
            valor_nuevo={"rol": "AUDITOR", "activo": False},
        )
        self.client.force_login(self.admin)

        response = self.client.get(reverse("bitacora"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ver resumen")
        self.assertContains(response, "Responsable:")
        self.assertContains(response, "Usuario afectado:")
        self.assertContains(
            response,
            "Rol: Operador → Auditor",
        )
        self.assertContains(response, "Estado: Activo → Inactivo")


class GrupoOrganizacionalTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="admin_grupos",
            email="admin_grupos@example.com",
            password="Admin2026!",
        )
        self.normal = get_user_model().objects.create_user(
            username="normal_grupos",
            email="normal_grupos@example.com",
            password="Normal2026!",
        )
        Cuenta.objects.create(
            usuario=self.normal,
            correo="normal_grupos@example.com",
            activa=True,
            correo_verificado=True,
        )
        self.grupo = GrupoOrganizacional.objects.get(codigo="GRP-02")

    def test_normal_no_puede_ver_grupos(self):
        self.client.force_login(self.normal)
        response = self.client.get(reverse("grupos"))
        self.assertEqual(response.status_code, 403)

    def test_administrador_edita_grupo(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("grupos"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("crear_grupo"))
        self.assertContains(
            response,
            f'href="{reverse("gestion_roles")}" class="active"',
        )

        response = self.client.get(
            reverse("editar_grupo", args=(self.grupo.pk,))
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="card group-members-card group-edit-card"')
        self.assertContains(response, "group-members-summary")
        self.assertContains(response, "Datos del grupo")
        self.assertContains(response, "Permisos del grupo")
        self.assertContains(response, 'id="group-permission-module-select"')
        self.assertContains(response, 'id="group-permissions-summary-list"')
        self.assertContains(response, 'id="id_usuarios"')
        self.assertContains(response, 'id="group-users-summary-list"')
        self.assertNotContains(response, "Rol del grupo")
        self.assertContains(response, "Usuarios administrativos mínimos")

        permiso_producto = Permission.objects.get(
            content_type__app_label="inventario",
            codename="view_producto",
        )
        response = self.client.post(
            reverse("editar_grupo", args=(self.grupo.pk,)),
            {
                "nombre": "Supervisión actualizada",
                "descripcion": "Descripción actualizada",
                "permisos": [str(permiso_producto.pk)],
                "usuarios": [str(self.normal.pk)],
                "activo": "on",
                "cupo_maximo": "12",
                "minimo_administradores": "0",
            },
        )
        self.assertRedirects(
            response,
            reverse("grupos"),
            fetch_redirect_response=False,
        )
        self.grupo.refresh_from_db()
        self.assertEqual(self.grupo.nombre, "Supervisión actualizada")
        self.assertEqual(self.grupo.cupo_maximo, 12)
        self.assertTrue(
            self.grupo.usuarios.filter(pk=self.normal.pk).exists()
        )
        self.assertTrue(
            self.grupo.permisos.filter(pk=permiso_producto.pk).exists()
        )
        self.assertTrue(self.normal.has_perm("inventario.view_producto"))

    def test_grupo_administracion_solo_se_visualiza(self):
        grupo_admin = GrupoOrganizacional.objects.get(codigo="GRP-01")
        self.client.force_login(self.admin)

        response = self.client.get(reverse("grupos"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'href="{reverse("miembros_grupo", args=(grupo_admin.pk,))}"',
        )
        self.assertNotContains(
            response,
            f'href="{reverse("editar_grupo", args=(grupo_admin.pk,))}"',
        )

        response = self.client.get(
            reverse("editar_grupo", args=(grupo_admin.pk,))
        )
        self.assertRedirects(
            response,
            reverse("miembros_grupo", args=(grupo_admin.pk,)),
            fetch_redirect_response=False,
        )

        response = self.client.get(
            reverse("miembros_grupo", args=(grupo_admin.pk,))
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Guardar miembros")
        self.assertContains(response, "solo lectura")

        response = self.client.post(
            reverse("miembros_grupo", args=(grupo_admin.pk,)),
            {"usuarios": [str(self.normal.pk)]},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(grupo_admin.usuarios.filter(pk=self.normal.pk).exists())

        response = self.client.post(
            reverse("editar_grupo", args=(grupo_admin.pk,)),
            {"nombre": "No se debe cambiar"},
        )
        self.assertEqual(response.status_code, 403)
        grupo_admin.refresh_from_db()
        self.assertEqual(grupo_admin.nombre, "Administración TI y Seguridad")

        admin_url = reverse(
            "admin:cuentas_grupoorganizacional_change",
            args=(grupo_admin.pk,),
        )
        response = self.client.get(admin_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="_save"')
        response = self.client.post(
            admin_url,
            {"nombre": "No se debe cambiar"},
        )
        self.assertEqual(response.status_code, 403)

    def test_administrador_crea_grupo_con_usuarios_sin_asignarles_roles(self):
        rol_operador = RolSistema.objects.get(codigo="OPERADOR")
        self.client.force_login(self.admin)

        response = self.client.get(reverse("crear_grupo"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Usuarios que ingresarán al grupo")
        self.assertContains(response, "usuarios activos existentes")
        self.assertContains(response, "Permisos del grupo")
        self.assertContains(response, 'id="group-permission-module-select"')
        self.assertContains(response, 'id="group-permissions-summary-list"')
        self.assertContains(response, 'id="id_usuarios"')
        self.assertContains(response, 'id="group-users-summary-list"')
        self.assertNotContains(response, "Rol del grupo")
        self.assertEqual(
            {
                modulo["aplicacion"]
                for modulo in response.context["modulos_permisos"]
            },
            {"Cuentas", "Inventario"},
        )
        self.assertFalse(
            response.context["form"].fields["permisos"].queryset.filter(
                codename__startswith="delete_"
            ).exists()
        )
        self.assertNotContains(response, 'href="#"')

        permiso_producto = Permission.objects.get(
            content_type__app_label="inventario",
            codename="view_producto",
        )
        permisos_rol_antes = set(
            rol_operador.grupo.permissions.values_list("pk", flat=True)
        )
        response = self.client.post(
            reverse("crear_grupo"),
            {
                "nombre": "Turno de prueba",
                "descripcion": "Grupo independiente para el turno.",
                "usuarios": [str(self.normal.pk)],
                "permisos": [str(permiso_producto.pk)],
                "cupo_maximo": "5",
                "minimo_administradores": "0",
                "activo": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("grupos"),
            fetch_redirect_response=False,
        )
        grupo = GrupoOrganizacional.objects.get(nombre="Turno de prueba")
        self.assertIsNone(grupo.rol)
        self.assertTrue(grupo.usuarios.filter(pk=self.normal.pk).exists())
        self.assertFalse(self.normal.groups.filter(pk=rol_operador.grupo_id).exists())
        self.assertEqual(
            set(rol_operador.grupo.permissions.values_list("pk", flat=True)),
            permisos_rol_antes,
        )
        self.assertTrue(
            grupo.permisos.filter(pk=permiso_producto.pk).exists()
        )
        self.assertTrue(self.normal.has_perm("inventario.view_producto"))
        otro_usuario = get_user_model().objects.create_user(
            username="sin_grupo_permisos",
            email="sin_grupo_permisos@example.com",
            password="Normal2026!",
        )
        self.assertFalse(otro_usuario.has_perm("inventario.view_producto"))
        grupo.activo = False
        grupo.save(update_fields=["activo"])
        usuario_actualizado = get_user_model().objects.get(pk=self.normal.pk)
        self.assertFalse(usuario_actualizado.has_perm("inventario.view_producto"))
        self.assertTrue(
            Bitacora.objects.filter(
                accion="crear_grupo",
                entidad_id=str(grupo.pk),
            ).exists()
        )

    def test_crear_grupo_acepta_usuarios_activos_sin_cambiar_su_rol(self):
        rol_operador = RolSistema.objects.get(codigo="OPERADOR")
        self.normal.groups.add(rol_operador.grupo)
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("crear_grupo"),
            {
                "nombre": "Grupo multirol",
                "descripcion": "Admite usuarios sin cambiar su rol.",
                "usuarios": [str(self.normal.pk)],
                "cupo_maximo": "",
                "minimo_administradores": "0",
                "activo": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("grupos"),
            fetch_redirect_response=False,
        )
        grupo = GrupoOrganizacional.objects.get(nombre="Grupo multirol")
        self.assertTrue(grupo.usuarios.filter(pk=self.normal.pk).exists())
        self.assertTrue(self.normal.groups.filter(name="OPERADOR").exists())
        self.assertFalse(self.normal.groups.filter(name="AUDITOR").exists())

    def test_crear_grupo_admite_permisos_de_cuentas_y_bitacora(self):
        permiso_bitacora = Permission.objects.get(
            content_type__app_label="cuentas",
            codename="view_bitacora",
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("crear_grupo"))
        permisos_disponibles = response.context["form"].fields[
            "permisos"
        ].queryset
        aplicaciones = {
            modulo["aplicacion"]
            for modulo in response.context["modulos_permisos"]
        }
        self.assertIn("Cuentas", aplicaciones)
        self.assertFalse(
            permisos_disponibles.filter(codename="change_cuenta").exists()
        )
        self.assertFalse(
            permisos_disponibles.filter(
                codename="change_grupoorganizacional"
            ).exists()
        )
        modulo_bitacora = next(
            modulo["nombre"]
            for modulo in response.context["modulos_permisos"]
            if any(
                permiso["objeto"].content_type.model == "bitacora"
                for permiso in modulo["permisos"]
            )
        )
        self.assertContains(response, f"Módulo: {modulo_bitacora}")

        response = self.client.post(
            reverse("crear_grupo"),
            {
                "nombre": "Grupo con bitácora",
                "descripcion": "Incluye permiso de consulta de bitácora.",
                "permisos": [str(permiso_bitacora.pk)],
                "usuarios": [str(self.normal.pk)],
                "cupo_maximo": "",
                "minimo_administradores": "0",
                "activo": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("grupos"),
            fetch_redirect_response=False,
        )
        grupo = GrupoOrganizacional.objects.get(nombre="Grupo con bitácora")
        self.assertTrue(grupo.permisos.filter(pk=permiso_bitacora.pk).exists())
        self.assertTrue(self.normal.has_perm("cuentas.view_bitacora"))

    def test_crear_grupo_rechaza_permisos_de_eliminar(self):
        permiso_eliminar = Permission.objects.get(
            content_type__app_label="inventario",
            codename="delete_producto",
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("crear_grupo"),
            {
                "nombre": "Grupo sin permisos eliminar",
                "descripcion": "Los permisos eliminar no se deben asignar.",
                "permisos": [str(permiso_eliminar.pk)],
                "usuarios": [],
                "cupo_maximo": "",
                "minimo_administradores": "0",
                "activo": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("permisos"))

    def test_crear_grupo_rechaza_permisos_de_gestion_administrativa(self):
        permiso_cuenta = Permission.objects.get(
            content_type__app_label="cuentas",
            codename="change_cuenta",
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("crear_grupo"),
            {
                "nombre": "Grupo no administrativo",
                "descripcion": "No puede recibir permisos de administración.",
                "permisos": [str(permiso_cuenta.pk)],
                "usuarios": [],
                "cupo_maximo": "",
                "minimo_administradores": "0",
                "activo": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("permisos"))
        self.assertFalse(
            GrupoOrganizacional.objects.filter(
                nombre="Grupo no administrativo"
            ).exists()
        )

    def test_permisos_eliminar_guardados_no_se_conceden_a_miembros(self):
        permiso_eliminar = Permission.objects.get(
            content_type__app_label="inventario",
            codename="delete_producto",
        )
        self.grupo.usuarios.add(self.normal)
        self.grupo.permisos.add(permiso_eliminar)
        usuario = get_user_model().objects.get(pk=self.normal.pk)

        self.assertFalse(usuario.has_perm("inventario.delete_producto"))

    def test_endpoint_usuarios_por_rol_mantiene_su_filtro(self):
        rol_auditor = RolSistema.objects.get(codigo="AUDITOR")
        rol_operador = RolSistema.objects.get(codigo="OPERADOR")
        permiso_producto = Permission.objects.get(codename="view_producto")
        rol_auditor.grupo.permissions.add(permiso_producto)
        self.normal.groups.add(rol_operador.grupo)
        auditor = get_user_model().objects.create_user(
            username="auditor_grupos",
            email="auditor_grupos@example.com",
            password="Normal2026!",
        )
        auditor.groups.add(rol_auditor.grupo)
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("usuarios_por_rol_grupo", args=(rol_auditor.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [usuario["id"] for usuario in response.json()["usuarios"]],
            [auditor.pk],
        )
        self.assertIn(
            {
                "modulo": "Productos",
                "nombre": "Ver productos",
            },
            response.json()["permisos"],
        )
        self.assertNotIn(
            permiso_producto.name,
            [permiso["nombre"] for permiso in response.json()["permisos"]],
        )

        self.client.force_login(self.normal)
        response = self.client.get(
            reverse("usuarios_por_rol_grupo", args=(rol_auditor.pk,))
        )
        self.assertEqual(response.status_code, 403)

    def test_administrador_asigna_miembro(self):
        grupo_operaciones = GrupoOrganizacional.objects.get(codigo="GRP-03")
        rol_operador = RolSistema.objects.get(codigo="OPERADOR")
        self.normal.groups.add(rol_operador.grupo)
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("miembros_grupo", args=(grupo_operaciones.pk,)),
            {"usuarios": [str(self.normal.pk)]},
        )
        self.assertRedirects(
            response,
            reverse("miembros_grupo", args=(grupo_operaciones.pk,)),
            fetch_redirect_response=False,
        )
        self.assertTrue(
            self.normal.groups.filter(name="OPERADOR").exists()
        )
        self.assertTrue(
            grupo_operaciones.usuarios.filter(pk=self.normal.pk).exists()
        )
        registros = Bitacora.objects.filter(
            accion="asignar_grupo",
            entidad="Usuario",
            entidad_id=str(self.normal.pk),
        )
        self.assertTrue(registros.exists())

    def test_vista_miembros_agrupa_resumen_y_tabla_en_un_contenedor(self):
        grupo_operaciones = GrupoOrganizacional.objects.get(codigo="GRP-03")
        self.normal.groups.add(grupo_operaciones.rol.grupo)
        grupo_operaciones.usuarios.add(self.normal)
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("miembros_grupo", args=(grupo_operaciones.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="card group-members-card"')
        self.assertContains(response, "group-members-summary")
        self.assertContains(response, "group-members-table")
        self.assertContains(response, "Usuarios del grupo")

    def test_no_se_puede_asignar_el_rol_administrador_desde_grupos(self):
        grupo_admin = GrupoOrganizacional.objects.get(codigo="GRP-01")
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("miembros_grupo", args=(grupo_admin.pk,)),
            {"usuarios": [str(self.normal.pk)]},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            self.normal.groups.filter(name="ADMIN_SYS").exists()
        )

    def test_grupo_rechaza_exceso_de_cupo(self):
        grupo_supervision = self.grupo
        grupo_supervision.cupo_maximo = 1
        grupo_supervision.save(update_fields=("cupo_maximo",))

        normal_2 = get_user_model().objects.create_user(
            username="normal_grupos_2",
            email="normal_grupos_2@example.com",
            password="Normal2026!",
        )
        Cuenta.objects.create(
            usuario=normal_2,
            correo="normal_grupos_2@example.com",
            activa=True,
            correo_verificado=True,
        )
        rol_gestor = RolSistema.objects.get(codigo="GESTOR_OP")
        self.normal.groups.add(rol_gestor.grupo)
        normal_2.groups.add(rol_gestor.grupo)

        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("miembros_grupo", args=(grupo_supervision.pk,)),
            {
                "usuarios": [
                    str(self.normal.pk),
                    str(normal_2.pk),
                ]
            },
        )
        self.assertRedirects(
            response,
            reverse("miembros_grupo", args=(grupo_supervision.pk,)),
            fetch_redirect_response=False,
        )


class RolSistemaTests(TestCase):
    def test_nombre_formateado_solo_cambia_la_presentacion(self):
        nombre_original = "  cOOrdinación_de inventario "
        rol = RolSistema(nombre=nombre_original)

        self.assertEqual(
            rol.nombre_formateado,
            "Coordinación De Inventario",
        )
        self.assertEqual(rol.nombre, nombre_original)
    def test_roles_base_quedan_vinculados_a_grupos(self):
        codigos = set(RolSistema.objects.values_list("codigo", flat=True))
        self.assertEqual(
            codigos,
            {"ADMIN_SYS", "GESTOR_OP", "OPERADOR", "AUDITOR", "CONSULTA"},
        )

    def test_administrador_es_protegido(self):
        administrador = RolSistema.objects.get(codigo="ADMIN_SYS")
        self.assertTrue(administrador.protegido)
        self.assertFalse(administrador.personalizable)

    def test_rol_administrador_tiene_todos_los_permisos(self):
        administrador = get_user_model().objects.create_user(
            username="admin_permisos_completos",
            email="admin_permisos_completos@example.com",
            password="Admin2026!",
        )
        administrador.groups.add(
            RolSistema.objects.get(codigo="ADMIN_SYS").grupo
        )

        permisos_rol = set(
            RolSistema.objects.get(codigo="ADMIN_SYS")
            .grupo.permissions.values_list("pk", flat=True)
        )
        self.assertEqual(
            permisos_rol,
            set(Permission.objects.values_list("pk", flat=True)),
        )

        permisos = Permission.objects.select_related("content_type")
        for permiso in permisos:
            nombre = (
                f"{permiso.content_type.app_label}.{permiso.codename}"
            )
            self.assertTrue(administrador.has_perm(nombre), nombre)

    def test_matriz_permisos_negada_a_usuario_normal(self):
        normal = get_user_model().objects.create_user(
            username="normal_matriz",
            email="normal_matriz@example.com",
            password="Normal2026!",
        )
        Cuenta.objects.create(
            usuario=normal,
            correo="normal_matriz@example.com",
            activa=True,
            correo_verificado=True,
        )
        rol = RolSistema.objects.get(codigo="CONSULTA")
        self.client.force_login(normal)
        response = self.client.get(
            reverse("matriz_permisos", args=(rol.pk,))
        )
        self.assertEqual(response.status_code, 403)

    def test_administrador_configura_permiso_y_se_agrega_visualizar(self):
        admin = get_user_model().objects.create_superuser(
            username="admin_matriz",
            email="admin_matriz@example.com",
            password="Admin2026!",
        )
        rol = RolSistema.objects.get(codigo="OPERADOR")
        permiso_cambio = Permission.objects.get(
            content_type__app_label="inventario",
            codename="change_producto",
        )
        permiso_visualizacion = Permission.objects.get(
            content_type__app_label="inventario",
            codename="view_producto",
        )

        self.client.force_login(admin)
        response = self.client.post(
            reverse("matriz_permisos", args=(rol.pk,)),
            {"permisos": [str(permiso_cambio.pk)]},
        )

        self.assertRedirects(
            response,
            reverse("matriz_permisos", args=(rol.pk,)),
            fetch_redirect_response=False,
        )
        self.assertTrue(
            rol.grupo.permissions.filter(pk=permiso_cambio.pk).exists()
        )
        self.assertTrue(
            rol.grupo.permissions.filter(pk=permiso_visualizacion.pk).exists()
        )

    def test_matriz_muestra_nombres_de_permisos_en_espanol(self):
        admin = get_user_model().objects.create_superuser(
            username="admin_matriz_es",
            email="admin_matriz_es@example.com",
            password="Admin2026!",
        )
        rol = RolSistema.objects.get(codigo="OPERADOR")
        permiso_producto = Permission.objects.get(
            content_type__app_label="inventario",
            codename="add_producto",
        )
        self.client.force_login(admin)

        response = self.client.get(
            reverse("matriz_permisos", args=(rol.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Inventario")
        self.assertContains(response, "Productos")
        self.assertContains(response, "Agregar productos")
        self.assertContains(response, 'id="permission-module-select"')
        self.assertContains(response, 'data-permission-module="')
        self.assertNotContains(response, permiso_producto.name)

    def test_permisos_del_rol_administrador_son_solo_lectura(self):
        admin = get_user_model().objects.create_superuser(
            username="admin_matriz_fija",
            email="admin_matriz_fija@example.com",
            password="Admin2026!",
        )
        rol = RolSistema.objects.get(codigo="ADMIN_SYS")
        permisos_antes = set(
            rol.grupo.permissions.values_list("pk", flat=True)
        )
        permiso_consulta = Permission.objects.filter(
            content_type__app_label="inventario"
        ).first()
        self.client.force_login(admin)

        response = self.client.get(
            reverse("matriz_permisos", args=(rol.pk,))
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Guardar asignación de permisos")

        response = self.client.post(
            reverse("matriz_permisos", args=(rol.pk,)),
            {"permisos": [str(permiso_consulta.pk)]},
        )

        self.assertRedirects(
            response,
            reverse("gestion_roles"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            set(rol.grupo.permissions.values_list("pk", flat=True)),
            permisos_antes,
        )

    def test_permisos_administrativos_no_se_asignan_a_otros_roles(self):
        admin = get_user_model().objects.create_superuser(
            username="admin_matriz_protegida",
            email="admin_matriz_protegida@example.com",
            password="Admin2026!",
        )
        rol = RolSistema.objects.get(codigo="OPERADOR")
        permisos_admin = [
            Permission.objects.get(
                content_type__app_label=app_label,
                codename=codename,
            )
            for app_label, codename in (
                ("auth", "change_user"),
                ("cuentas", "change_cuenta"),
                ("cuentas", "change_rolsistema"),
                ("cuentas", "change_grupoorganizacional"),
            )
        ]
        self.client.force_login(admin)

        response = self.client.post(
            reverse("matriz_permisos", args=(rol.pk,)),
            {"permisos": [str(permiso.pk) for permiso in permisos_admin]},
        )

        self.assertEqual(response.status_code, 200)
        for permiso in permisos_admin:
            self.assertFalse(
                rol.grupo.permissions.filter(pk=permiso.pk).exists()
            )

    def test_permisos_de_gestion_son_denegados_a_usuarios_no_admin(self):
        permisos_restringidos = (
            ("auth", "change_user"),
            ("cuentas", "change_cuenta"),
            ("cuentas", "change_rolsistema"),
            ("cuentas", "change_grupoorganizacional"),
        )
        permisos = [
            Permission.objects.get(
                content_type__app_label=app_label,
                codename=codename,
            )
            for app_label, codename in permisos_restringidos
        ]
        usuario = get_user_model().objects.create_user(
            username="usuario_permisos_restringidos",
            email="usuario_permisos_restringidos@example.com",
            password="Normal2026!",
        )
        usuario.user_permissions.add(*permisos)
        usuario.groups.add(Group.objects.get(name="OPERADOR"))
        grupo = GrupoOrganizacional.objects.get(codigo="GRP-02")
        grupo.usuarios.add(usuario)
        grupo.permisos.add(*permisos)
        usuario = get_user_model().objects.get(pk=usuario.pk)

        for app_label, codename in permisos_restringidos:
            with self.subTest(permission=f"{app_label}.{codename}"):
                self.assertFalse(
                    usuario.has_perm(f"{app_label}.{codename}")
                )

    def test_permisos_base_restringen_operador_y_consulta(self):
        operador = get_user_model().objects.create_user(
            username="operador_prueba",
            email="operador_prueba@example.com",
            password="Operador2026!",
        )
        Cuenta.objects.create(
            usuario=operador,
            correo="operador_prueba@example.com",
            activa=True,
            correo_verificado=True,
        )
        operador.groups.add(Group.objects.get(name="OPERADOR"))

        consulta = get_user_model().objects.create_user(
            username="consulta_prueba",
            email="consulta_prueba@example.com",
            password="Consulta2026!",
        )
        Cuenta.objects.create(
            usuario=consulta,
            correo="consulta_prueba@example.com",
            activa=True,
            correo_verificado=True,
        )
        consulta.groups.add(Group.objects.get(name="CONSULTA"))

        self.client.force_login(operador)
        response = self.client.get(reverse("inventario"))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("lotes_create"))
        self.assertEqual(response.status_code, 200)

        self.client.force_login(consulta)
        response = self.client.get(reverse("lotes_create"))
        self.assertEqual(response.status_code, 403)


class CrearRolSistemaTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="admin_roles",
            email="admin_roles@example.com",
            password="Admin2026!",
        )
        self.normal = get_user_model().objects.create_user(
            username="usuario_roles",
            email="usuario_roles@example.com",
            password="Normal2026!",
        )
        Cuenta.objects.create(
            usuario=self.normal,
            correo=self.normal.email,
            activa=True,
            correo_verificado=True,
        )
        self.client.force_login(self.admin)
        self.permiso_producto = Permission.objects.get(
            content_type__app_label="inventario",
            codename="add_producto",
        )

    def test_formulario_usa_la_misma_matriz_y_permisos_que_crear_grupo(self):
        response_rol = self.client.get(reverse("crear_rol"))
        response_grupo = self.client.get(reverse("crear_grupo"))

        self.assertEqual(response_rol.status_code, 200)
        self.assertEqual(response_grupo.status_code, 200)
        ids_permisos_rol = set(
            response_rol.context["form"].fields["permisos"].queryset.values_list(
                "pk",
                flat=True,
            )
        )
        ids_permisos_grupo = set(
            response_grupo.context["form"].fields["permisos"].queryset.values_list(
                "pk",
                flat=True,
            )
        )
        self.assertEqual(ids_permisos_rol, ids_permisos_grupo)
        self.assertEqual(
            response_rol.context["modulos_permisos"],
            response_grupo.context["modulos_permisos"],
        )
        self.assertContains(
            response_rol,
            "Bitácora de auditoría · Cuentas",
        )
        self.assertContains(
            response_rol,
            "Intentos de inicio de sesión · Cuentas",
        )
        self.assertContains(
            response_rol,
            "Permisos técnicos de autenticación y seguridad",
        )
        self.assertContains(response_rol, "0 permisos seleccionados")
        self.assertContains(response_rol, 'id="group-permissions-summary"')
        self.assertTrue(
            all(
                modulo["seleccionados"] == 0
                for modulo in response_rol.context["modulos_permisos"]
            )
        )

    def crear_rol(self, nombre, permisos=None):
        permisos = permisos or [self.permiso_producto.pk]
        return self.client.post(
            reverse("crear_rol"),
            {
                "nombre": nombre,
                "descripcion": "Permisos para tareas específicas.",
                "permisos": [str(pk) for pk in permisos],
            },
        )

    def test_post_invalido_conserva_permisos_y_contadores_por_modulo(self):
        self.crear_rol("Rol existente")
        permiso_intentos = Permission.objects.get(
            content_type__app_label="cuentas",
            codename="view_intentoiniciosesion",
        )

        response = self.client.post(
            reverse("crear_rol"),
            {
                "nombre": "ROL EXISTENTE",
                "descripcion": "Descripción que debe conservarse.",
                "permisos": [
                    str(self.permiso_producto.pk),
                    str(permiso_intentos.pk),
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("nombre", response.context["form"].errors)
        self.assertEqual(
            response.context["form"]["descripcion"].value(),
            "Descripción que debe conservarse.",
        )
        modulos = {
            modulo["nombre"]: modulo
            for modulo in response.context["modulos_permisos"]
        }
        self.assertEqual(modulos["Productos"]["seleccionados"], 1)
        self.assertEqual(
            modulos["Intentos de inicio de sesión"]["seleccionados"],
            1,
        )
        self.assertTrue(
            any(
                permiso["seleccionado"]
                and permiso["objeto"].pk == self.permiso_producto.pk
                for permiso in modulos["Productos"]["permisos"]
            )
        )
        self.assertTrue(
            any(
                permiso["seleccionado"]
                and permiso["objeto"].pk == permiso_intentos.pk
                for permiso in modulos["Intentos de inicio de sesión"]["permisos"]
            )
        )

    def test_crea_rol_con_permisos_existentes_y_lo_hace_asignable(self):
        cantidad_permisos = Permission.objects.count()
        response = self.crear_rol("Coordinación de inventario")

        self.assertRedirects(
            response,
            reverse("gestion_roles"),
            fetch_redirect_response=False,
        )
        rol = RolSistema.objects.get(nombre="Coordinación de inventario")
        self.assertTrue(rol.codigo.startswith("ROL_"))
        self.assertFalse(rol.protegido)
        self.assertTrue(rol.personalizable)
        self.assertEqual(Permission.objects.count(), cantidad_permisos)
        self.assertTrue(
            rol.grupo.permissions.filter(
                pk=self.permiso_producto.pk
            ).exists()
        )
        permiso_visualizacion = Permission.objects.get(
            content_type__app_label="inventario",
            codename="view_producto",
        )
        self.assertTrue(
            rol.grupo.permissions.filter(
                pk=permiso_visualizacion.pk
            ).exists()
        )
        self.assertTrue(
            Bitacora.objects.filter(
                accion="crear_rol",
                entidad="Rol",
                entidad_id=str(rol.pk),
                ejecutor=self.admin,
            ).exists()
        )
        bitacora_filtrada = self.client.get(
            reverse("bitacora"),
            {"rol": rol.pk},
        )
        self.assertContains(bitacora_filtrada, "Crear rol")

        self.normal.groups.add(rol.grupo)
        gestion = self.client.get(reverse("gestion_roles"), {"grupo": rol.grupo_id})
        self.assertContains(gestion, rol.nombre_formateado)
        self.assertNotContains(gestion, rol.nombre)
        resumen = next(
            item
            for item in gestion.context["roles_resumen"]
            if item["nombre"] == rol.nombre_formateado
        )
        self.assertEqual(resumen["total"], 1)

        crear_usuario = self.client.get(reverse("crear_usuario"))
        self.assertIn(
            rol.grupo,
            crear_usuario.context["form"].fields["rol"].queryset,
        )
        self.assertEqual(
            crear_usuario.context["form"].fields["rol"].label_from_instance(
                rol.grupo
            ),
            rol.nombre_formateado,
        )
        editar_usuario = self.client.get(
            reverse("editar_usuario", args=(self.normal.pk,))
        )
        self.assertIn(
            rol.grupo,
            editar_usuario.context["form"].fields["rol"].queryset,
        )

    def test_rechaza_nombre_vacio_duplicado_y_permisos_protegidos(self):
        self.crear_rol("Coordinación")
        cantidad_roles = RolSistema.objects.count()

        vacio = self.crear_rol("")
        self.assertEqual(vacio.status_code, 200)
        self.assertIn("nombre", vacio.context["form"].errors)

        duplicado = self.crear_rol("COORDINACIÓN")
        self.assertEqual(duplicado.status_code, 200)
        self.assertIn("nombre", duplicado.context["form"].errors)
        self.assertEqual(RolSistema.objects.count(), cantidad_roles)

        permiso_protegido = Permission.objects.get(
            content_type__app_label="auth",
            codename="change_user",
        )
        protegido = self.crear_rol(
            "Rol con permiso protegido",
            [permiso_protegido.pk],
        )
        self.assertEqual(protegido.status_code, 200)
        self.assertIn("permisos", protegido.context["form"].errors)
        self.assertFalse(
            RolSistema.objects.filter(
                nombre="Rol con permiso protegido"
            ).exists()
        )

        sin_permisos = self.client.post(
            reverse("crear_rol"),
            {
                "nombre": "Rol sin permisos",
                "descripcion": "Se conserva el texto.",
            },
        )
        self.assertEqual(sin_permisos.status_code, 200)
        self.assertIn("permisos", sin_permisos.context["form"].errors)
        self.assertEqual(
            sin_permisos.context["form"]["nombre"].value(),
            "Rol sin permisos",
        )
        self.assertFalse(
            RolSistema.objects.filter(nombre="Rol sin permisos").exists()
        )

    def test_solo_administrador_puede_crear_roles(self):
        self.client.force_login(self.normal)

        response = self.client.post(
            reverse("crear_rol"),
            {"nombre": "No autorizado"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            RolSistema.objects.filter(nombre="No autorizado").exists()
        )

    def test_permiso_de_bitacora_habilita_acceso_solo_al_rol_asignado(self):
        permiso_bitacora = Permission.objects.get(
            content_type__app_label="cuentas",
            codename="view_bitacora",
        )
        self.crear_rol("Auditoría específica", [permiso_bitacora.pk])
        rol = RolSistema.objects.get(nombre="Auditoría específica")
        self.normal.groups.add(rol.grupo)
        self.assertTrue(self.normal.has_perm("cuentas.view_bitacora"))
        self.client.force_login(self.normal)

        response = self.client.get(reverse("bitacora"))

        self.assertEqual(response.status_code, 200)

    def test_roles_no_se_pueden_eliminar_fisicamente_desde_admin(self):
        self.crear_rol("Rol protegido contra borrado")
        rol = RolSistema.objects.get(nombre="Rol protegido contra borrado")
        request = self.client.get(reverse("gestion_roles")).wsgi_request

        model_admin_rol = django_admin.site._registry[RolSistema]
        model_admin_grupo = django_admin.site._registry[Group]
        self.assertFalse(model_admin_rol.has_delete_permission(request, rol))
        self.assertFalse(
            model_admin_grupo.has_delete_permission(request, rol.grupo)
        )


class GestionUsuariosTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        self.normal = get_user_model().objects.create_user(
            username="normal",
            email="normal@example.com",
            password="Normal2026!",
        )
        Cuenta.objects.create(
            usuario=self.normal,
            correo="normal@example.com",
            activa=True,
            correo_verificado=True,
        )

    def test_gestion_usuarios_enlaza_bitacora_y_grupos(self):
        self.client.force_login(self.admin)

        response = self.client.get(reverse("gestion_roles"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("bitacora"))
        self.assertContains(response, reverse("grupos"))
        self.assertContains(response, "gestion-overview-grid")
        self.assertContains(response, "gestion-shortcuts")
        self.assertContains(response, "gestion-user-list-card")
        self.assertContains(
            response,
            f'href="{reverse("gestion_roles")}" class="active"',
        )
        self.assertContains(response, "gestion-user-name")
        self.assertContains(response, "gestion-link-button")
        self.assertContains(response, "Cuenta protegida")
        self.assertNotContains(
            response,
            f'href="{reverse("editar_usuario", args=(self.admin.pk,))}"',
        )
        resumen_admin = next(
            rol for rol in response.context["roles_resumen"]
            if rol["nombre"] == "Administrador"
        )
        self.assertEqual(resumen_admin["total"], 1)

    def test_usuario_normal_no_puede_acceder_a_edicion(self):
        self.client.force_login(self.normal)
        response = self.client.get(
            reverse("editar_usuario", args=(self.normal.pk,))
        )
        self.assertEqual(response.status_code, 403)

    def test_administrador_puede_editar_usuario_y_cambiar_rol(self):
        rol_operador = Group.objects.get_or_create(name="OPERADOR")[0]
        rol_auditor = Group.objects.get_or_create(name="AUDITOR")[0]
        grupo_operaciones = GrupoOrganizacional.objects.get(codigo="GRP-03")
        self.normal.groups.add(rol_operador)
        grupo_operaciones.usuarios.add(self.normal)
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("editar_usuario", args=(self.normal.pk,)),
            {
                "nombre": "Usuario",
                "apellidos": "Normal",
                "correo": "actualizado@example.com",
                "rol": str(rol_auditor.pk),
                "activo": "on",
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('gestion_roles')}?actualizado={self.normal.pk}",
            fetch_redirect_response=False,
        )
        self.normal.refresh_from_db()
        self.normal.cuenta.refresh_from_db()
        self.assertEqual(self.normal.first_name, "Usuario")
        self.assertEqual(self.normal.last_name, "Normal")
        self.assertEqual(self.normal.email, "actualizado@example.com")
        self.assertEqual(self.normal.cuenta.correo, "actualizado@example.com")
        self.assertFalse(self.normal.cuenta.correo_verificado)
        self.assertTrue(self.normal.groups.filter(pk=rol_auditor.pk).exists())
        self.assertFalse(self.normal.groups.filter(pk=rol_operador.pk).exists())
        self.assertFalse(
            grupo_operaciones.usuarios.filter(pk=self.normal.pk).exists()
        )

    def test_administrador_puede_confirmar_correo_pendiente(self):
        rol = Group.objects.get_or_create(name="OPERADOR")[0]
        self.normal.groups.add(rol)
        Cuenta.objects.filter(usuario=self.normal).update(correo_verificado=False)
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("editar_usuario", args=(self.normal.pk,)),
            {
                "nombre": "Usuario",
                "apellidos": "Normal",
                "correo": self.normal.cuenta.correo,
                "rol": str(rol.pk),
                "activo": "on",
                "confirmar_correo": "1",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.normal.cuenta.refresh_from_db()
        self.assertTrue(self.normal.cuenta.correo_verificado)
        self.assertTrue(Bitacora.objects.filter(accion="confirmar_correo", entidad_id=str(self.normal.pk)).exists())

    def test_cambiar_correo_confirmandolo_deja_la_cuenta_verificada(self):
        rol = Group.objects.get_or_create(name="OPERADOR")[0]
        self.normal.groups.add(rol)
        self.client.force_login(self.admin)

        self.client.post(
            reverse("editar_usuario", args=(self.normal.pk,)),
            {
                "nombre": "Usuario", "apellidos": "Normal", "correo": "nuevo.correo@example.com",
                "rol": str(rol.pk), "activo": "on", "confirmar_correo": "1",
            },
        )

        self.normal.cuenta.refresh_from_db()
        self.assertEqual(self.normal.cuenta.correo, "nuevo.correo@example.com")
        self.assertTrue(self.normal.cuenta.correo_verificado)

    def test_cuenta_administradora_solo_puede_visualizarse(self):
        rol_administrador = Group.objects.get(name="ADMIN_SYS")
        otro_admin = get_user_model().objects.create_user(
            username="otro_admin_solo_lectura",
            email="otro_admin_solo_lectura@example.com",
            password="Admin2026!",
        )
        otro_admin.groups.add(rol_administrador)
        Cuenta.objects.create(
            usuario=otro_admin,
            correo=otro_admin.email,
            activa=True,
            correo_verificado=True,
        )
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("editar_usuario", args=(otro_admin.pk,))
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            reverse("editar_usuario", args=(otro_admin.pk,)),
            {
                "nombre": "Nombre modificado",
                "apellidos": "No permitido",
                "correo": otro_admin.email,
                "rol": str(rol_administrador.pk),
                "activo": "on",
            },
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            reverse("cambiar_estado_usuario", args=(otro_admin.pk,)),
            {"confirmacion": "si"},
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            reverse("restablecer_password_usuario", args=(otro_admin.pk,)),
            {
                "clave_actual": "Admin2026!",
                "new_password1": "Nueva2026!",
                "new_password2": "Nueva2026!",
            },
        )
        self.assertEqual(response.status_code, 403)

        otro_admin.refresh_from_db()
        self.assertEqual(otro_admin.first_name, "")
        self.assertTrue(otro_admin.is_active)
        self.assertTrue(otro_admin.check_password("Admin2026!"))

    def test_crear_y_editar_muestran_solo_el_formulario(self):
        self.client.force_login(self.admin)

        for url in (
            reverse("crear_usuario"),
            reverse("editar_usuario", args=(self.normal.pk,)),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "gestion-user-form-card")
            self.assertNotContains(response, "gestion-summary-card")
            self.assertNotContains(response, "gestion-user-list-card")

    def test_rol_gestor_op_muestra_nombre_claro_sin_cambiar_valor_guardado(self):
        rol_gestor = Group.objects.get(name="GESTOR_OP")
        self.normal.groups.add(Group.objects.get(name="OPERADOR"))
        self.client.force_login(self.admin)

        for url in (
            reverse("crear_usuario"),
            reverse("editar_usuario", args=(self.normal.pk,)),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Gestor Operativo")

        self.assertEqual(rol_gestor.name, "GESTOR_OP")

    def test_no_se_puede_asignar_rol_admin_al_crear_usuario(self):
        rol_admin = Group.objects.get(name="ADMIN_SYS")
        self.client.force_login(self.admin)

        response = self.client.get(reverse("crear_usuario"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            f'<option value="{rol_admin.pk}">ADMIN_SYS</option>',
            html=False,
        )

        response = self.client.post(
            reverse("crear_usuario"),
            {
                "nombre": "Nuevo",
                "apellidos": "Usuario",
                "correo": "nuevo@example.com",
                "username": "nuevo.usuario",
                "rol": str(rol_admin.pk),
                "activo": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            get_user_model().objects.filter(username="nuevo.usuario").exists()
        )

    def test_no_se_puede_cambiar_el_rol_de_un_administrador(self):
        rol_admin = Group.objects.get(name="ADMIN_SYS")
        rol_operador = Group.objects.get(name="OPERADOR")
        administrador = get_user_model().objects.create_user(
            username="otro_admin",
            email="otro_admin@example.com",
            password="Admin2026!",
        )
        administrador.groups.add(rol_admin)
        Cuenta.objects.create(
            usuario=administrador,
            correo=administrador.email,
            activa=True,
            correo_verificado=True,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("editar_usuario", args=(administrador.pk,)),
            {
                "nombre": "Otro",
                "apellidos": "Admin",
                "correo": administrador.email,
                "rol": str(rol_operador.pk),
                "activo": "on",
            },
        )

        self.assertEqual(response.status_code, 403)
        administrador.refresh_from_db()
        self.assertTrue(administrador.groups.filter(pk=rol_admin.pk).exists())
        self.assertFalse(administrador.groups.filter(pk=rol_operador.pk).exists())

    def test_administrador_no_puede_degradarse_a_si_mismo(self):
        administrador = Group.objects.get_or_create(name="ADMIN_SYS")[0]
        self.admin.groups.add(administrador)
        operador = Group.objects.get_or_create(name="OPERADOR")[0]
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("editar_usuario", args=(self.admin.pk,)),
            {
                "nombre": "Admin",
                "apellidos": "Sistema",
                "correo": self.admin.email,
                "rol": str(operador.pk),
                "activo": "on",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.admin.groups.filter(pk=administrador.pk).exists())

    def test_usuario_normal_no_puede_cambiar_el_estado(self):
        self.client.force_login(self.normal)
        response = self.client.post(
            reverse("cambiar_estado_usuario", args=(self.normal.pk,))
        )
        self.assertEqual(response.status_code, 403)

    def test_administrador_puede_desactivar_usuario(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("cambiar_estado_usuario", args=(self.normal.pk,)),
            {"confirmacion": "si"},
        )

        self.assertRedirects(
            response,
            reverse("gestion_roles"),
            fetch_redirect_response=False,
        )
        self.normal.refresh_from_db()
        self.normal.cuenta.refresh_from_db()
        self.assertFalse(self.normal.is_active)
        self.assertFalse(self.normal.cuenta.activa)

    def test_desactivacion_sin_confirmacion_es_rechazada(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("cambiar_estado_usuario", args=(self.normal.pk,))
        )
        self.normal.refresh_from_db()
        self.normal.cuenta.refresh_from_db()
        self.assertTrue(self.normal.is_active)
        self.assertTrue(self.normal.cuenta.activa)
        self.assertRedirects(
            response,
            reverse("gestion_roles"),
            fetch_redirect_response=False,
        )

    def test_usuario_normal_no_puede_restablecer_una_contrasena(self):
        self.client.force_login(self.normal)
        response = self.client.post(
            reverse("restablecer_password_usuario", args=(self.normal.pk,))
        )
        self.assertEqual(response.status_code, 403)

    def test_restablecimiento_rechaza_clave_actual_incorrecta(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("restablecer_password_usuario", args=(self.normal.pk,)),
            {
                "clave_actual": "Incorrecta2026!",
                "new_password1": "Temporal2026!",
                "new_password2": "Temporal2026!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.normal.refresh_from_db()
        self.assertFalse(self.normal.check_password("Temporal2026!"))

    def test_administrador_puede_restablecer_contrasena(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("restablecer_password_usuario", args=(self.normal.pk,)),
            {
                "clave_actual": "Admin2026!",
                "new_password1": "Temporal2026!",
                "new_password2": "Temporal2026!",
            },
        )

        self.assertRedirects(
            response,
            reverse("editar_usuario", args=(self.normal.pk,)),
            fetch_redirect_response=False,
        )
        self.normal.refresh_from_db()
        self.assertTrue(self.normal.check_password("Temporal2026!"))


class LoginTests(TestCase):
    password = "Benjamin2026!"

    def crear_cuenta(
        self,
        email="benjamin@example.com",
        activa=True,
        correo_verificado=True,
    ):
        usuario = get_user_model().objects.create_user(
            username=email,
            email=email,
            password=self.password,
        )
        return Cuenta.objects.create(
            usuario=usuario,
            correo=email,
            activa=activa,
            correo_verificado=correo_verificado,
        )

    def test_administrador_crea_usuario_y_cuenta_con_correo(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        self.client.force_login(admin)

        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "email": "nuevo@example.com",
                "username": "",
                "password1": self.password,
                "password2": self.password,
                "activa": "on",
                "_save": "Guardar",
            },
        )

        self.assertEqual(response.status_code, 302)
        usuario = get_user_model().objects.get(email="nuevo@example.com")
        self.assertEqual(usuario.username, "nuevo@example.com")
        self.assertEqual(usuario.cuenta.correo, "nuevo@example.com")
        self.assertTrue(usuario.cuenta.activa)
        self.assertFalse(usuario.cuenta.correo_verificado)

        self.client.post(
            reverse("admin:auth_user_add"),
            {
                "email": "inactivo@example.com",
                "username": "",
                "password1": self.password,
                "password2": self.password,
                "_save": "Guardar",
            },
        )
        self.assertFalse(
            get_user_model().objects.get(email="inactivo@example.com").cuenta.activa
        )
        self.assertFalse(
            get_user_model().objects.get(email="inactivo@example.com").is_active
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_cuenta_nueva_verifica_correo_solo_despues_de_confirmar(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        self.client.force_login(admin)

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.client.post(
                reverse("admin:auth_user_add"),
                {
                    "email": "nuevo@example.com",
                    "username": "",
                    "password1": self.password,
                    "password2": self.password,
                    "activa": "on",
                    "_save": "Guardar",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(callbacks)
        self.assertEqual(len(mail.outbox), 1)
        cuenta = Cuenta.objects.get(correo="nuevo@example.com")
        self.assertFalse(cuenta.correo_verificado)

        enlace_verificacion = next(
            line.strip()
            for line in mail.outbox[0].body.splitlines()
            if line.strip().startswith("http")
        )
        url_verificacion = urlsplit(enlace_verificacion).path

        response = self.client.get(url_verificacion)
        self.assertContains(response, "Confirma que tienes acceso")
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.correo_verificado)

        response = self.client.post(url_verificacion)
        self.assertContains(response, "Correo verificado")
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.correo_verificado)

    @patch(
        "cuentas.email_verification.send_mail",
        side_effect=SMTPAuthenticationError(535, b"Authentication failed"),
    )
    def test_fallo_de_envio_deja_cuenta_guardada_y_pendiente(self, _):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        self.client.force_login(admin)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("admin:auth_user_add"),
                {
                    "email": "pendiente@example.com",
                    "username": "",
                    "password1": self.password,
                    "password2": self.password,
                    "activa": "on",
                    "_save": "Guardar",
                },
            )

        self.assertEqual(response.status_code, 302)
        cuenta = Cuenta.objects.get(correo="pendiente@example.com")
        self.assertFalse(cuenta.correo_verificado)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_cambiar_correo_desde_admin_requiere_nueva_verificacion(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        cuenta = self.crear_cuenta(correo_verificado=True)
        self.client.force_login(admin)
        change_url = reverse("admin:auth_user_change", args=(cuenta.usuario_id,))
        fecha_creacion = timezone.localtime(cuenta.usuario.date_joined)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                change_url,
                {
                    "username": cuenta.usuario.username,
                    "first_name": "",
                    "last_name": "",
                    "email": "actualizado@example.com",
                    "is_active": "on",
                    "is_staff": "",
                    "is_superuser": "",
                    "groups": [],
                    "user_permissions": [],
                    "date_joined_0": fecha_creacion.strftime("%d/%m/%Y"),
                    "date_joined_1": fecha_creacion.strftime("%H:%M:%S"),
                    "initial-date_joined_0": fecha_creacion.strftime("%d/%m/%Y"),
                    "initial-date_joined_1": fecha_creacion.strftime("%H:%M:%S"),
                    "cuenta-TOTAL_FORMS": "1",
                    "cuenta-INITIAL_FORMS": "1",
                    "cuenta-MIN_NUM_FORMS": "0",
                    "cuenta-MAX_NUM_FORMS": "1",
                    "cuenta-0-id": str(cuenta.pk),
                    "cuenta-0-usuario": str(cuenta.usuario_id),
                    "_save": "Guardar",
                },
            )

        self.assertEqual(response.status_code, 302)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.correo, "actualizado@example.com")
        self.assertFalse(cuenta.correo_verificado)
        self.assertEqual(cuenta.usuario.email, "actualizado@example.com")
        self.assertEqual(len(mail.outbox), 1)

    def test_admin_muestra_correos_y_estado_en_una_sola_lista(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        cuenta = self.crear_cuenta(correo_verificado=False)
        self.client.force_login(admin)

        response = self.client.get(reverse("admin:auth_user_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, cuenta.correo)
        self.assertContains(response, "Verificación del correo")
        self.assertContains(response, "Pendiente")
        self.assertFalse(django_admin.site.is_registered(Cuenta))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_admin_reenvia_verificacion_desde_lista_de_usuarios(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        pendiente = self.crear_cuenta(
            email="pendiente@example.com",
            correo_verificado=False,
        )
        verificada = self.crear_cuenta(
            email="verificada@example.com",
            correo_verificado=True,
        )
        self.client.force_login(admin)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("admin:auth_user_changelist"),
                {
                    "action": "reenviar_verificacion",
                    "_selected_action": [
                        str(pendiente.usuario_id),
                        str(verificada.usuario_id),
                    ],
                    "index": "0",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(pendiente.correo, mail.outbox[0].to)

    def test_admin_elimina_usuario_y_su_cuenta_asociada(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        cuenta = self.crear_cuenta()
        self.client.force_login(admin)

        response = self.client.post(
            reverse("admin:auth_user_delete", args=(cuenta.usuario_id,)),
            {"post": "yes"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Cuenta.objects.filter(pk=cuenta.pk).exists())
        self.assertFalse(get_user_model().objects.filter(pk=cuenta.usuario_id).exists())

    def test_administrador_rechaza_correo_de_usuario_sin_perfil(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Admin2026!",
        )
        get_user_model().objects.create_user(
            username="existente",
            email="duplicado@example.com",
            password=self.password,
        )
        self.client.force_login(admin)

        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "email": "duplicado@example.com",
                "username": "",
                "password1": self.password,
                "password2": self.password,
                "activa": "on",
                "_save": "Guardar",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ya existe una cuenta con este correo electrónico.")
        self.assertEqual(
            get_user_model().objects.filter(email__iexact="duplicado@example.com").count(),
            1,
        )

    def test_login_valido_autentica_y_registra_intento(self):
        cuenta = self.crear_cuenta()

        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo.upper(), "password": self.password},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Acceso concedido. Redirigiendo al panel principal...",
        )
        self.assertContains(response, 'http-equiv="refresh"')
        self.assertEqual(response.context["destino"], reverse("home"))
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.EXITOSO,
        )
        self.assertEqual(self.client.session["_auth_user_id"], str(cuenta.usuario_id))
        self.assertEqual(cuenta.usuario.password.split("$", 1)[0], "bcrypt_sha256")

    def test_sesion_inactiva_expira_segun_minutos_configurados(self):
        cuenta = self.crear_cuenta()
        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )

        self.assertEqual(
            response.cookies[settings.SESSION_COOKIE_NAME]["max-age"],
            settings.SESSION_IDLE_MINUTES * 60,
        )
        sesion = Session.objects.get(session_key=self.client.session.session_key)
        self.assertAlmostEqual(
            (sesion.expire_date - timezone.now()).total_seconds(),
            settings.SESSION_IDLE_MINUTES * 60,
            delta=5,
        )

        sesion.expire_date = timezone.now() - timedelta(seconds=1)
        sesion.save(update_fields=("expire_date",))
        response = self.client.get(reverse("home"))

        self.assertRedirects(response, f"{reverse('login')}?next=/")

    def test_login_valido_acepta_nombre_de_usuario(self):
        cuenta = self.crear_cuenta()
        cuenta.usuario.username = "benjamin"
        cuenta.usuario.save(update_fields=("username",))

        response = self.client.post(
            reverse("login"),
            {"email": "benjamin", "password": self.password},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Acceso concedido. Redirigiendo al panel principal...")
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.EXITOSO,
        )

    def test_cuenta_sin_correo_verificado_no_puede_iniciar_sesion(self):
        cuenta = self.crear_cuenta(correo_verificado=False)

        self.assertFalse(
            self.client.login(
                username=cuenta.usuario.username,
                password=self.password,
            )
        )
        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )

        self.assertContains(response, "Confirma la propiedad de tu correo")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.CORREO_NO_VERIFICADO,
        )

    def test_superusuario_con_correo_puede_provisionarse_al_ingresar_por_usuario(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password=self.password,
        )

        response = self.client.post(
            reverse("login"),
            {"email": admin.username, "password": self.password},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Cuenta.objects.filter(usuario=admin).exists())
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.EXITOSO,
        )

    def test_superusuario_sin_correo_puede_ingresar_por_usuario_cuando_cuentas_esta_migrada(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="",
            password=self.password,
        )

        response = self.client.post(
            reverse("login"),
            {"email": admin.username, "password": self.password},
        )

        self.assertContains(response, "Acceso concedido. Redirigiendo al panel principal...")
        self.assertEqual(self.client.session["_auth_user_id"], str(admin.pk))
        self.assertFalse(Cuenta.objects.filter(usuario=admin).exists())
        intento = IntentoInicioSesion.objects.get()
        self.assertEqual(intento.resultado, IntentoInicioSesion.Resultado.EXITOSO)
        self.assertIsNone(intento.cuenta)

    def test_superusuario_sin_correo_no_autentica_con_contrasena_incorrecta(self):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="",
            password=self.password,
        )

        response = self.client.post(
            reverse("login"),
            {"email": admin.username, "password": "Incorrecta2026!"},
        )

        self.assertContains(response, "Usuario o contraseña incorrectos.")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.CONTRASENA_INCORRECTA,
        )

    def test_pantalla_login_muestra_marca_y_controles_del_diseno(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, "css/img/2.png")
        self.assertContains(response, "Correo electrónico o usuario")
        self.assertContains(response, "¿Olvidó su contraseña?")
        self.assertContains(response, "Iniciar Sesión")
        self.assertContains(response, 'aria-label="Mostrar contraseña"')
        self.assertContains(response, 'aria-busy="false"')
        self.assertContains(response, "Iniciando sesión...")
        self.assertContains(response, "width: min(100%, 440px);")

    def test_login_siempre_redirige_al_panel_principal(self):
        destinos = (reverse("alertas"), "https://example.org/")

        for indice, destino in enumerate(destinos):
            with self.subTest(destino=destino):
                self.client.logout()
                cuenta = self.crear_cuenta(
                    email=f"usuario{indice}@example.com",
                )
                response = self.client.post(
                    reverse("login"),
                    {
                        "email": cuenta.correo,
                        "password": self.password,
                        "next": destino,
                    },
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["destino"], reverse("home"))

    def test_enlace_verificacion_expira_despues_de_15_minutos(self):
        cuenta = self.crear_cuenta(correo_verificado=False)
        emitido = datetime(2026, 11, 30, 12, 0, 0)
        with patch.object(
            email_verification_token_generator,
            "_now",
            return_value=emitido,
        ):
            token = email_verification_token_generator.make_token(cuenta.usuario)

        uidb64 = urlsafe_base64_encode(str(cuenta.usuario_id).encode())
        url = reverse(
            "verify_email",
            kwargs={"uidb64": uidb64, "token": token},
        )
        with patch.object(
            email_verification_token_generator,
            "_now",
            return_value=emitido + timedelta(minutes=14, seconds=59),
        ):
            self.assertTrue(
                email_verification_token_generator.check_token(
                    cuenta.usuario,
                    token,
                )
            )

        with patch.object(
            email_verification_token_generator,
            "_now",
            return_value=emitido + timedelta(minutes=15, seconds=1),
        ):
            response = self.client.get(url)

        self.assertEqual(response.status_code, 400)
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.correo_verificado)

    @override_settings(DEBUG=True, LOGIN_ALLOW_UNPROVISIONED_SUPERUSER=True)
    @patch("cuentas.views._tablas_cuentas_instaladas", return_value=False)
    def test_superusuario_sin_correo_puede_ingresar_temporalmente_por_usuario(self, _):
        admin = get_user_model().objects.create_superuser(
            username="admin",
            email="",
            password=self.password,
        )

        response = self.client.post(
            reverse("login"),
            {"email": admin.username, "password": self.password},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Modo temporal")
        self.assertEqual(self.client.session["_auth_user_id"], str(admin.pk))
        self.assertEqual(IntentoInicioSesion.objects.count(), 0)

    @override_settings(DEBUG=False, LOGIN_ALLOW_UNPROVISIONED_SUPERUSER=False)
    @patch("cuentas.views._tablas_cuentas_instaladas", return_value=False)
    def test_no_hay_acceso_temporal_con_debug_desactivado(self, _):
        response = self.client.post(
            reverse("login"),
            {"email": "admin", "password": self.password},
        )

        self.assertEqual(response.status_code, 503)
        self.assertContains(
            response,
            "El sistema de cuentas todavía no está migrado.",
            status_code=503,
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_contrasena_respeta_los_requisitos_minimos(self):
        validate_password(self.password)
        with self.assertRaises(ValidationError):
            validate_password("Benjamin2026")

    def test_campos_vacios_no_autentican_y_muestran_mensaje(self):
        response = self.client.post(
            reverse("login"),
            {"email": "", "password": ""},
        )

        self.assertContains(response, "Debe completar todos los campos obligatorios.")
        self.assertNotContains(response, "Modo temporal")
        self.assertNotContains(response, "Usuario o contraseña incorrectos.")
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.CAMPOS_VACIOS,
        )

    def test_usuario_inexistente_y_contrasena_incorrecta_usan_mensaje_generico(self):
        response = self.client.post(
            reverse("login"),
            {"email": "nadie@example.com", "password": self.password},
        )
        self.assertContains(response, "Usuario o contraseña incorrectos.")
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.USUARIO_INEXISTENTE,
        )

        cuenta = self.crear_cuenta()
        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": "Incorrecta2026!"},
        )
        self.assertContains(response, "Usuario o contraseña incorrectos.")
        self.assertEqual(
            IntentoInicioSesion.objects.order_by("-fecha").first().resultado,
            IntentoInicioSesion.Resultado.CONTRASENA_INCORRECTA,
        )

    def test_correo_invalido_no_se_procesa_y_se_audita(self):
        response = self.client.post(
            reverse("login"),
            {"email": "correo@invalido", "password": self.password},
        )

        self.assertContains(response, "El formato del correo electrónico no es válido.")
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.CORREO_INVALIDO,
        )

    def test_cuenta_inactiva_no_puede_iniciar_sesion(self):
        cuenta = self.crear_cuenta(activa=False)

        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )

        self.assertContains(
            response,
            "Su cuenta se encuentra inactiva. Contacte al administrador.",
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            IntentoInicioSesion.objects.get().resultado,
            IntentoInicioSesion.Resultado.CUENTA_INACTIVA,
        )

    def test_quinto_intento_fallido_bloquea_y_registra_intentos_posteriores(self):
        cuenta = self.crear_cuenta()

        for _ in range(5):
            response = self.client.post(
                reverse("login"),
                {"email": cuenta.correo, "password": "Incorrecta2026!"},
            )

        self.assertContains(
            response,
            "Cuenta ha sido bloqueada temporalmente por motivos de seguridad. "
            "Intente nuevamente en 15 minutos.",
        )
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.intentos_fallidos, 5)
        self.assertTrue(cuenta.esta_bloqueada())

        self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )
        self.assertEqual(
            IntentoInicioSesion.objects.order_by("-fecha").first().resultado,
            IntentoInicioSesion.Resultado.CUENTA_BLOQUEADA,
        )
        self.assertEqual(IntentoInicioSesion.objects.count(), 6)

    def test_cuenta_se_desbloquea_automaticamente_y_reinicia_intentos(self):
        cuenta = self.crear_cuenta()
        cuenta.intentos_fallidos = 5
        cuenta.bloqueada_hasta = timezone.now() - timedelta(seconds=1)
        cuenta.save(update_fields=("intentos_fallidos", "bloqueada_hasta"))

        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["destino"], reverse("home"))
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.intentos_fallidos, 0)
        self.assertIsNone(cuenta.bloqueada_hasta)

    def test_usuario_existente_con_hash_anterior_se_migra_a_bcrypt_al_ingresar(self):
        cuenta = self.crear_cuenta()
        cuenta.usuario.password = make_password(self.password, hasher="pbkdf2_sha256")
        cuenta.usuario.save(update_fields=("password",))

        response = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["destino"], reverse("home"))
        cuenta.usuario.refresh_from_db()
        self.assertEqual(cuenta.usuario.password.split("$", 1)[0], "bcrypt_sha256")

    def test_paginas_protegidas_redirigen_al_login_y_logout_cierra_sesion(self):
        self.crear_cuenta()

        response = self.client.get(reverse("home"))
        self.assertRedirects(response, f"{reverse('login')}?next=/")

        self.client.post(
            reverse("login"),
            {"email": "benjamin@example.com", "password": self.password},
        )
        response = self.client.post(reverse("logout"))

        self.assertRedirects(response, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_requiere_token_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get(reverse("login")).status_code, 200)

        response = client.post(
            reverse("login"),
            {"email": "benjamin@example.com", "password": self.password},
        )
        self.assertEqual(response.status_code, 403)


class CrearAdministradorComandoTests(TestCase):
    def test_crea_cuenta_administradora_verificada(self):
        from io import StringIO
        from unittest import mock

        from django.core.management import call_command

        with mock.patch("getpass.getpass", side_effect=["Clave-Segura-2026", "Clave-Segura-2026"]):
            call_command("crear_administrador", "--correo", "Sandra@Ejemplo.cl", "--nombre", "Sandra", stdout=StringIO())
        usuario = get_user_model().objects.get(email="sandra@ejemplo.cl")
        self.assertTrue(usuario.check_password("Clave-Segura-2026"))
        self.assertTrue(usuario.cuenta.correo_verificado)
        self.assertTrue(usuario.groups.filter(name="ADMIN_SYS").exists())

    def test_rechaza_clave_distinta_o_debil_y_correo_repetido(self):
        from io import StringIO
        from unittest import mock

        from django.core.management import CommandError, call_command

        with mock.patch("getpass.getpass", side_effect=["Clave-Segura-2026", "otra"]):
            with self.assertRaises(CommandError):
                call_command("crear_administrador", "--correo", "a@ejemplo.cl", stdout=StringIO())
        with mock.patch("getpass.getpass", side_effect=["1234", "1234"]):
            with self.assertRaises(CommandError):
                call_command("crear_administrador", "--correo", "a@ejemplo.cl", stdout=StringIO())
        self.assertFalse(get_user_model().objects.filter(email="a@ejemplo.cl").exists())


class RendimientoConBaseRemotaTests(TestCase):
    """Cada consulta a la base cuesta un viaje de red; estas pruebas evitan volver a gastar viajes de más."""

    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            username="rendimiento", email="rendimiento@example.com", password="Clave-Segura-123"
        )
        self.usuario.is_superuser = True
        self.usuario.is_staff = True
        self.usuario.save()
        Cuenta.objects.create(usuario=self.usuario, correo="rendimiento@example.com", correo_verificado=True)
        self.client.force_login(self.usuario)

    def test_la_sesion_no_se_guarda_en_cada_pantalla(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.get(reverse("lotes"))  # primera visita: marca la actividad
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(reverse("lotes"))
        self.assertEqual(respuesta.status_code, 200)
        escrituras = [c["sql"] for c in consultas.captured_queries if c["sql"].startswith(("UPDATE", "INSERT"))]
        self.assertEqual(escrituras, [])

    def test_usuario_y_cuenta_se_leen_en_una_sola_consulta(self):
        from django.contrib.auth import BACKEND_SESSION_KEY
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        backend = import_string_backend(self.client.session[BACKEND_SESSION_KEY])
        with CaptureQueriesContext(connection) as consultas:
            usuario = backend.get_user(self.usuario.pk)
            usuario.cuenta  # no debe hacer otra consulta
        self.assertEqual(usuario.pk, self.usuario.pk)
        self.assertEqual(len(consultas), 1)

    def test_no_se_usan_cursores_del_servidor(self):
        self.assertTrue(settings.DATABASES["default"].get("DISABLE_SERVER_SIDE_CURSORS"))

    def test_la_sesion_se_renueva_si_pasa_mas_de_un_minuto(self):
        sesion = self.client.session
        sesion["actividad_ts"] = 0
        sesion.save()
        self.client.get(reverse("lotes"))
        self.assertGreater(self.client.session["actividad_ts"], 0)


def import_string_backend(ruta):
    from django.utils.module_loading import import_string

    return import_string(ruta)()
