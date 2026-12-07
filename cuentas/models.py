import unicodedata
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


NOMBRES_ROLES_FIJOS = {
    "ADMIN_SYS": "Administrador",
    "GESTOR_OP": "Gestor Operativo",
    "OPERADOR": "Operador",
    "AUDITOR": "Auditor",
    "CONSULTA": "Consulta",
}


def formatear_nombre_rol(nombre):
    normalizado = unicodedata.normalize("NFKC", nombre).replace("_", " ")
    return " ".join(normalizado.split()).title()


class Cuenta(models.Model):
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cuenta",
    )
    correo = models.EmailField(max_length=254)
    correo_verificado = models.BooleanField(default=False)
    activa = models.BooleanField(default=True)
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueada_hasta = models.DateTimeField(blank=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("correo"), name="cuentas_correo_unico_ci"),
        ]
        verbose_name = "cuenta"
        verbose_name_plural = "cuentas"

    def save(self, *args, **kwargs):
        self.correo = self.correo.strip().lower()
        super().save(*args, **kwargs)

    def esta_bloqueada(self, ahora=None):
        ahora = ahora or timezone.now()
        return self.bloqueada_hasta is not None and self.bloqueada_hasta > ahora

    def bloquear_temporalmente(self, ahora=None):
        ahora = ahora or timezone.now()
        self.bloqueada_hasta = ahora + timedelta(minutes=15)

    def __str__(self):
        return self.correo


class IntentoInicioSesion(models.Model):
    class Resultado(models.TextChoices):
        EXITOSO = "exitoso", "Exitoso"
        CONTRASENA_INCORRECTA = "contrasena_incorrecta", "Contraseña incorrecta"
        USUARIO_INEXISTENTE = "usuario_inexistente", "Usuario inexistente"
        CUENTA_BLOQUEADA = "cuenta_bloqueada", "Cuenta bloqueada"
        CUENTA_INACTIVA = "cuenta_inactiva", "Cuenta inactiva"
        CORREO_NO_VERIFICADO = "correo_no_verificado", "Correo no verificado"
        CORREO_INVALIDO = "correo_invalido", "Correo inválido"
        CAMPOS_VACIOS = "campos_vacios", "Campos vacíos"

    correo_ingresado = models.CharField(max_length=254, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)
    resultado = models.CharField(max_length=32, choices=Resultado.choices)
    cuenta = models.ForeignKey(
        Cuenta,
        on_delete=models.SET_NULL,
        related_name="intentos_inicio_sesion",
        blank=True,
        null=True,
    )

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "intento de inicio de sesión"
        verbose_name_plural = "intentos de inicio de sesión"

    def __str__(self):
        return f"{self.correo_ingresado}: {self.get_resultado_display()} ({self.fecha})"


class RolSistema(models.Model):
    grupo = models.OneToOneField(
        Group,
        on_delete=models.CASCADE,
        related_name="rol_sistema",
    )
    codigo = models.CharField(max_length=30, unique=True)
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True)
    protegido = models.BooleanField(default=False)
    personalizable = models.BooleanField(default=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ("nombre",)
        constraints = [
            models.UniqueConstraint(
                Lower("nombre"),
                name="cuentas_rol_nombre_unico_ci",
            ),
        ]
        verbose_name = "rol del sistema"
        verbose_name_plural = "roles del sistema"

    @property
    def nombre_formateado(self):
        return NOMBRES_ROLES_FIJOS.get(
            self.codigo,
            formatear_nombre_rol(self.nombre),
        )

    def __str__(self):
        return f"{self.nombre_formateado} ({self.codigo})"


class BitacoraQuerySet(models.QuerySet):
    def delete(self):
        raise ValidationError("Los registros de auditoría son inmutables.")


class Bitacora(models.Model):
    ejecutor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="acciones_auditadas",
        blank=True,
        null=True,
    )
    accion = models.CharField(max_length=100)
    entidad = models.CharField(max_length=100)
    entidad_id = models.CharField(max_length=64, blank=True)
    valor_anterior = models.JSONField(default=dict, blank=True)
    valor_nuevo = models.JSONField(default=dict, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)
    direccion_ip = models.GenericIPAddressField(blank=True, null=True)

    objects = BitacoraQuerySet.as_manager()

    class Meta:
        ordering = ("-fecha",)
        verbose_name = "registro de auditoría"
        verbose_name_plural = "bitácora de auditoría"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Los registros de auditoría son inmutables.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Los registros de auditoría son inmutables.")

    def __str__(self):
        return f"{self.fecha}: {self.accion} - {self.entidad}"


class GrupoOrganizacional(models.Model):
    codigo = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=120)
    descripcion = models.TextField(blank=True)
    rol = models.ForeignKey(
        RolSistema,
        on_delete=models.PROTECT,
        related_name="grupos_organizacionales",
        blank=True,
        null=True,
    )
    usuarios = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="grupos_organizacionales",
    )
    permisos = models.ManyToManyField(
        Permission,
        blank=True,
        related_name="grupos_organizacionales",
    )
    activo = models.BooleanField(default=True)
    cupo_maximo = models.PositiveIntegerField(
        blank=True,
        null=True,
        help_text="Deja vacío si el grupo no tiene cupo máximo.",
    )
    minimo_administradores = models.PositiveSmallIntegerField(
        default=0,
        help_text="Mínimo de usuarios activos obligatorios.",
    )

    class Meta:
        ordering = ("nombre",)
        verbose_name = "grupo organizacional"
        verbose_name_plural = "grupos organizacionales"

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"

    def cantidad_usuarios_activos(self):
        return self.usuarios.filter(is_active=True).count()

    @property
    def es_grupo_administracion(self):
        return self.codigo == "GRP-01" or (
            self.rol_id is not None and self.rol.codigo == "ADMIN_SYS"
        )
