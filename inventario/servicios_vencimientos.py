from django.utils import timezone

from .models import Lote, Parametro


# Avisos de vencimiento (RF13). Los días son parámetros que se ajustan en Gestión → Parámetros.
CLAVES_UMBRALES = ("dias_alerta_1", "dias_alerta_2", "dias_alerta_3")
UMBRALES_POR_DEFECTO = (30, 90, 150)


def obtener_umbrales():
    """Devuelve (primer aviso, segundo aviso, tercer aviso) en días. Usa los valores por defecto si faltan."""
    valores = dict(Parametro.objects.filter(clave__in=CLAVES_UMBRALES).values_list("clave", "valor"))
    return tuple(valores.get(c, d) for c, d in zip(CLAVES_UMBRALES, UMBRALES_POR_DEFECTO))


def _fmt_dias(dias):
    return f"{dias // 30} meses" if dias % 30 == 0 and dias >= 60 else f"{dias} días"


def etiquetas_vencimiento(umbrales=None):
    """Texto de cada tipo de estado, según los días configurados."""
    a, b, c = umbrales or UMBRALES_POR_DEFECTO
    entre = f"entre {b // 30} y {_fmt_dias(c)}" if b % 30 == 0 and c % 30 == 0 and b >= 60 else f"entre {b} y {c} días"
    return {
        "vencido": "Vencido",
        "hoy": "Vence hoy",
        "un_mes": f"Por vencer · dentro de {a} días",
        "tres_meses": f"Por vencer · dentro de {_fmt_dias(b)}",
        "cinco_meses": f"Por vencer · {entre}",
        "vigente": f"Vigente · después de {_fmt_dias(c)}",
        "sin_fecha": "Sin fecha de vencimiento",
    }


def clasificar_vencimiento(fecha_vencimiento, fecha_actual=None, umbrales=None):
    """Clasifica un lote según su fecha de vencimiento. Devuelve estado (texto), tipo y días restantes."""

    if fecha_actual is None:
        fecha_actual = timezone.localdate()
    a, b, c = umbrales or UMBRALES_POR_DEFECTO
    etiquetas = etiquetas_vencimiento((a, b, c))

    if fecha_vencimiento is None:
        return {"estado": etiquetas["sin_fecha"], "tipo": "sin_fecha", "dias_restantes": None}

    dias = (fecha_vencimiento - fecha_actual).days

    if dias < 0:
        tipo = "vencido"
    elif dias == 0:
        tipo = "hoy"
    elif dias <= a:
        tipo = "un_mes"
    elif dias <= b:
        tipo = "tres_meses"
    elif dias <= c:
        tipo = "cinco_meses"
    else:
        tipo = "vigente"

    return {"estado": etiquetas[tipo], "tipo": tipo, "dias_restantes": dias}


def consultar_alertas_vencimiento(fecha_actual=None):
    """
    Consulta lotes reales mediante Django ORM.

    Solo considera lotes con existencias físicas.
    Calcula el estado en cada consulta, sin modificar
    los datos almacenados.
    """

    lotes = (
        Lote.objects
        .con_existencias()
        .select_related("producto")
        .filter(existencias_total__gt=0)
    )

    alertas = []
    umbrales = obtener_umbrales()

    for lote in lotes:
        resultado = clasificar_vencimiento(
            lote.fecha_vencimiento,
            fecha_actual,
            umbrales,
        )

        alertas.append({
            "producto": lote.producto.nombre,
            "codigo_producto": lote.producto.codigo,
            "codigo_lote": lote.identificador,
            "fecha_vencimiento": lote.fecha_vencimiento,
            "existencias": lote.existencias,
            "estado": resultado["estado"],
            "tipo": resultado["tipo"],
            "dias_restantes": resultado["dias_restantes"],
        })

    prioridad = {
        "vencido": 0, "hoy": 1, "un_mes": 2, "tres_meses": 3, "cinco_meses": 4, "sin_fecha": 5, "vigente": 6,
    }

    alertas.sort(
        key=lambda alerta: (
            prioridad[alerta["tipo"]],
            alerta["fecha_vencimiento"] or timezone.localdate(),
        )
    )

    return alertas