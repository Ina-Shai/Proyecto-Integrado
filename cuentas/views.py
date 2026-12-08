from math import ceil
from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    get_user_model,
    login as auth_login,
    logout as auth_logout,
)
from django.contrib.auth.decorators import login_not_required, permission_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import EmailValidator
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.contrib.sessions.models import Session
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.encoding import force_str
from django.utils.text import slugify
from django.db.models import CharField
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.http import (
    urlsafe_base64_decode,
)
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .forms import (
    CrearGrupoOrganizacionalForm,
    CrearRolSistemaForm,
    CrearUsuarioForm,
    EditarGrupoOrganizacionalForm,
    EditarUsuarioForm,
    LoginForm,
    usuarios_elegibles_grupo,
    usuarios_del_rol,
)
from .models import (
    Bitacora,
    Cuenta,
    GrupoOrganizacional,
    IntentoInicioSesion,
    RolSistema,
    formatear_nombre_rol,
)
from .auditoria import registrar_bitacora
from .tokens import email_verification_token_generator
from .decorators import administrador_required
from .roles import es_administrador
from .permissions import permisos_admin_queryset


MENSAJE_CREDENCIALES_INVALIDAS = "Usuario o contraseña incorrectos."
MENSAJE_CORREO_INVALIDO = "El formato del correo electrónico no es válido."
MENSAJE_CUENTA_INACTIVA = "Su cuenta se encuentra inactiva. Contacte al administrador."
INTENTOS_MAXIMOS = 5


def _tablas_cuentas_instaladas():
    tablas = connection.introspection.table_names()
    return (
        Cuenta._meta.db_table in tablas
        and IntentoInicioSesion._meta.db_table in tablas
    )


def _registrar_intento(identificador, resultado, cuenta=None):
    IntentoInicioSesion.objects.create(
        correo_ingresado=identificador[:254],
        resultado=resultado,
        cuenta=cuenta,
    )


def _obtener_cuenta_superusuario(usuario):
    cuenta = (
        Cuenta.objects.select_for_update()
        .select_related("usuario")
        .filter(usuario=usuario)
        .first()
    )
    if cuenta is not None:
        return cuenta

    correo = usuario.email.strip().lower()
    if not correo:
        return None
    try:
        EmailValidator()(correo)
    except ValidationError:
        return None
    if Cuenta.objects.filter(correo__iexact=correo).exists():
        return None

    Cuenta.objects.get_or_create(
        usuario=usuario,
        defaults={"correo": correo, "correo_verificado": True},
    )
    return (
        Cuenta.objects.select_for_update()
        .select_related("usuario")
        .filter(usuario=usuario)
        .first()
    )


def _mostrar_acceso_concedido(request, usuario):
    auth_login(request, usuario)
    if es_administrador(usuario):
        request.session["administrador_ultima_actividad"] = (
            timezone.now().isoformat()
        )
    messages.success(
        request,
        "Acceso concedido. Redirigiendo al panel principal...",
    )
    return render(
        request,
        "login.html",
        {
            "form": LoginForm(),
            "next": "",
            "acceso_concedido": True,
            "destino": reverse("home"),
        },
    )


@login_not_required
def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    if request.method != "POST":
        return render(
            request,
            "login.html",
            {
                "form": LoginForm(),
                "next": request.GET.get("next", ""),
            },
        )

    correo_ingresado = request.POST.get("email", "").strip()
    contrasena = request.POST.get("password", "")
    form = LoginForm(request.POST)
    tablas_instaladas = _tablas_cuentas_instaladas()
    contexto = {
        "form": form,
        "next": request.POST.get("next", request.GET.get("next", "")),
    }

    if not correo_ingresado or not contrasena:
        list(messages.get_messages(request))
        if tablas_instaladas:
            _registrar_intento(
                correo_ingresado,
                IntentoInicioSesion.Resultado.CAMPOS_VACIOS,
            )
        messages.warning(request, "Debe completar todos los campos obligatorios.")
        return render(request, "login.html", contexto)

    modo_superusuario_temporal = (
        settings.DEBUG
        and settings.LOGIN_ALLOW_UNPROVISIONED_SUPERUSER
        and not tablas_instaladas
    )
    if not tablas_instaladas and not modo_superusuario_temporal:
        messages.error(
            request,
            "El sistema de cuentas todavía no está migrado. "
            "Ejecuta las migraciones antes de iniciar sesión.",
        )
        return render(request, "login.html", contexto, status=503)

    if not form.is_valid():
        if not modo_superusuario_temporal:
            _registrar_intento(
                correo_ingresado,
                IntentoInicioSesion.Resultado.CORREO_INVALIDO,
            )
        messages.error(request, MENSAJE_CORREO_INVALIDO)
        return render(request, "login.html", contexto)

    if modo_superusuario_temporal:
        messages.warning(
            request,
            "Modo temporal: la auditoría y el bloqueo se activarán al migrar la app cuentas.",
        )
        identificador = form.cleaned_data["email"].strip()
        usuario = next(
            (
                candidato
                for candidato in get_user_model().objects.filter(
                    Q(email__iexact=identificador)
                    | Q(username__iexact=identificador),
                    is_superuser=True,
                )
                if candidato.is_active and candidato.check_password(contrasena)
            ),
            None,
        )
        if usuario is None:
            messages.error(request, MENSAJE_CREDENCIALES_INVALIDAS)
            return render(request, "login.html", contexto)
        if usuario._password is not None:
            usuario.save(update_fields=("password",))
        return _mostrar_acceso_concedido(request, usuario)

    identificador = form.cleaned_data["email"].strip()
    try:
        EmailValidator()(identificador)
    except ValidationError:
        correo = None
    else:
        correo = identificador.lower()

    cuenta = None
    resultado = None
    usuario = None
    ahora = timezone.now()
    usuario_por_nombre = None

    with transaction.atomic():
        if correo is not None:
            cuenta = (
                Cuenta.objects.select_for_update()
                .select_related("usuario")
                .filter(correo=correo)
                .first()
            )

        if cuenta is None and correo is not None:
            usuario_superadmin = (
                get_user_model()
                .objects.filter(email__iexact=correo, is_superuser=True)
                .first()
            )
            if usuario_superadmin is not None:
                cuenta = _obtener_cuenta_superusuario(usuario_superadmin)

        if cuenta is None:
            usuario_por_nombre = get_user_model().objects.filter(
                username=identificador
            ).first()
            if usuario_por_nombre is not None:
                cuenta = (
                    Cuenta.objects.select_for_update()
                    .select_related("usuario")
                    .filter(usuario=usuario_por_nombre)
                    .first()
                )
                if cuenta is None and usuario_por_nombre.is_superuser:
                    cuenta = _obtener_cuenta_superusuario(usuario_por_nombre)

        if (
            cuenta is None
            and usuario_por_nombre is not None
            and usuario_por_nombre.is_superuser
            and not usuario_por_nombre.email.strip()
        ):
            if not usuario_por_nombre.is_active:
                resultado = IntentoInicioSesion.Resultado.CUENTA_INACTIVA
            elif usuario_por_nombre.check_password(contrasena):
                usuario = usuario_por_nombre
                if usuario._password is not None:
                    usuario.save(update_fields=("password",))
                resultado = IntentoInicioSesion.Resultado.EXITOSO
            else:
                resultado = IntentoInicioSesion.Resultado.CONTRASENA_INCORRECTA
        elif cuenta is None:
            if correo is None and "@" in identificador:
                resultado = IntentoInicioSesion.Resultado.CORREO_INVALIDO
            else:
                resultado = IntentoInicioSesion.Resultado.USUARIO_INEXISTENTE
        else:
            if cuenta.bloqueada_hasta is not None and not cuenta.esta_bloqueada(ahora):
                cuenta.intentos_fallidos = 0
                cuenta.bloqueada_hasta = None
            if cuenta.esta_bloqueada(ahora):
                resultado = IntentoInicioSesion.Resultado.CUENTA_BLOQUEADA
            elif not cuenta.activa or not cuenta.usuario.is_active:
                resultado = IntentoInicioSesion.Resultado.CUENTA_INACTIVA
            elif not cuenta.usuario.check_password(contrasena):
                cuenta.intentos_fallidos += 1
                if cuenta.intentos_fallidos >= INTENTOS_MAXIMOS:
                    cuenta.bloquear_temporalmente(ahora)
                    resultado = IntentoInicioSesion.Resultado.CUENTA_BLOQUEADA
                else:
                    resultado = IntentoInicioSesion.Resultado.CONTRASENA_INCORRECTA
                cuenta.save(update_fields=("intentos_fallidos", "bloqueada_hasta"))
            elif not cuenta.correo_verificado:
                cuenta.intentos_fallidos = 0
                cuenta.bloqueada_hasta = None
                cuenta.save(update_fields=("intentos_fallidos", "bloqueada_hasta"))
                resultado = IntentoInicioSesion.Resultado.CORREO_NO_VERIFICADO
            else:
                usuario = cuenta.usuario
                cuenta.intentos_fallidos = 0
                cuenta.bloqueada_hasta = None
                cuenta.save(update_fields=("intentos_fallidos", "bloqueada_hasta"))
                if usuario._password is not None:
                    usuario.save(update_fields=("password",))
                resultado = IntentoInicioSesion.Resultado.EXITOSO

        _registrar_intento(correo_ingresado, resultado, cuenta)

    if usuario is None:
        if resultado == IntentoInicioSesion.Resultado.CORREO_INVALIDO:
            messages.error(request, MENSAJE_CORREO_INVALIDO)
        elif resultado == IntentoInicioSesion.Resultado.CUENTA_BLOQUEADA:
            minutos_restantes = max(
                1,
                ceil((cuenta.bloqueada_hasta - timezone.now()).total_seconds() / 60),
            )
            unidad_tiempo = "minuto" if minutos_restantes == 1 else "minutos"
            messages.warning(
                request,
                "Cuenta ha sido bloqueada temporalmente por motivos de seguridad. "
                f"Intente nuevamente en {minutos_restantes} {unidad_tiempo}.",
            )
        elif resultado == IntentoInicioSesion.Resultado.CUENTA_INACTIVA:
            messages.error(request, MENSAJE_CUENTA_INACTIVA)
        elif resultado == IntentoInicioSesion.Resultado.CORREO_NO_VERIFICADO:
            messages.error(
                request,
                "Confirma la propiedad de tu correo electrónico desde el enlace enviado "
                "antes de iniciar sesión.",
            )
        else:
            messages.error(request, MENSAJE_CREDENCIALES_INVALIDAS)
        return render(request, "login.html", contexto)

    return _mostrar_acceso_concedido(request, usuario)


