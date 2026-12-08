from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission

from .models import Cuenta
from .permissions import MODELOS_PERMISOS_ADMIN, nombres_permisos_admin
from .roles import es_administrador


class EmailVerificationBackend(ModelBackend):
    def get_user(self, user_id):
        # Trae la cuenta junto con el usuario: ahorra un viaje a la base en cada pantalla.
        UserModel = get_user_model()
        try:
            user = UserModel._default_manager.select_related("cuenta").get(pk=user_id)
        except (UserModel.DoesNotExist, ValueError, TypeError, OverflowError):
            return None
        return user if self.user_can_authenticate(user) else None

    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False

        try:
            cuenta = user.cuenta
        except Cuenta.DoesNotExist:
            return user.is_superuser

        return cuenta.correo_verificado

    def get_group_permissions(self, user_obj, obj=None):
        permisos = super().get_group_permissions(user_obj, obj)
        if obj is None and user_obj.is_active and user_obj.pk:
            if es_administrador(user_obj):
                permisos.update(
                    f"{app_label}.{codename}"
                    for app_label, codename in Permission.objects.values_list(
                        "content_type__app_label",
                        "codename",
                    )
                )
                return permisos

            permisos.difference_update(nombres_permisos_admin())
            permisos_grupo = user_obj.grupos_organizacionales.filter(
                activo=True,
            ).values_list(
                "permisos__content_type__app_label",
                "permisos__content_type__model",
                "permisos__codename",
            )
            modelos_admin = set(MODELOS_PERMISOS_ADMIN)
            for app_label, modelo, codename in permisos_grupo:
                if (
                    app_label
                    and codename
                    and not codename.startswith("delete_")
                    and (app_label, modelo) not in modelos_admin
                ):
                    permisos.add(f"{app_label}.{codename}")
        return permisos

    def get_user_permissions(self, user_obj, obj=None):
        permisos = super().get_user_permissions(user_obj, obj)
        if (
            obj is None
            and user_obj.is_active
            and user_obj.pk
            and not es_administrador(user_obj)
        ):
            permisos.difference_update(nombres_permisos_admin())
        return permisos
