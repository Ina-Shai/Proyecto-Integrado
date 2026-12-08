"""Crea la primera cuenta de administración (o una adicional) sin usar el panel.

Sirve para el servidor, donde el plan gratuito de Render no ofrece consola:
se ejecuta desde tu computador apuntando la variable DATABASE_URL a la base de producción.

    python manage.py crear_administrador --correo sandra@ejemplo.cl --nombre Sandra --apellidos Apellido

La contraseña se pide en pantalla (no queda en el historial ni en ningún archivo).
"""
import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from cuentas.models import Cuenta
from cuentas.roles import NOMBRE_GRUPO_ADMINISTRADOR


class Command(BaseCommand):
    help = "Crea una cuenta de administración con correo verificado y rol Administrador."

    def add_arguments(self, parser):
        parser.add_argument("--correo", required=True)
        parser.add_argument("--nombre", default="")
        parser.add_argument("--apellidos", default="")
        parser.add_argument("--usuario", default="", help="Nombre de usuario; por defecto, lo anterior a la @ del correo.")

    def handle(self, *args, **opciones):
        correo = opciones["correo"].strip().lower()
        try:
            validate_email(correo)
        except ValidationError:
            raise CommandError("El correo no es válido.")
        usuario_nombre = opciones["usuario"].strip() or correo.split("@")[0]
        User = get_user_model()
        if Cuenta.objects.filter(correo__iexact=correo).exists() or User.objects.filter(username__iexact=usuario_nombre).exists():
            raise CommandError("Ya existe una cuenta con ese correo o nombre de usuario.")

        clave = getpass.getpass("Contraseña: ")
        if clave != getpass.getpass("Repite la contraseña: "):
            raise CommandError("Las contraseñas no coinciden.")
        try:
            validate_password(clave)
        except ValidationError as exc:
            raise CommandError("Contraseña poco segura: " + " ".join(exc.messages))

        with transaction.atomic():
            usuario = User.objects.create(
                username=usuario_nombre, email=correo, first_name=opciones["nombre"],
                last_name=opciones["apellidos"], is_staff=True, is_superuser=True, is_active=True,
            )
            usuario.set_password(clave)
            usuario.save(update_fields=("password",))
            grupo, _ = Group.objects.get_or_create(name=NOMBRE_GRUPO_ADMINISTRADOR)
            usuario.groups.add(grupo)
            Cuenta.objects.create(usuario=usuario, correo=correo, activa=True, correo_verificado=True)
        self.stdout.write(self.style.SUCCESS(f"Cuenta de administración creada: {correo}"))