@never_cache
@login_not_required
@require_http_methods(["GET", "POST"])
def verify_email_view(request, uidb64, token):
    user_model = get_user_model()
    try:
        user_id = force_str(urlsafe_base64_decode(uidb64))
        usuario = user_model._default_manager.get(pk=user_id)
    except (TypeError, ValueError, OverflowError, user_model.DoesNotExist):
        usuario = None

    if usuario is None or not email_verification_token_generator.check_token(
        usuario,
        token,
    ):
        return render(
            request,
            "cuentas/verify_email.html",
            {"estado": "invalido"},
            status=400,
        )

    cuenta = Cuenta.objects.filter(usuario=usuario).first()
    if cuenta is None:
        return render(
            request,
            "cuentas/verify_email.html",
            {"estado": "invalido"},
            status=400,
        )

    if cuenta.correo_verificado:
        estado = "ya_verificado"
    elif request.method == "POST":
        cuenta.correo_verificado = True
        cuenta.save(update_fields=("correo_verificado",))
        estado = "verificado"
    else:
        estado = "confirmar"

    return render(
        request,
        "cuentas/verify_email.html",
        {"estado": estado},
    )


@require_POST
def logout_view(request):
    request.session.pop("administrador_ultima_actividad", None)
    auth_logout(request)
    return redirect("login")


def _contexto_panel_gestion_usuarios(request):
    User = get_user_model()
    todos_usuarios = (
        User.objects
        .select_related("cuenta")
        .prefetch_related("groups")
        .order_by("-date_joined")
    )
    consulta = request.GET.get("q", "").strip()
    estado = request.GET.get("estado", "").strip()
    grupo_id = request.GET.get("grupo", "").strip()

    usuarios = todos_usuarios
    if consulta:
        usuarios = usuarios.filter(
            Q(first_name__icontains=consulta)
            | Q(last_name__icontains=consulta)
            | Q(username__icontains=consulta)
            | Q(email__icontains=consulta)
            | Q(cuenta__correo__icontains=consulta)
        )
    if estado == "activo":
        usuarios = usuarios.filter(is_active=True).filter(
            Q(cuenta__activa=True) | Q(cuenta__isnull=True)
        )
    elif estado == "inactivo":
        usuarios = usuarios.filter(
            Q(is_active=False) | Q(cuenta__activa=False)
        )
    if grupo_id:
        usuarios = usuarios.filter(groups__pk=grupo_id).distinct()

    page_obj = Paginator(usuarios, 20).get_page(request.GET.get("page"))
    roles = list(
        RolSistema.objects.select_related("grupo").order_by("grupo__name")
    )
    nombres_roles = {rol.grupo_id: rol.nombre for rol in roles}
    etiquetas_roles_grupo = {
        rol.grupo_id: rol.nombre_formateado
        for rol in roles
    }
    roles_resumen = []
    for rol in roles:
        filtro_usuarios = Q(groups=rol.grupo)
        if rol.codigo == "ADMIN_SYS":
            filtro_usuarios |= Q(is_superuser=True)
        roles_resumen.append(
            {
                "nombre": etiquetas_roles_grupo[rol.grupo_id],
                "total": User.objects.filter(filtro_usuarios).distinct().count(),
            }
        )

    usuarios_lista = []
    actualizado_id = request.GET.get("actualizado")
    creado_id = request.GET.get("creado")
    resaltado_id = actualizado_id or creado_id
    for usuario in page_obj.object_list:
        grupos_usuario = list(usuario.groups.all())
        rol = next(
            (
                etiquetas_roles_grupo[grupo.pk]
                for grupo in grupos_usuario
                if grupo.pk in nombres_roles
            ),
            "Administrador" if usuario.is_superuser else "Sin rol",
        )
        cuenta = getattr(usuario, "cuenta", None)
        activo = usuario.is_active and (
            cuenta.activa if cuenta is not None else True
        )
        usuarios_lista.append(
            {
                "usuario": usuario,
                "correo": cuenta.correo if cuenta is not None else usuario.email,
                "rol": rol,
                "es_administrador": usuario.is_superuser
                or any(grupo.name == "ADMIN_SYS" for grupo in grupos_usuario),
                "activo": activo,
                "correo_verificado": (
                    cuenta.correo_verificado if cuenta is not None else False
                ),
                "resaltado": str(usuario.pk) == str(resaltado_id),
                "creado": str(usuario.pk) == str(creado_id),
            }
        )

    total_usuarios = todos_usuarios.count()
    usuarios_activos = todos_usuarios.filter(
        is_active=True,
    ).filter(
        Q(cuenta__activa=True) | Q(cuenta__isnull=True)
    ).count()
    return {
        "roles_sistema": roles,
        "roles_resumen": roles_resumen,
        "grupos": Group.objects.filter(
            rol_sistema__isnull=False
        ).order_by("name"),
        "page_obj": page_obj,
        "usuarios": usuarios_lista,
        "consulta": consulta,
        "estado": estado,
        "grupo_id": grupo_id,
        "total_usuarios": total_usuarios,
        "usuarios_activos": usuarios_activos,
        "usuarios_inactivos": total_usuarios - usuarios_activos,
        "primer_resultado": (
            page_obj.start_index() if page_obj.object_list else 0
        ),
        "ultimo_resultado": page_obj.end_index(),
        "resaltado_id": resaltado_id,
    }


