from django.contrib.auth.models import Permission
from django.db.models import Q


MODELOS_PERMISOS_ADMIN = (
    ("auth", "user"),
    ("auth", "group"),
    ("auth", "permission"),
    ("cuentas", "cuenta"),
    ("cuentas", "rolsistema"),
    ("cuentas", "grupoorganizacional"),
)


def permisos_admin_queryset():
    filtro = Q(pk__in=[])
    for app_label, modelo in MODELOS_PERMISOS_ADMIN:
        filtro |= Q(
            content_type__app_label=app_label,
            content_type__model=modelo,
        )
    return Permission.objects.filter(filtro)


def nombres_permisos_admin():
    return {
        f"{app_label}.{codename}"
        for app_label, codename in permisos_admin_queryset().values_list(
            "content_type__app_label",
            "codename",
        )
    }
