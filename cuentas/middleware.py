import time

from django.contrib.auth import logout
from django.conf import settings
from django.contrib import messages
from django.utils import timezone

from .roles import es_administrador


# Cada cuántos segundos se guarda la marca de actividad de la sesión (y con ella se renueva su vencimiento).
INTERVALO_ACTIVIDAD_SEGUNDOS = 60


class ActividadSesionMiddleware:
    """Renueva la sesión por inactividad guardándola como máximo una vez por minuto.

    Con SESSION_SAVE_EVERY_REQUEST la sesión se escribía en la base en cada pantalla (3 viajes de red),
    lo que se nota mucho cuando la base está lejos del servidor.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            ahora = time.time()
            ultima = request.session.get("actividad_ts")
            if not isinstance(ultima, (int, float)) or ahora - ultima >= INTERVALO_ACTIVIDAD_SEGUNDOS:
                request.session["actividad_ts"] = ahora
        return self.get_response(request)


class InactividadAdministrativaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and es_administrador(request.user):
            ahora = timezone.now()
            ultima_actividad = request.session.get("administrador_ultima_actividad")

            if ultima_actividad:
                try:
                    ultima_actividad = timezone.datetime.fromisoformat(
                        ultima_actividad
                    )
                    if timezone.is_naive(ultima_actividad):
                        ultima_actividad = timezone.make_aware(
                            ultima_actividad,
                            timezone.get_current_timezone(),
                        )
                except (TypeError, ValueError):
                    ultima_actividad = None

            if (
                ultima_actividad is not None
                and (ahora - ultima_actividad).total_seconds() >= settings.ADMIN_IDLE_MINUTES * 60
            ):
                logout(request)
                messages.warning(
                    request,
                    "Su sesión administrativa expiró por inactividad.",
                )

            if request.user.is_authenticated and (
                ultima_actividad is None
                or (ahora - ultima_actividad).total_seconds() >= INTERVALO_ACTIVIDAD_SEGUNDOS
            ):
                request.session["administrador_ultima_actividad"] = (
                    ahora.isoformat()
                )

        response = self.get_response(request)
        return response