@administrador_required
def gestion_roles_view(request):
    contexto = _contexto_panel_gestion_usuarios(request)
    return render(
        request,
        "cuentas/gestion_roles.html",
        contexto,
    )


@administrador_required
@require_http_methods(["GET", "POST"])
def crear_usuario_view(request):
    if request.method == "POST":
        form = CrearUsuarioForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            with transaction.atomic():
                usuario = get_user_model().objects.create(
                    username=datos["username"],
                    email=datos["correo"],
                    first_name=datos["nombre"],
                    last_name=datos["apellidos"],
                    is_active=datos["activo"],
                )
                usuario.set_password(datos["password1"])
                usuario.save(
                    update_fields=("password", "is_active")
                )
                usuario.groups.add(datos["rol"])
                # Sin servicio de correo contratado, quien crea la cuenta responde por el correo.
                Cuenta.objects.create(
                    usuario=usuario,
                    correo=datos["correo"],
                    activa=datos["activo"],
                    correo_verificado=True,
                )

            registrar_bitacora(
                request,
                "crear_usuario",
                "Usuario",
                usuario.pk,
                anterior={},
                nuevo={
                    "username": usuario.username,
                    "correo": datos["correo"],
                    "rol": datos["rol"].name,
                    "activo": datos["activo"],
                },
            )

            messages.success(
                request,
                "Usuario creado. Ya puede ingresar con su nombre de usuario o correo y la contraseña que definiste.",
            )
            return redirect(f"{reverse('gestion_roles')}?creado={usuario.pk}")
        messages.error(
            request,
            "Revisa los datos del formulario antes de guardar.",
        )

    else:
        form = CrearUsuarioForm()

    contexto = _contexto_panel_gestion_usuarios(request)
    contexto["form"] = form
    return render(
        request,
        "cuentas/crear_usuario.html",
        contexto,
    )


def _usuario_admin_activo(usuario):
    if not usuario.is_active:
        return False
    try:
        cuenta_activa = usuario.cuenta.activa
    except Cuenta.DoesNotExist:
        cuenta_activa = True
    return cuenta_activa and es_administrador(usuario)


@administrador_required
@require_http_methods(["GET", "POST"])
def editar_usuario_view(request, pk):
    usuario = get_object_or_404(
        get_user_model().objects.select_related("cuenta").prefetch_related("groups"),
        pk=pk,
    )
    if es_administrador(usuario):
        raise PermissionDenied(
            "Las cuentas de Administrador son de solo lectura."
        )
    rol_actual = (
        usuario.groups.filter(
            rol_sistema__activo=True,
            rol_sistema__protegido=False,
        )
        .select_related("rol_sistema")
        .first()
    )
    try:
        cuenta = usuario.cuenta
    except Cuenta.DoesNotExist:
        cuenta = None

    datos_iniciales = {
        "nombre": usuario.first_name,
        "apellidos": usuario.last_name,
        "correo": cuenta.correo if cuenta else usuario.email,
        "rol": rol_actual,
        "activo": usuario.is_active and (cuenta.activa if cuenta else True),
    }

    if request.method == "POST":
        form = EditarUsuarioForm(
            request.POST,
            initial=datos_iniciales,
            usuario=usuario,
        )
        if form.is_valid():
            datos = form.cleaned_data

            es_propio_usuario = request.user.pk == usuario.pk
            tiene_rol_administrador = es_administrador(usuario)
            rol_enviado = request.POST.get("rol", "")
            rol_esperado = str(rol_actual.pk) if rol_actual else ""
            if tiene_rol_administrador and rol_enviado != rol_esperado:
                form.add_error(
                    "rol",
                    "El rol Administrador es fijo y no se puede modificar.",
                )

            sera_administrador = (
                tiene_rol_administrador
                or datos["rol"] is not None
                and datos["rol"].name == "ADMIN_SYS"
            )
            estaba_administrador = _usuario_admin_activo(usuario)

            if not form.errors and es_propio_usuario and (
                not datos["activo"] or not sera_administrador
            ):
                form.add_error(
                    None,
                    "Operación no permitida: No puede desactivar ni modificar "
                    "el rol de su propia cuenta de Administrador.",
                )
            elif not form.errors and estaba_administrador and not datos["activo"]:
                administradores_activos = sum(
                    1
                    for candidato in get_user_model().objects.filter(is_active=True).select_related("cuenta").prefetch_related("groups")
                    if _usuario_admin_activo(candidato)
                )
                if administradores_activos <= 1:
                    form.add_error(
                        None,
                        "Acción bloqueada: El sistema debe contar con al menos "
                        "un Administrador activo.",
                    )
            elif not form.errors and estaba_administrador and not sera_administrador:
                administradores_activos = sum(
                    1
                    for candidato in get_user_model().objects.filter(is_active=True).select_related("cuenta").prefetch_related("groups")
                    if _usuario_admin_activo(candidato)
                )
                if administradores_activos <= 1:
                    form.add_error(
                        None,
                        "Acción bloqueada: El sistema debe contar con al menos "
                        "un Administrador activo.",
                    )

            if not form.errors:
                with transaction.atomic():
                    correo_anterior = cuenta.correo if cuenta else usuario.email
                    correo_cambio = datos["correo"] != correo_anterior.strip().lower()
                    rol_anterior = ""
                    if rol_actual:
                        rol_sistema_anterior = getattr(
                            rol_actual,
                            "rol_sistema",
                            None,
                        )
                        rol_anterior = (
                            rol_sistema_anterior.nombre_formateado
                            if rol_sistema_anterior
                            else formatear_nombre_rol(rol_actual.name)
                        )

                    rol_nuevo = rol_anterior
                    if datos["rol"] is not None:
                        rol_sistema_nuevo = getattr(
                            datos["rol"],
                            "rol_sistema",
                            None,
                        )
                        rol_nuevo = (
                            rol_sistema_nuevo.nombre_formateado
                            if rol_sistema_nuevo
                            else formatear_nombre_rol(datos["rol"].name)
                        )
                    estado_anterior = datos_iniciales["activo"]

                    usuario.first_name = datos["nombre"]
                    usuario.last_name = datos["apellidos"]
                    usuario.email = datos["correo"]
                    usuario.is_active = datos["activo"]
                    if not tiene_rol_administrador:
                        usuario.is_staff = sera_administrador
                    usuario.save(
                        update_fields=(
                            "first_name",
                            "last_name",
                            "email",
                            "is_active",
                            "is_staff",
                        )
                    )

                    if not tiene_rol_administrador:
                        if rol_actual and rol_nuevo != rol_anterior:
                            grupos_anteriores = list(
                                GrupoOrganizacional.objects.filter(
                                    rol__grupo=rol_actual,
                                    usuarios=usuario,
                                )
                            )
                            for grupo_organizacional in grupos_anteriores:
                                grupo_organizacional.usuarios.remove(usuario)
                                registrar_bitacora(
                                    request,
                                    "desvincular_grupo",
                                    "Usuario",
                                    usuario.pk,
                                    anterior={
                                        "grupo": grupo_organizacional.codigo,
                                        "rol": rol_anterior,
                                    },
                                    nuevo={"grupo": "Desvinculado"},
                                )
                        usuario.groups.remove(
                            *usuario.groups.filter(
                                rol_sistema__isnull=False
                            )
                        )
                        usuario.groups.add(datos["rol"])

                    defaults = {
                        "correo": datos["correo"],
                        "activa": datos["activo"],
                    }
                    # Una administradora puede confirmar el correo ella misma (no hay envío de enlaces por correo).
                    confirmado_por_admin = request.POST.get("confirmar_correo") == "1"
                    verificado_anterior = bool(cuenta and cuenta.correo_verificado)
                    if confirmado_por_admin:
                        defaults["correo_verificado"] = True
                    elif correo_cambio:
                        defaults["correo_verificado"] = False
                    Cuenta.objects.update_or_create(
                        usuario=usuario,
                        defaults=defaults,
                    )

                if confirmado_por_admin and (correo_cambio or not verificado_anterior):
                    registrar_bitacora(
                        request,
                        "confirmar_correo",
                        "Usuario",
                        usuario.pk,
                        anterior={"correo_verificado": verificado_anterior},
                        nuevo={"correo_verificado": True, "correo": datos["correo"]},
                    )
                registrar_bitacora(
                    request,
                    "editar_usuario",
                    "Usuario",
                    usuario.pk,
                    anterior={
                        "correo": correo_anterior,
                        "rol": rol_anterior,
                        "activo": estado_anterior,
                    },
                    nuevo={
                        "nombre": datos["nombre"],
                        "apellidos": datos["apellidos"],
                        "correo": datos["correo"],
                        "rol": rol_nuevo,
                        "activo": datos["activo"],
                    },
                )

                messages.success(
                    request,
                    "Los datos y permisos del usuario se actualizaron correctamente.",
                )
                return redirect(
                    f"{reverse('gestion_roles')}?actualizado={usuario.pk}"
                )
        messages.error(
            request,
            "Revisa los datos del formulario antes de guardar.",
        )
    else:
        form = EditarUsuarioForm(
            initial=datos_iniciales,
            usuario=usuario,
        )

    contexto = _contexto_panel_gestion_usuarios(request)
    contexto.update(
        {
            "form": form,
            "usuario": usuario,
            "rol_actual": rol_actual,
            "cuenta": cuenta,
            "correo_original": datos_iniciales["correo"],
            "es_propio_administrador": (
                request.user.pk == usuario.pk
                and _usuario_admin_activo(usuario)
            ),
            "rol_protegido": es_administrador(usuario),
        }
    )
    return render(
        request,
        "cuentas/editar_usuario.html",
        contexto,
    )


