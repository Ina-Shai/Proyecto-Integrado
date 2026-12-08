import re
import unicodedata

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db.models import Q

from .models import (
    GrupoOrganizacional,
    RolSistema,
    formatear_nombre_rol,
)


def roles_sistema_asignables():
    return (
        Group.objects.filter(
            rol_sistema__activo=True,
            rol_sistema__protegido=False,
        )
        .select_related("rol_sistema")
        .order_by("rol_sistema__nombre")
    )


def usuarios_del_rol(rol, solo_activos=True):
    User = get_user_model()
    usuarios = User.objects.all()
    if rol.codigo == "ADMIN_SYS":
        usuarios = usuarios.filter(
            Q(groups=rol.grupo) | Q(is_superuser=True)
        )
    else:
        usuarios = usuarios.filter(groups=rol.grupo)
    if solo_activos:
        usuarios = usuarios.filter(is_active=True).filter(
            Q(cuenta__isnull=True) | Q(cuenta__activa=True)
        )
    return usuarios.distinct().order_by(
        "first_name",
        "last_name",
        "username",
    )


def usuarios_elegibles_grupo(rol=None):
    User = get_user_model()
    usuarios = User.objects.filter(is_active=True).filter(
        Q(cuenta__isnull=True) | Q(cuenta__activa=True)
    )
    if rol is not None and rol.codigo == "ADMIN_SYS":
        usuarios = usuarios.filter(
            Q(groups=rol.grupo) | Q(is_superuser=True)
        )
    return usuarios.distinct().order_by(
        "first_name",
        "last_name",
        "username",
    )


class LoginForm(forms.Form):
    email = forms.CharField(
        max_length=254,
        label="Correo electrónico",
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autofocus": True,
                "class": "control",
                "inputmode": "email",
                "placeholder": "nombre@ejemplo.com",
                "required": True,
            }
        ),
    )
    password = forms.CharField(
        label="Contraseña",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "class": "control",
                "placeholder": "Ingresa tu contraseña",
                "required": True,
            }
        ),
    )


NOMBRES_REGEX = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ -]{2,60}$")
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_.-]{4,25}$")


class RolUsuarioChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        rol_sistema = getattr(obj, "rol_sistema", None)
        if rol_sistema:
            return rol_sistema.nombre_formateado
        return formatear_nombre_rol(obj.name)


