from django.contrib.auth.models import Group, Permission
from django.db.models.signals import post_migrate
from django.dispatch import receiver


MODELOS_INVENTARIO = (
    "categoria",
    "unidadmedida",
    "producto",
    "lote",
    "marca",
    "sede",
    "ubicacion",
    "saldolote",
    "movimiento",
)

PERMISOS_ROLES_BASE = {
    "ADMIN_SYS": {
        "inventario": MODELOS_INVENTARIO,
        "cuentas": ("cuenta", "intentoiniciosesion", "rolsistema"),
        "auth": ("user", "group", "permission"),
    },
    "GESTOR_OP": {"inventario": MODELOS_INVENTARIO},
    "OPERADOR": {
        "inventario": ("producto", "lote", "marca", "movimiento"),
    },
    "AUDITOR": {
        "inventario": ("producto", "lote", "marca", "movimiento"),
    },
    "CONSULTA": {
        "inventario": ("producto", "lote", "marca"),
    },
}

ACCIONES_ROLES_BASE = {
    "GESTOR_OP": ("view", "add", "change", "delete"),
    "OPERADOR": ("view", "add", "change"),
    "AUDITOR": ("view",),
    "CONSULTA": ("view",),
}


@receiver(post_migrate, dispatch_uid="cuentas.permisos_roles_base")
def asignar_permisos_roles_base(sender, using, **kwargs):
    if sender.label != "cuentas":
        return

    for codigo_rol, permisos_por_app in PERMISOS_ROLES_BASE.items():
        grupo = Group.objects.using(using).filter(name=codigo_rol).first()
        if grupo is None:
            continue
        if codigo_rol == "ADMIN_SYS":
            grupo.permissions.set(Permission.objects.using(using).all())
            continue
        if grupo.permissions.using(using).exists():
            continue

        acciones = ACCIONES_ROLES_BASE.get(
            codigo_rol,
            ("view", "add", "change", "delete"),
        )
        permisos_ids = set()
        for app_label, modelos in permisos_por_app.items():
            codenames = {
                f"{accion}_{modelo}"
                for modelo in modelos
                for accion in acciones
            }
            permisos_ids.update(
                Permission.objects.using(using)
                .filter(
                    content_type__app_label=app_label,
                    content_type__model__in=modelos,
                    codename__in=codenames,
                )
                .values_list("pk", flat=True)
            )

        if permisos_ids:
            permisos = Permission.objects.using(using).filter(pk__in=permisos_ids)
            grupo.permissions.add(*permisos)