@administrador_required
@require_POST
def cambiar_estado_usuario_view(request, pk):
    usuario = get_object_or_404(
        get_user_model().objects.select_related("cuenta").prefetch_related("groups"),
        pk=pk,
    )
    if es_administrador(usuario):
        raise PermissionDenied(
            "No se puede cambiar el estado de una cuenta de Administrador."
        )

    if request.POST.get("confirmacion") != "si":
        messages.error(
            request,
            "¿Está seguro de que desea cambiar el estado del usuario?",
        )
        return redirect("gestion_roles")

    if request.user.pk == usuario.pk:
        messages.error(
            request,
            "Operación no permitida: No puede desactivar ni modificar "
            "el rol de su propia cuenta de Administrador.",
        )
        return redirect("gestion_roles")

    estaba_administrador = _usuario_admin_activo(usuario)
    if estaba_administrador and usuario.is_active:
        administradores_activos = sum(
            1
            for candidato in (
                get_user_model().objects
                .filter(is_active=True)
                .select_related("cuenta")
                .prefetch_related("groups")
            )
            if _usuario_admin_activo(candidato)
        )
        if administradores_activos <= 1:
            messages.error(
                request,
                "Acción bloqueada: El sistema debe contar con al menos "
                "un Administrador activo.",
            )
            return redirect("gestion_roles")

    cuenta = getattr(usuario, "cuenta", None)
    nuevo_estado = not (
        usuario.is_active
        and (cuenta.activa if cuenta is not None else True)
    )

    with transaction.atomic():
        usuario.is_active = nuevo_estado
        usuario.save(update_fields=("is_active",))
        if cuenta is not None:
            cuenta.activa = nuevo_estado
            cuenta.save(update_fields=("activa",))
        else:
            Cuenta.objects.create(
                usuario=usuario,
                correo=usuario.email.strip().lower(),
                activa=nuevo_estado,
                correo_verificado=False,
            )

    nombre = usuario.get_full_name() or usuario.username
    if nuevo_estado:
        registrar_bitacora(
            request,
            "activar_usuario",
            "Usuario",
            usuario.pk,
            anterior={"activo": False},
            nuevo={"activo": True},
        )
        messages.success(
            request,
            f"El usuario {nombre} ha sido activado correctamente.",
        )
    else:
        for sesion in Session.objects.all():
            datos_sesion = sesion.get_decoded()
            if str(datos_sesion.get("_auth_user_id")) == str(usuario.pk):
                sesion.delete()
        registrar_bitacora(
            request,
            "desactivar_usuario",
            "Usuario",
            usuario.pk,
            anterior={"activo": True},
            nuevo={"activo": False},
        )
        messages.success(
            request,
            f"El usuario {nombre} ha sido desactivado correctamente.",
        )

    return redirect("gestion_roles")


@administrador_required
@require_http_methods(["GET", "POST"])
def restablecer_password_usuario_view(request, pk):
    usuario = get_object_or_404(get_user_model(), pk=pk)
    if es_administrador(usuario):
        raise PermissionDenied(
            "No se puede restablecer la contraseña de una cuenta de "
            "Administrador desde esta sección."
        )
    form = SetPasswordForm(usuario, request.POST or None)

    if request.method == "POST":
        clave_actual = request.POST.get("clave_actual", "")
        clave_valida = request.user.check_password(clave_actual)
        if not clave_valida:
            form.add_error(None, "Debe ingresar su clave actual correctamente.")

        if clave_valida and form.is_valid():
            form.save()
            for sesion in Session.objects.all():
                datos_sesion = sesion.get_decoded()
                if str(datos_sesion.get("_auth_user_id")) == str(usuario.pk):
                    sesion.delete()
            registrar_bitacora(
                request,
                "restablecer_contrasena",
                "Usuario",
                usuario.pk,
                anterior={"contrasena": "No expuesta"},
                nuevo={"contrasena": "Restablecida"},
            )
            messages.success(
                request,
                "La contraseña del usuario se restableció correctamente.",
            )
            return redirect("editar_usuario", pk=usuario.pk)
        messages.error(
            request,
            "Revisa los datos del formulario antes de guardar.",
        )

    return render(
        request,
        "cuentas/restablecer_password_usuario.html",
        {
            "form": form,
            "usuario": usuario,
        },
    )


PERMISOS_APLICABLES_APPS = ("auth", "cuentas", "inventario")
NOMBRES_APLICACIONES_PERMISOS = {
    "auth": "Autenticación y autorización",
    "cuentas": "Cuentas",
    "inventario": "Inventario",
}
NOMBRES_ACCIONES_PERMISOS = {
    "add": "Agregar",
    "change": "Modificar",
    "delete": "Eliminar",
    "view": "Ver",
}
NOMBRES_MODELOS_PERMISOS = {
    ("auth", "group"): "grupos",
    ("auth", "permission"): "permisos",
    ("auth", "user"): "usuarios",
}


