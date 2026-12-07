from django.conf import settings


def sesion(request):
    """Expone a las plantillas los minutos de inactividad permitidos antes de cerrar la sesión."""
    return {"session_idle_minutes": settings.SESSION_IDLE_MINUTES}
