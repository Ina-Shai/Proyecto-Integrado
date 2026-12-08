from django.conf import settings


def sesion(request):
    """Expone a las plantillas los minutos de inactividad permitidos antes de cerrar la sesión."""
    return {"session_idle_minutes": settings.SESSION_IDLE_MINUTES}


PANTALLAS_CON_AVISO_STOCK = {"inicio", "home", "inventario", "producto_list"}


def alerta_stock(request):
    """Aviso general de stock bajo/agotado; solo se calcula en las pantallas donde se muestra."""
    usuario = getattr(request, "user", None)
    match = getattr(request, "resolver_match", None)
    if not (usuario and usuario.is_authenticated and match and match.url_name in PANTALLAS_CON_AVISO_STOCK):
        return {}
    if not usuario.has_perm("inventario.view_producto"):
        return {}
    from .models import resumen_alertas_stock

    resumen = resumen_alertas_stock()
    return {"alerta_stock": resumen} if resumen["total"] else {}