def _nombre_permiso_es(permiso):
    accion, separador, _ = permiso.codename.partition("_")
    if not separador or accion not in NOMBRES_ACCIONES_PERMISOS:
        return permiso.name

    clave_modelo = (
        permiso.content_type.app_label,
        permiso.content_type.model,
    )
    nombre_modelo = NOMBRES_MODELOS_PERMISOS.get(clave_modelo)
    modelo = permiso.content_type.model_class()
    if nombre_modelo is None and modelo is None:
        return permiso.name

    if nombre_modelo is None:
        nombre_modelo = str(modelo._meta.verbose_name_plural).lower()
    return f"{NOMBRES_ACCIONES_PERMISOS[accion]} {nombre_modelo}"


def _nombre_modulo_permiso_es(permiso):
    clave_modelo = (
        permiso.content_type.app_label,
        permiso.content_type.model,
    )
    nombre_modelo = NOMBRES_MODELOS_PERMISOS.get(clave_modelo)
    if nombre_modelo is not None:
        return nombre_modelo.capitalize()

    modelo = permiso.content_type.model_class()
    if modelo is not None:
        return str(modelo._meta.verbose_name_plural).capitalize()
    return permiso.content_type.model.replace("_", " ").capitalize()


def _ids_permisos_admin():
    return set(permisos_admin_queryset().values_list("pk", flat=True))


def _agregar_dependencias_visualizacion(permisos):
    permisos = set(permisos)
    for permiso in list(permisos):
        if permiso.codename.startswith(("add_", "change_", "delete_")):
            codename_view = f"view_{permiso.codename.split('_', 1)[1]}"
            view_permiso = Permission.objects.filter(
                content_type=permiso.content_type,
                codename=codename_view,
            ).first()
            if view_permiso:
                permisos.add(view_permiso)
    return permisos


def _permisos_grupo_disponibles():
    return (
        Permission.objects
        .filter(content_type__app_label__in=PERMISOS_APLICABLES_APPS)
        .exclude(codename__startswith="delete_")
        .exclude(pk__in=_ids_permisos_admin())
        .select_related("content_type")
        .order_by(
            "content_type__app_label",
            "content_type__model",
            "codename",
        )
    )


# Tablas internas del sistema: las gestiona el propio programa, no se asignan a mano.
MODULOS_TECNICOS_OCULTOS = {
    ("inventario", "secuencia"),
    ("inventario", "saldolote"),
    ("inventario", "sede"),
    ("inventario", "ubicacion"),
    ("auth", "permission"),
}
NOMBRES_MODULOS_AMIGABLES = {
    ("inventario", "producto"): "Productos",
    ("inventario", "lote"): "Lotes de mercadería",
    ("inventario", "marca"): "Marcas",
    ("inventario", "categoria"): "Categorías",
    ("inventario", "unidadmedida"): "Unidades de medida",
    ("inventario", "movimiento"): "Movimientos de inventario",
    ("auth", "user"): "Usuarios",
    ("auth", "group"): "Grupos",
}
ORDEN_APLICACIONES = {"inventario": 0, "auth": 1, "cuentas": 2}


def _contexto_matriz_permisos_grupo(form):
    campo = form["permisos"]
    seleccionados = {str(valor) for valor in (campo.value() or [])}
    modulos = {}
    permisos_visibles = [
        permiso
        for permiso in campo.field.queryset
        if (permiso.content_type.app_label, permiso.content_type.model)
        not in MODULOS_TECNICOS_OCULTOS
    ]
    permisos_visibles.sort(
        key=lambda p: (
            ORDEN_APLICACIONES.get(p.content_type.app_label, 9),
            p.content_type.model,
            p.codename,
        )
    )
    for permiso in permisos_visibles:
        aplicacion = NOMBRES_APLICACIONES_PERMISOS.get(
            permiso.content_type.app_label,
            permiso.content_type.app_label.replace("_", " "),
        ).capitalize()
        modulo = NOMBRES_MODULOS_AMIGABLES.get(
            (permiso.content_type.app_label, permiso.content_type.model)
        ) or _nombre_modulo_permiso_es(permiso)
        modulos.setdefault((aplicacion, modulo), []).append(
            {
                "objeto": permiso,
                "nombre": _nombre_permiso_es(permiso),
                "seleccionado": str(permiso.pk) in seleccionados,
            }
        )

    return [
        {
            "indice": indice,
            "aplicacion": clave[0],
            "nombre": clave[1],
            "permisos": permisos,
            "seleccionados": sum(
                permiso["seleccionado"] for permiso in permisos
            ),
            "descripcion": (
                "Permisos técnicos de autenticación y seguridad; "
                "revise su necesidad antes de asignarlos."
                if clave == ("Cuentas", "Intentos de inicio de sesión")
                else ""
            ),
        }
        for indice, (clave, permisos) in enumerate(modulos.items())
    ]


def _codigo_rol_unico(nombre):
    base = slugify(nombre).replace("-", "_").upper()[:19].strip("_") or "ROL"
    return f"ROL_{base}_{uuid4().hex[:6].upper()}"


@administrador_required
@require_http_methods(["GET", "POST"])
def crear_rol_sistema_view(request):
    if request.method == "POST":
        form = CrearRolSistemaForm(request.POST)
    else:
        form = CrearRolSistemaForm(initial={"permisos": []})
    form.fields["permisos"].queryset = _permisos_grupo_disponibles()

    if request.method == "POST":
        if form.is_valid():
            datos = form.cleaned_data
            permisos = _agregar_dependencias_visualizacion(
                datos["permisos"]
            )
            try:
                with transaction.atomic():
                    codigo = _codigo_rol_unico(datos["nombre"])
                    grupo = Group.objects.create(name=codigo)
                    rol = RolSistema.objects.create(
                        grupo=grupo,
                        codigo=codigo,
                        nombre=datos["nombre"],
                        descripcion=datos["descripcion"],
                        protegido=False,
                        personalizable=True,
                        activo=True,
                    )
                    grupo.permissions.set(permisos)
                    registrar_bitacora(
                        request,
                        "crear_rol",
                        "Rol",
                        rol.pk,
                        nuevo={
                            "codigo": rol.codigo,
                            "nombre": rol.nombre,
                            "descripcion": rol.descripcion,
                            "permisos": sorted(
                                f"{permiso.content_type.app_label}.{permiso.codename}"
                                for permiso in permisos
                            ),
                        },
                    )
            except IntegrityError:
                form.add_error(
                    "nombre",
                    "No se pudo registrar el rol por un conflicto de datos. "
                    "Verifica el nombre y vuelve a intentarlo.",
                )
            else:
                messages.success(
                    request,
                    f"El rol {rol.nombre_formateado} se creó correctamente.",
                )
                return redirect("gestion_roles")
        messages.error(
            request,
            "Revisa el nombre y los permisos seleccionados para el rol.",
        )

    return render(
        request,
        "cuentas/crear_rol.html",
        {
            "form": form,
            "modulos_permisos": _contexto_matriz_permisos_grupo(form),
            "es_matriz_rol": True,
        },
    )