class CrearUsuarioForm(forms.Form):
    nombre = forms.CharField(
        max_length=60,
        label="Nombre",
        widget=forms.TextInput(attrs={"placeholder": "Ej. María"}),
    )
    apellidos = forms.CharField(
        max_length=60,
        label="Apellidos",
        widget=forms.TextInput(attrs={"placeholder": "Ej. Torres Gómez"}),
    )
    correo = forms.EmailField(
        max_length=120,
        label="Correo electrónico",
        widget=forms.EmailInput(attrs={"placeholder": "nombre@correo.com"}),
    )
    username = forms.CharField(
        max_length=25,
        label="Nombre de usuario",
        widget=forms.TextInput(attrs={"placeholder": "Ej. maria.torres"}),
    )
    rol = RolUsuarioChoiceField(
        queryset=roles_sistema_asignables(),
        label="Rol",
        empty_label="Selecciona un rol",
    )
    password1 = forms.CharField(
        label="Contraseña inicial",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Mínimo 8 caracteres, no solo números. Entrégasela a la persona para su primer ingreso.",
    )
    password2 = forms.CharField(
        label="Repite la contraseña",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    activo = forms.BooleanField(
        required=False,
        initial=True,
        label="Usuario activo",
    )

    def clean_nombre(self):
        nombre = self.cleaned_data["nombre"].strip()
        if not NOMBRES_REGEX.fullmatch(nombre):
            raise ValidationError(
                "Ingrese un nombre válido (solo letras, entre 2 y 60 caracteres)."
            )
        return nombre

    def clean_apellidos(self):
        apellidos = self.cleaned_data["apellidos"].strip()
        if not NOMBRES_REGEX.fullmatch(apellidos):
            raise ValidationError(
                "Ingrese un nombre válido (solo letras, entre 2 y 60 caracteres)."
            )
        return apellidos

    def clean_correo(self):
        correo = self.cleaned_data["correo"].strip().lower()
        if len(correo) > 120:
            raise ValidationError(
                "El formato del correo electrónico no es válido "
                "(ejemplo: usuario@empresa.com)."
            )

        from django.contrib.auth import get_user_model
        from cuentas.models import Cuenta

        User = get_user_model()
        if Cuenta.objects.filter(correo__iexact=correo).exists():
            raise ValidationError(
                "El correo electrónico ingresado ya se encuentra registrado en el sistema."
            )
        if User.objects.filter(email__iexact=correo).exists():
            raise ValidationError(
                "El correo electrónico ingresado ya se encuentra registrado en el sistema."
            )
        return correo

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if not USERNAME_REGEX.fullmatch(username):
            raise ValidationError(
                "El nombre de usuario no está disponible o contiene caracteres no permitidos."
            )

        from django.contrib.auth import get_user_model

        if get_user_model().objects.filter(username__iexact=username).exists():
            raise ValidationError(
                "Ese nombre de usuario ya está en uso. Prueba con otro (por ejemplo, nombre.apellido)."
            )
        return username

    def clean(self):
        datos = super().clean()
        clave1, clave2 = datos.get("password1"), datos.get("password2")
        if clave1 and clave2:
            if clave1 != clave2:
                self.add_error("password2", "Las contraseñas no coinciden.")
            else:
                from django.contrib.auth.password_validation import validate_password

                try:
                    validate_password(clave1)
                except ValidationError as exc:
                    self.add_error("password1", exc)
        return datos


class EditarUsuarioForm(forms.Form):
    nombre = forms.CharField(
        max_length=60,
        label="Nombre",
    )
    apellidos = forms.CharField(
        max_length=60,
        label="Apellidos",
    )
    correo = forms.EmailField(
        max_length=120,
        label="Correo electrónico",
    )
    rol = RolUsuarioChoiceField(
        queryset=roles_sistema_asignables(),
        label="Rol",
    )
    activo = forms.BooleanField(
        required=False,
        label="Usuario activo",
    )

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        if usuario is not None and (
            usuario.is_superuser
            or usuario.groups.filter(name="ADMIN_SYS").exists()
        ):
            rol_actual = usuario.groups.filter(
                rol_sistema__protegido=True
            ).first()
            self.fields["rol"].queryset = (
                Group.objects.filter(pk=rol_actual.pk)
                if rol_actual
                else Group.objects.none()
            )
            self.fields["rol"].required = False
            self.fields["rol"].disabled = True

    def clean_nombre(self):
        nombre = self.cleaned_data["nombre"].strip()
        if not NOMBRES_REGEX.fullmatch(nombre):
            raise ValidationError(
                "Ingrese un nombre válido (solo letras, entre 2 y 60 caracteres)."
            )
        return nombre

    def clean_apellidos(self):
        apellidos = self.cleaned_data["apellidos"].strip()
        if not NOMBRES_REGEX.fullmatch(apellidos):
            raise ValidationError(
                "Ingrese un nombre válido (solo letras, entre 2 y 60 caracteres)."
            )
        return apellidos

    def clean_correo(self):
        correo = self.cleaned_data["correo"].strip().lower()
        if len(correo) > 120:
            raise ValidationError(
                "El formato del correo electrónico no es válido "
                "(ejemplo: usuario@empresa.com)."
            )

        from django.contrib.auth import get_user_model
        from cuentas.models import Cuenta

        User = get_user_model()
        cuentas = Cuenta.objects.filter(correo__iexact=correo)
        usuarios = User.objects.filter(email__iexact=correo)
        if self.usuario is not None:
            cuentas = cuentas.exclude(usuario=self.usuario)
            usuarios = usuarios.exclude(pk=self.usuario.pk)
        if cuentas.exists() or usuarios.exists():
            raise ValidationError(
                "El correo electrónico ingresado ya se encuentra registrado en el sistema."
            )
        return correo


class CrearRolSistemaForm(forms.Form):
    nombre = forms.CharField(
        max_length=100,
        label="Nombre del rol",
        widget=forms.TextInput(
            attrs={"placeholder": "Ej. Coordinación de inventario"}
        ),
    )
    descripcion = forms.CharField(
        required=False,
        label="Descripción",
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    permisos = forms.ModelMultipleChoiceField(
        queryset=Permission.objects.none(),
        required=False,
        label="Permisos del rol",
        widget=forms.CheckboxSelectMultiple,
    )

    def clean_nombre(self):
        nombre = self.cleaned_data["nombre"].strip()
        if not nombre:
            raise ValidationError("Ingresa un nombre para el rol.")
        nombre_normalizado = unicodedata.normalize("NFKC", nombre).casefold()
        nombres_existentes = RolSistema.objects.values_list("nombre", flat=True)
        if any(
            unicodedata.normalize("NFKC", existente).casefold()
            == nombre_normalizado
            for existente in nombres_existentes
        ):
            raise ValidationError("Ya existe un rol con ese nombre.")
        return nombre

    def clean_permisos(self):
        permisos = self.cleaned_data["permisos"]
        if not permisos:
            raise ValidationError("Selecciona al menos un permiso para el rol.")
        return permisos


class CrearGrupoOrganizacionalForm(forms.ModelForm):
    usuarios = forms.ModelMultipleChoiceField(
        queryset=usuarios_elegibles_grupo(),
        required=False,
        label="Usuarios que ingresarán al grupo",
        help_text=(
            "Elige usuarios activos existentes. Para seleccionar varios, "
            "mantén Ctrl (Windows) o Cmd (Mac). Sus roles no cambiarán."
        ),
        widget=forms.SelectMultiple(attrs={"size": 8}),
    )

    class Meta:
        model = GrupoOrganizacional
        fields = (
            "nombre",
            "descripcion",
            "permisos",
            "cupo_maximo",
            "minimo_administradores",
            "activo",
        )
        labels = {
            "nombre": "Nombre del grupo",
            "descripcion": "Descripción del grupo",
            "permisos": "Permisos del grupo",
            "cupo_maximo": "Cupo máximo",
            "minimo_administradores": "Usuarios administrativos mínimos",
            "activo": "Grupo activo",
        }
        widgets = {
            "descripcion": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(
            (
                "nombre",
                "descripcion",
                "permisos",
                "usuarios",
                "cupo_maximo",
                "minimo_administradores",
                "activo",
            )
        )
        self.fields["usuarios"].queryset = usuarios_elegibles_grupo()

    def clean_cupo_maximo(self):
        cupo = self.cleaned_data["cupo_maximo"]
        if cupo is not None and cupo < 1:
            raise ValidationError("El cupo máximo debe ser al menos 1.")
        return cupo

    def clean(self):
        cleaned = super().clean()
        usuarios = cleaned.get("usuarios")
        cupo = cleaned.get("cupo_maximo")
        minimo_administradores = cleaned.get("minimo_administradores")

        if usuarios is not None and cupo is not None and usuarios.count() > cupo:
            self.add_error(
                "cupo_maximo",
                "El cupo máximo no puede ser menor que la cantidad de usuarios seleccionados.",
            )

        if usuarios is not None and minimo_administradores is not None:
            administradores = usuarios.filter(
                Q(is_superuser=True) | Q(groups__name="ADMIN_SYS")
            ).distinct().count()
            if administradores < minimo_administradores:
                self.add_error(
                    "minimo_administradores",
                    "La cantidad mínima de usuarios administrativos supera "
                    "los administradores seleccionados.",
                )
        return cleaned


class EditarGrupoOrganizacionalForm(forms.ModelForm):
    usuarios = forms.ModelMultipleChoiceField(
        queryset=get_user_model().objects.none(),
        required=False,
        label="Usuarios que ingresarán al grupo",
        help_text=(
            "Elige usuarios activos existentes. Para seleccionar varios, "
            "mantén Ctrl (Windows) o Cmd (Mac). Sus roles no cambiarán."
        ),
        widget=forms.SelectMultiple(attrs={"size": 8}),
    )

    class Meta:
        model = GrupoOrganizacional
        fields = (
            "nombre",
            "descripcion",
            "permisos",
            "usuarios",
            "activo",
            "cupo_maximo",
            "minimo_administradores",
        )
        labels = {
            "nombre": "Nombre del grupo",
            "descripcion": "Descripción del grupo",
            "permisos": "Permisos del grupo",
            "usuarios": "Usuarios que ingresarán al grupo",
            "activo": "Grupo activo",
            "cupo_maximo": "Cupo máximo",
            "minimo_administradores": "Usuarios administrativos mínimos",
        }
        widgets = {
            "descripcion": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            elegibles = usuarios_elegibles_grupo(self.instance.rol)
            existentes = self.instance.usuarios.values("pk")
            self.fields["usuarios"].queryset = (
                get_user_model().objects.filter(
                    Q(pk__in=elegibles.values("pk")) | Q(pk__in=existentes)
                )
                .distinct()
                .order_by("first_name", "last_name", "username")
            )

    def clean_cupo_maximo(self):
        cupo = self.cleaned_data["cupo_maximo"]
        if cupo is not None and cupo < 1:
            raise ValidationError("El cupo máximo debe ser al menos 1.")
        return cupo

    def clean(self):
        cleaned = super().clean()
        activo = cleaned.get("activo")
        cupo = cleaned.get("cupo_maximo")
        usuarios = cleaned.get("usuarios")
        if (
            self.instance.pk
            and not activo
            and usuarios is not None
            and usuarios.exclude(
                pk__in=self.instance.usuarios.values("pk")
            ).exists()
        ):
            self.add_error(
                "usuarios",
                "No puede agregar usuarios a un grupo inactivo.",
            )
        if activo and cupo is not None and usuarios is not None:
            usuarios_activos = usuarios.filter(is_active=True).count()
            if usuarios_activos > cupo:
                raise ValidationError(
                    "El cupo máximo no puede ser menor que la cantidad "
                    "de usuarios seleccionados."
                )
        minimo_administradores = cleaned.get("minimo_administradores")
        if usuarios is not None and minimo_administradores is not None:
            administradores = usuarios.filter(
                is_active=True,
            ).filter(
                Q(is_superuser=True) | Q(groups__name="ADMIN_SYS")
            ).filter(
                Q(cuenta__isnull=True) | Q(cuenta__activa=True)
            ).distinct().count()
            if administradores < minimo_administradores:
                self.add_error(
                    "minimo_administradores",
                    "El grupo no cuenta con suficientes usuarios administradores "
                    "para cumplir el mínimo indicado.",
                )
        return cleaned
