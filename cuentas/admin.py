from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.contrib.auth.models import User, Group
from django.conf import settings

from .email_verification import programar_verificacion_correo
from .models import (
    Bitacora,
    Cuenta,
    GrupoOrganizacional,
    IntentoInicioSesion,
    RolSistema,
)


def _correo_esta_en_uso(correo, usuario=None):
    cuentas = Cuenta.objects.filter(correo__iexact=correo)
    usuarios = User.objects.filter(email__iexact=correo)
    if usuario is not None:
        cuentas = cuentas.exclude(usuario=usuario)
        usuarios = usuarios.exclude(pk=usuario.pk)
    return cuentas.exists() or usuarios.exists()


class CuentaUserCreationForm(UserCreationForm):
    email = forms.EmailField(label="Correo electrónico")
    username = forms.CharField(required=False, widget=forms.HiddenInput)
    activa = forms.BooleanField(
        required=False,
        initial=True,
        label="Cuenta activa",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean(self):
        cleaned_data = super().clean()
        email = cleaned_data.get("email")
        if email:
            email = email.strip().lower()
            cleaned_data["email"] = email
            cleaned_data["username"] = email
            if _correo_esta_en_uso(email):
                self.add_error("email", "Ya existe una cuenta con este correo electrónico.")
        return cleaned_data


class CuentaUserChangeForm(UserChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if Cuenta.objects.filter(usuario=self.instance).exists():
            self.fields["email"].required = True

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if _correo_esta_en_uso(email, usuario=self.instance):
            raise forms.ValidationError("Ya existe una cuenta con este correo electrónico.")
        return email


admin.site.unregister(User)
admin.site.unregister(Group)


class CuentaInline(admin.StackedInline):
    model = Cuenta
    fields = ("correo", "correo_verificado", "activa")
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class VerificacionCorreoFilter(admin.SimpleListFilter):
    title = "verificación del correo"
    parameter_name = "verificacion_correo"

    def lookups(self, request, model_admin):
        return (
            ("verificado", "Verificado"),
            ("pendiente", "Pendiente"),
            ("sin_cuenta", "Sin cuenta asociada"),
        )

    def queryset(self, request, queryset):
        if self.value() == "verificado":
            return queryset.filter(cuenta__correo_verificado=True)
        if self.value() == "pendiente":
            return queryset.filter(cuenta__correo_verificado=False)
        if self.value() == "sin_cuenta":
            return queryset.filter(cuenta__isnull=True)
        return queryset


@admin.register(User)
class CuentaUserAdmin(UserAdmin):
    add_form = CuentaUserCreationForm
    form = CuentaUserChangeForm
    inlines = (CuentaInline,)
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Información personal", {"fields": ("first_name", "last_name", "email")}),
        ("Estado de la cuenta", {"fields": ("is_active", "is_staff")}),
        ("Fechas", {"fields": ("last_login", "date_joined")}),
    )
    readonly_fields = ("is_staff", "last_login", "date_joined")
    list_display = (
        "email",
        "estado_verificacion",
        "is_active",
        "is_staff",
    )
    list_display_links = ("email",)
    list_filter = (VerificacionCorreoFilter, "is_active", "is_staff")
    search_fields = ("email", "username")
    ordering = ("email",)
    actions = ("reenviar_verificacion", "delete_selected")
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "username", "password1", "password2", "activa"),
        }),
    )

    def get_inline_instances(self, request, obj=None):
        if obj is None:
            return []
        return super().get_inline_instances(request, obj)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.is_active = form.cleaned_data["activa"]
        super().save_model(request, obj, form, change)
        correo = obj.email.strip().lower()
        if correo:
            defaults = {"correo": correo, "activa": obj.is_active}
            correo_anterior = (form.initial.get("email") or "").strip().lower()
            correo_cambio = not change or correo != correo_anterior
            if correo_cambio:
                defaults["correo_verificado"] = False
            cuenta, creada = Cuenta.objects.update_or_create(
                usuario=obj,
                defaults=defaults,
            )
            if correo_cambio or creada:
                programar_verificacion_correo(request, cuenta)
                self.message_user(
                    request,
                    "Se programó el envío del enlace de verificación del correo.",
                    level=messages.INFO,
                )

    @admin.display(
        description="Verificación del correo",
        ordering="cuenta__correo_verificado",
    )
    def estado_verificacion(self, obj):
        try:
            return "Verificado" if obj.cuenta.correo_verificado else "Pendiente"
        except Cuenta.DoesNotExist:
            return "Sin cuenta asociada"

    @admin.action(description="Reenviar enlace de verificación a las seleccionadas")
    def reenviar_verificacion(self, request, queryset):
        cuentas_pendientes = Cuenta.objects.filter(
            usuario__in=queryset,
            correo_verificado=False,
        ).select_related("usuario")
        cantidad = 0
        for cuenta in cuentas_pendientes:
            programar_verificacion_correo(request, cuenta)
            cantidad += 1
        self.message_user(
            request,
            f"Se programó el envío de {cantidad} enlace(s) de verificación.",
            level=messages.INFO if cantidad else messages.WARNING,
        )


@admin.register(IntentoInicioSesion)
class IntentoInicioSesionAdmin(admin.ModelAdmin):
    list_display = ("correo_ingresado", "fecha", "resultado", "cuenta")
    list_filter = ("resultado", "fecha")
    search_fields = ("correo_ingresado", "cuenta__correo")
    readonly_fields = ("correo_ingresado", "fecha", "resultado", "cuenta")

    def has_add_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("cuentas.view_intentoiniciosesion")

    def has_change_permission(self, request, obj=None):
        return False

@admin.register(Group)
class GrupoAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)
    fields = ("name", "permissions")
    readonly_fields = ("name", "permissions")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RolSistema)
class RolSistemaAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "grupo", "protegido", "personalizable", "activo")
    list_filter = ("protegido", "personalizable", "activo")
    search_fields = ("codigo", "nombre", "grupo__name")
    readonly_fields = (
        "codigo",
        "nombre",
        "descripcion",
        "grupo",
        "protegido",
        "personalizable",
        "activo",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(GrupoOrganizacional)
class GrupoOrganizacionalAdmin(admin.ModelAdmin):
    list_display = (
        "codigo",
        "nombre",
        "rol",
        "activo",
        "cupo_maximo",
        "minimo_administradores",
    )
    list_filter = ("activo",)
    search_fields = ("codigo", "nombre", "rol__codigo", "rol__nombre")

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.es_grupo_administracion:
            return tuple(
                field.name for field in self.model._meta.fields
            ) + ("usuarios", "permisos")
        return super().get_readonly_fields(request, obj)

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.es_grupo_administracion:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.es_grupo_administracion:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Bitacora)
class BitacoraAdmin(admin.ModelAdmin):
    list_display = ("fecha", "ejecutor", "accion", "entidad", "entidad_id")
    list_filter = ("accion", "entidad", "fecha")
    search_fields = ("ejecutor__username", "ejecutor__email", "accion", "entidad")
    readonly_fields = (
        "ejecutor",
        "accion",
        "entidad",
        "entidad_id",
        "valor_anterior",
        "valor_nuevo",
        "fecha",
        "direccion_ip",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False