@administrador_required
@require_http_methods(["GET", "POST"])
def matriz_permisos_view(request, pk):
    rol = get_object_or_404(RolSistema.objects.select_related("grupo"), pk=pk)
    todos_los_permisos = (
        Permission.objects
        .filter(content_type__app_label__in=PERMISOS_APLICABLES_APPS)
        .select_related("content_type")
        .order_by(
            "content_type__app_label",
            "content_type__model",
            "codename",
        )
    )
    permisos_admin_ids = _ids_permisos_admin()
    es_rol_administrador = rol.codigo == "ADMIN_SYS"
    permisos = (
        todos_los_permisos
        if es_rol_administrador
        else todos_los_permisos.exclude(pk__in=permisos_admin_ids)
    )

    modulos = {}
    for permiso in permisos:
        aplicacion = NOMBRES_APLICACIONES_PERMISOS.get(
            permiso.content_type.app_label,
            permiso.content_type.app_label,
        )
        modulo = _nombre_modulo_permiso_es(permiso)
        clave = (
            aplicacion,
            modulo,
        )
        modulos.setdefault(clave, []).append(
            {
                "objeto": permiso,
                "nombre": _nombre_permiso_es(permiso),
            }
        )

    permisos_asignados = set(
        rol.grupo.permissions.filter(
            pk__in=[permiso.pk for permiso in todos_los_permisos]
        )
    )

    if request.method == "POST":
        if es_rol_administrador:
            messages.error(
                request,
                "El rol Administrador y sus permisos son fijos y no se pueden editar.",
            )
            return redirect("gestion_roles")

        seleccionados_ids = request.POST.getlist("permisos")
        seleccionados = set(permisos.filter(pk__in=seleccionados_ids))

        if not seleccionados:
            messages.error(
                request,
                "Debe seleccionar al menos un permiso en un módulo para guardar el rol.",
            )
        else:
            seleccionados = _agregar_dependencias_visualizacion(seleccionados)

            permisos_anterior = sorted(
                permiso.codename
                for permiso in rol.grupo.permissions.all()
            )
            rol.grupo.permissions.set(seleccionados)
            registrar_bitacora(
                request,
                "actualizar_permisos_rol",
                "Rol",
                rol.pk,
                anterior={
                    "codigo": rol.codigo,
                    "permisos": permisos_anterior,
                },
                nuevo={
                    "codigo": rol.codigo,
                    "permisos": sorted(p.codename for p in seleccionados),
                },
            )
            messages.success(
                request,
                f"Los permisos del rol {rol.nombre_formateado} "
                "se actualizaron y aplicaron "
                "a sus usuarios asignados.",
            )
            return redirect("matriz_permisos", pk=rol.pk)

    return render(
        request,
        "cuentas/matriz_permisos.html",
        {
            "rol": rol,
            "modulos": modulos.items(),
            "permisos_asignados": permisos_asignados,
            "es_rol_administrador": es_rol_administrador,
        },
    )


ACCIONES_BITACORA = (
    ("crear_usuario", "Crear usuario"),
    ("actualizar_parametros", "Actualizar parámetros"),
    ("eliminar_producto", "Eliminar producto"),
    ("editar_usuario", "Editar usuario"),
    ("confirmar_correo", "Confirmar correo"),
    ("crear_rol", "Crear rol"),
    ("crear_grupo", "Crear grupo"),
    ("activar_usuario", "Activar usuario"),
    ("desactivar_usuario", "Desactivar usuario"),
    ("restablecer_contrasena", "Restablecer contraseña"),
    ("actualizar_permisos_rol", "Actualizar permisos de rol"),
    ("editar_grupo", "Editar grupo"),
    ("asignar_grupo", "Asignar usuario a grupo"),
    ("desvincular_grupo", "Quitar usuario de grupo"),
)


ETIQUETAS_CAMPOS_BITACORA = {
    "username": "Usuario",
    "correo": "Correo",
    "rol": "Rol",
    "activo": "Estado",
    "nombre": "Nombre",
    "descripcion": "Descripción",
    "apellidos": "Apellidos",
    "grupo": "Grupo",
    "permisos": "Permisos",
    "contrasena": "Contraseña",
    "codigo": "Código",
    "cupo_maximo": "Cupo máximo",
    "minimo_administradores": "Mínimo de administradores",
}


def _valor_legible_bitacora(campo, valor, nombres_roles):
    if campo == "activo" and isinstance(valor, bool):
        return "Activo" if valor else "Inactivo"
    if campo == "rol":
        return nombres_roles.get(str(valor), str(valor))
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, (list, tuple, set)):
        return ", ".join(str(item) for item in valor) or "Ninguno"
    if valor in (None, ""):
        return "—"
    return str(valor)


def _resumir_cambios_bitacora(registro, nombres_roles):
    anterior = registro.valor_anterior or {}
    nuevo = registro.valor_nuevo or {}
    resumen = []

    if "permisos" in anterior or "permisos" in nuevo:
        permisos_anteriores = set(anterior.get("permisos", []))
        permisos_nuevos = set(nuevo.get("permisos", []))
        agregados = sorted(permisos_nuevos - permisos_anteriores)
        retirados = sorted(permisos_anteriores - permisos_nuevos)
        if agregados:
            resumen.append("Permisos agregados: " + ", ".join(agregados))
        if retirados:
            resumen.append("Permisos retirados: " + ", ".join(retirados))

    for campo in dict.fromkeys((*anterior.keys(), *nuevo.keys())):
        if campo == "permisos" or anterior.get(campo) == nuevo.get(campo):
            continue
        etiqueta = ETIQUETAS_CAMPOS_BITACORA.get(
            campo,
            campo.replace("_", " ").capitalize(),
        )
        valor_nuevo = _valor_legible_bitacora(
            campo,
            nuevo.get(campo),
            nombres_roles,
        )
        if campo not in anterior:
            resumen.append(f"{etiqueta}: {valor_nuevo}")
            continue
        valor_anterior = _valor_legible_bitacora(
            campo,
            anterior.get(campo),
            nombres_roles,
        )
        if campo not in nuevo:
            resumen.append(f"{etiqueta}: {valor_anterior} → eliminado")
        else:
            resumen.append(f"{etiqueta}: {valor_anterior} → {valor_nuevo}")

    return resumen or ["Sin diferencias detalladas."]


def _registros_bitacora_filtrados(request):
    registros = (
        Bitacora.objects
        .select_related("ejecutor")
        .order_by("-fecha")
    )
    accion = request.GET.get("accion", "").strip()
    usuario_id = request.GET.get("usuario", "").strip()
    rol_id = request.GET.get("rol", "").strip()
    if accion:
        registros = registros.filter(accion=accion)

    Usuario = get_user_model()
    if usuario_id:
        registros = registros.filter(
            entidad="Usuario",
            entidad_id=usuario_id,
        )

    roles = list(
        RolSistema.objects.select_related("grupo").order_by("nombre")
    )
    rol_seleccionado = next(
        (rol for rol in roles if str(rol.pk) == rol_id),
        None,
    )
    if rol_id:
        if rol_seleccionado is None:
            registros = registros.none()
        else:
            # entidad_id es texto; se convierte el id numérico para comparar en PostgreSQL.
            usuarios_con_rol = Usuario.objects.filter(
                groups=rol_seleccionado.grupo
            ).annotate(pk_texto=Cast("pk", CharField())).values_list(
                "pk_texto", flat=True
            )
            valores_rol = (
                rol_seleccionado.grupo.name,
                rol_seleccionado.codigo,
                rol_seleccionado.nombre,
                rol_seleccionado.nombre_formateado,
            )
            registros = registros.filter(
                Q(entidad="Rol", entidad_id=str(rol_seleccionado.pk))
                | Q(entidad="Usuario", entidad_id__in=usuarios_con_rol)
                | Q(
                    entidad="Usuario",
                    valor_anterior__rol__in=valores_rol,
                )
                | Q(
                    entidad="Usuario",
                    valor_nuevo__rol__in=valores_rol,
                )
            )

    return registros, roles, accion, usuario_id, rol_id, rol_seleccionado, Usuario


@permission_required("cuentas.view_bitacora", raise_exception=True)
@require_http_methods(["GET"])
def exportar_bitacora_view(request):
    """Descarga la bitácora (con los mismos filtros de pantalla) como CSV para Excel."""
    import csv

    from django.http import HttpResponse

    registros = _registros_bitacora_filtrados(request)[0]
    nombres_acciones = dict(ACCIONES_BITACORA)
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = 'attachment; filename="bitacora_auditoria.csv"'
    respuesta.write("\ufeff")
    escritor = csv.writer(respuesta, delimiter=";")
    escritor.writerow(["Fecha", "Acción", "Ejecutó", "Entidad", "ID", "Valor anterior", "Valor nuevo", "IP"])

    def seguro(valor):
        texto = str(valor if valor is not None else "")
        return "'" + texto if texto[:1] in ("=", "+", "-", "@", "\t", "\r") else texto

    for r in registros[:50000]:
        escritor.writerow([
            timezone.localtime(r.fecha).strftime("%d/%m/%Y %H:%M:%S"),
            seguro(nombres_acciones.get(r.accion, r.accion)),
            seguro(r.ejecutor.get_username() if r.ejecutor else "—"),
            seguro(r.entidad), seguro(r.entidad_id),
            seguro(r.valor_anterior), seguro(r.valor_nuevo), r.direccion_ip or "",
        ])
    return respuesta


@permission_required("cuentas.view_bitacora", raise_exception=True)
@require_http_methods(["GET"])
def bitacora_view(request):
    registros, roles, accion, usuario_id, rol_id, rol_seleccionado, Usuario = (
        _registros_bitacora_filtrados(request)
    )

    page_obj = Paginator(registros, 25).get_page(request.GET.get("page"))
    nombres_acciones = dict(ACCIONES_BITACORA)
    registros_pagina = list(page_obj.object_list)
    identificadores_usuarios = {
        registro.entidad_id
        for registro in registros_pagina
        if registro.entidad == "Usuario" and registro.entidad_id
    }
    usuarios_afectados = {
        str(usuario.pk): usuario
        for usuario in Usuario.objects.filter(pk__in=identificadores_usuarios)
    }
    identificadores_grupos = {
        int(registro.entidad_id)
        for registro in registros_pagina
        if registro.entidad == "Grupo organizacional"
        and registro.entidad_id.isdigit()
    }
    grupos_afectados = dict(
        GrupoOrganizacional.objects.filter(
            pk__in=identificadores_grupos
        ).values_list("pk", "nombre")
    )
    identificadores_roles = {
        int(registro.entidad_id)
        for registro in registros_pagina
        if registro.entidad == "Rol" and registro.entidad_id.isdigit()
    }
    roles_afectados = {
        str(rol.pk): rol.nombre_formateado
        for rol in RolSistema.objects.filter(pk__in=identificadores_roles)
    }
    nombres_roles = {}
    for rol in roles:
        nombres_roles[rol.grupo.name] = rol.nombre_formateado
        nombres_roles[rol.codigo] = rol.nombre_formateado
        nombres_roles[rol.nombre] = rol.nombre_formateado
        nombres_roles[rol.nombre_formateado] = rol.nombre_formateado

    for registro in registros_pagina:
        registro.accion_legible = nombres_acciones.get(
            registro.accion,
            registro.accion.replace("_", " ").capitalize(),
        )
        usuario_afectado = usuarios_afectados.get(registro.entidad_id)
        registro.usuario_afectado_nombre = (
            usuario_afectado.get_full_name() or usuario_afectado.username
            if usuario_afectado
            else "—"
        )
        responsable = registro.ejecutor
        registro.responsable_nombre = (
            responsable.get_full_name() or responsable.username
            if responsable
            else "—"
        )
        if registro.entidad == "Usuario":
            registro.elemento_afectado = "Cuenta de usuario"
        elif registro.entidad == "Grupo organizacional":
            nombre = grupos_afectados.get(
                int(registro.entidad_id)
                if registro.entidad_id.isdigit()
                else None
            )
            registro.elemento_afectado = (
                f"Grupo: {nombre}"
                if nombre
                else f"Grupo organizacional #{registro.entidad_id}"
            )
        elif registro.entidad == "Rol":
            nombre = roles_afectados.get(registro.entidad_id)
            registro.elemento_afectado = (
                f"Rol: {nombre}" if nombre else f"Rol #{registro.entidad_id}"
            )
        else:
            registro.elemento_afectado = (
                f"{registro.entidad} #{registro.entidad_id}"
                if registro.entidad_id
                else registro.entidad
            )
        registro.cambios_resumen = _resumir_cambios_bitacora(
            registro,
            nombres_roles,
        )

    return render(
        request,
        "cuentas/bitacora.html",
        {
            "page_obj": page_obj,
            "registros": registros_pagina,
            "accion": accion,
            "usuario_id": usuario_id,
            "rol_id": rol_id,
            "usuarios_filtro": Usuario.objects.order_by(
                "username"
            ).only("pk", "username", "first_name", "last_name"),
            "roles_filtro": roles,
            "acciones": ACCIONES_BITACORA,
        },
    )


@administrador_required
@require_http_methods(["GET", "POST"])
def crear_grupo_view(request):
    if request.method == "POST":
        form = CrearGrupoOrganizacionalForm(request.POST)
        form.fields["permisos"].queryset = _permisos_grupo_disponibles()
        if form.is_valid():
            with transaction.atomic():
                RolSistema.objects.select_for_update().first()
                codigos = list(
                    GrupoOrganizacional.objects.select_for_update()
                    .values_list("codigo", flat=True)
                )
                numeros = [
                    int(codigo[4:])
                    for codigo in codigos
                    if codigo.startswith("GRP-") and codigo[4:].isdigit()
                ]
                codigo = f"GRP-{max(numeros, default=0) + 1:02d}"
                grupo = form.save(commit=False)
                grupo.codigo = codigo
                grupo.save()
                form.save_m2m()
                grupo.usuarios.set(form.cleaned_data["usuarios"])
                grupo.permisos.set(
                    _agregar_dependencias_visualizacion(
                        form.cleaned_data["permisos"]
                    )
                )

            registrar_bitacora(
                request,
                "crear_grupo",
                "Grupo organizacional",
                grupo.pk,
                nuevo={
                    "codigo": grupo.codigo,
                    "nombre": grupo.nombre,
                    "rol": grupo.rol.codigo if grupo.rol else None,
                    "usuarios": sorted(
                        usuario.username
                        for usuario in form.cleaned_data["usuarios"]
                    ),
                    "permisos": sorted(
                        f"{permiso.content_type.app_label}.{permiso.codename}"
                        for permiso in form.cleaned_data["permisos"]
                    ),
                    "cupo_maximo": grupo.cupo_maximo,
                    "minimo_administradores": grupo.minimo_administradores,
                    "activo": grupo.activo,
                },
            )
            messages.success(
                request,
                f"El grupo {grupo.nombre} se creó correctamente.",
            )
            return redirect("grupos")
        messages.error(request, "Revisa los datos del formulario.")
    else:
        form = CrearGrupoOrganizacionalForm()
        form.fields["permisos"].queryset = _permisos_grupo_disponibles()

    return render(
        request,
        "cuentas/crear_grupo.html",
        {
            "form": form,
            "modulos_permisos": _contexto_matriz_permisos_grupo(form),
        },
    )


@administrador_required
@require_http_methods(["GET"])
def usuarios_por_rol_grupo_view(request, pk):
    rol = get_object_or_404(RolSistema, pk=pk, activo=True)
    usuarios = usuarios_del_rol(rol)
    permisos = (
        rol.grupo.permissions
        .filter(content_type__app_label__in=PERMISOS_APLICABLES_APPS)
        .select_related("content_type")
        .order_by(
            "content_type__app_label",
            "content_type__model",
            "codename",
        )
    )
    return JsonResponse(
        {
            "usuarios": [
                {
                    "id": usuario.pk,
                    "nombre": (
                        usuario.get_full_name() or usuario.username
                    ),
                    "username": usuario.username,
                }
                for usuario in usuarios
            ],
            "permisos": [
                {
                    "modulo": _nombre_modulo_permiso_es(permiso),
                    "nombre": _nombre_permiso_es(permiso),
                }
                for permiso in permisos
            ],
        }
    )


@administrador_required
def grupos_view(request):
    grupos = (
        GrupoOrganizacional.objects
        .select_related("rol")
        .prefetch_related("usuarios")
        .order_by("nombre")
    )
    return render(
        request,
        "cuentas/grupos.html",
        {"grupos": grupos},
    )


@administrador_required
@require_http_methods(["GET", "POST"])
def editar_grupo_view(request, pk):
    grupo = get_object_or_404(
        GrupoOrganizacional.objects.select_related("rol"),
        pk=pk,
    )
    if grupo.es_grupo_administracion:
        if request.method == "POST":
            raise PermissionDenied(
                "El grupo de administración está protegido y es de solo lectura."
            )
        messages.info(
            request,
            "El grupo de administración está protegido y solo se puede consultar.",
        )
        return redirect("miembros_grupo", pk=grupo.pk)

    if request.method == "POST":
        form = EditarGrupoOrganizacionalForm(request.POST, instance=grupo)
        form.fields["permisos"].queryset = _permisos_grupo_disponibles()
        if form.is_valid():
            anterior = {
                "nombre": grupo.nombre,
                "usuarios": sorted(
                    grupo.usuarios.values_list("username", flat=True)
                ),
                "permisos": sorted(
                    f"{app_label}.{codename}"
                    for app_label, codename in grupo.permisos.values_list(
                        "content_type__app_label",
                        "codename",
                    )
                ),
                "activo": grupo.activo,
                "cupo_maximo": grupo.cupo_maximo,
                "minimo_administradores": grupo.minimo_administradores,
            }
            form.save()
            grupo.permisos.set(
                _agregar_dependencias_visualizacion(
                    form.cleaned_data["permisos"]
                )
            )
            registrar_bitacora(
                request,
                "editar_grupo",
                "Grupo organizacional",
                grupo.pk,
                anterior=anterior,
                nuevo={
                    "nombre": grupo.nombre,
                    "usuarios": sorted(
                        grupo.usuarios.values_list("username", flat=True)
                    ),
                    "permisos": sorted(
                        f"{app_label}.{codename}"
                        for app_label, codename in grupo.permisos.values_list(
                            "content_type__app_label",
                            "codename",
                        )
                    ),
                    "activo": grupo.activo,
                    "cupo_maximo": grupo.cupo_maximo,
                    "minimo_administradores": grupo.minimo_administradores,
                },
            )
            messages.success(
                request,
                "El grupo organizacional se actualizó correctamente.",
            )
            return redirect("grupos")
        messages.error(
            request,
            "Revisa los datos del formulario antes de guardar.",
        )
    else:
        form = EditarGrupoOrganizacionalForm(instance=grupo)
        form.fields["permisos"].queryset = _permisos_grupo_disponibles()

    return render(
        request,
        "cuentas/editar_grupo.html",
        {
            "form": form,
            "grupo": grupo,
            "usuarios_activos": grupo.cantidad_usuarios_activos(),
            "modulos_permisos": _contexto_matriz_permisos_grupo(form),
        },
    )


@administrador_required
@require_http_methods(["GET", "POST"])
def miembros_grupo_view(request, pk):
    grupo = get_object_or_404(
        GrupoOrganizacional.objects.select_related("rol__grupo"),
        pk=pk,
    )
    if grupo.es_grupo_administracion and request.method == "POST":
        raise PermissionDenied(
            "La membresía del grupo de administración está protegida."
        )
    Usuario = get_user_model()
    usuarios_elegibles = usuarios_elegibles_grupo(grupo.rol)
    usuarios = (
        Usuario.objects.filter(
            Q(pk__in=usuarios_elegibles.values("pk"))
            | Q(grupos_organizacionales=grupo)
        )
        .select_related("cuenta")
        .prefetch_related("groups")
        .distinct()
        .order_by("-date_joined")
    )

    if request.method == "POST":
        seleccionados_ids = set(request.POST.getlist("usuarios"))
        actuales = set(grupo.usuarios.all())
        elegibles = usuarios_elegibles_grupo(grupo.rol)
        candidatos = Usuario.objects.filter(
            Q(pk__in=elegibles.values("pk"))
            | Q(pk__in=grupo.usuarios.values("pk")),
            pk__in=seleccionados_ids,
        )
        if {str(usuario.pk) for usuario in candidatos} != seleccionados_ids:
            messages.error(
                request,
                "Seleccione usuarios activos existentes. El grupo Administrador "
                "solo admite usuarios con ese rol.",
            )
            return redirect("miembros_grupo", pk=grupo.pk)
        seleccionados = set()
        for usuario in candidatos:
            try:
                cuenta_activa = usuario.cuenta.activa
            except Cuenta.DoesNotExist:
                cuenta_activa = usuario.is_active
            if usuario.is_active and cuenta_activa:
                seleccionados.add(usuario)
            elif usuario in actuales:
                seleccionados.add(usuario)
            else:
                messages.error(
                    request,
                    "No puede asignar una cuenta inactiva a un grupo.",
                )
                return redirect("miembros_grupo", pk=grupo.pk)

        agregar = seleccionados - actuales
        quitar = actuales - seleccionados

        cantidad_resultante = len(seleccionados)
        if (
            grupo.cupo_maximo is not None
            and cantidad_resultante > grupo.cupo_maximo
        ):
            messages.error(
                request,
                f"El grupo excede su cupo máximo de {grupo.cupo_maximo} usuarios.",
            )
            return redirect("miembros_grupo", pk=grupo.pk)

        administradores_seleccionados = sum(
            1
            for usuario in seleccionados
            if usuario.is_superuser
            or usuario.groups.filter(name="ADMIN_SYS").exists()
        )
        if administradores_seleccionados < grupo.minimo_administradores:
            messages.error(
                request,
                "La cantidad mínima de usuarios administrativos del grupo "
                "no se puede reducir.",
            )
            return redirect("miembros_grupo", pk=grupo.pk)

        if not grupo.activo and agregar:
            messages.error(
                request,
                "No puede asignar usuarios a un grupo inactivo.",
            )
            return redirect("miembros_grupo", pk=grupo.pk)

        for usuario in agregar:
            if not usuario.is_active:
                try:
                    usuario_activo = usuario.cuenta.activa
                except Cuenta.DoesNotExist:
                    usuario_activo = False
                if not usuario_activo:
                    messages.error(
                        request,
                        "No puede asignar una cuenta inactiva a un grupo.",
                    )
                    return redirect("miembros_grupo", pk=grupo.pk)

        with transaction.atomic():
            for usuario in agregar:
                grupo.usuarios.add(usuario)
                registrar_bitacora(
                    request,
                    "asignar_grupo",
                    "Usuario",
                    usuario.pk,
                    anterior={"grupo": "Sin asignar o grupo previo"},
                    nuevo={
                        "grupo": grupo.codigo,
                        "rol": grupo.rol.codigo if grupo.rol else None,
                    },
                )

            for usuario in quitar:
                grupo.usuarios.remove(usuario)
                registrar_bitacora(
                    request,
                    "desvincular_grupo",
                    "Usuario",
                    usuario.pk,
                    anterior={
                        "grupo": grupo.codigo,
                        "rol": grupo.rol.codigo if grupo.rol else None,
                    },
                    nuevo={"grupo": "Desvinculado"},
                )

        messages.success(
            request,
            "La asignación de miembros del grupo se actualizó correctamente.",
        )
        return redirect("miembros_grupo", pk=grupo.pk)

    miembros = set(grupo.usuarios.all())
    return render(
        request,
        "cuentas/miembros_grupo.html",
        {
            "grupo": grupo,
            "usuarios": usuarios,
            "miembros": miembros,
            "usuarios_activos": grupo.cantidad_usuarios_activos(),
            "rol_administrador_protegido": grupo.es_grupo_administracion,
        },
    )

