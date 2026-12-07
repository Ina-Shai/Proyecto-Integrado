from django.utils import timezone

from .models import Lote


# Avisos de vencimiento (RF13). Más adelante pasan a ser parámetros configurables.
DIAS_UN_MES = 30
DIAS_TRES_MESES = 90
DIAS_CINCO_MESES = 150


def clasificar_vencimiento(fecha_vencimiento, fecha_actual=None):
    """Clasifica un lote según su fecha de vencimiento."""

    if fecha_actual is None:
        fecha_actual = timezone.localdate()

    if fecha_vencimiento is None:
        return {
            "estado": "Sin fecha de vencimiento",
            "dias_restantes": None,
        }

    dias = (fecha_vencimiento - fecha_actual).days

    if dias < 0:
        estado = "Vencido"
    elif dias == 0:
        estado = "Vence hoy"
    elif dias <= DIAS_UN_MES:
        estado = "Por vencer · dentro de 30 días"
    elif dias <= DIAS_TRES_MESES:
        estado = "Por vencer · dentro de 3 meses"
    elif dias <= DIAS_CINCO_MESES:
        estado = "Por vencer · entre 3 y 5 meses"
    else:
        estado = "Vigente · después de 5 meses"

    return {
        "estado": estado,
        "dias_restantes": dias,
    }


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

    for lote in lotes:
        resultado = clasificar_vencimiento(
            lote.fecha_vencimiento,
            fecha_actual,
        )

        alertas.append({
            "producto": lote.producto.nombre,
            "codigo_producto": lote.producto.codigo,
            "codigo_lote": lote.identificador,
            "fecha_vencimiento": lote.fecha_vencimiento,
            "existencias": lote.existencias,
            "estado": resultado["estado"],
            "dias_restantes": resultado["dias_restantes"],
        })

    prioridad = {
        "Vencido": 0,
        "Vence hoy": 1,
        "Por vencer · dentro de 30 días": 2,
        "Por vencer · dentro de 3 meses": 3,
        "Por vencer · entre 3 y 5 meses": 4,
        "Sin fecha de vencimiento": 5,
        "Vigente · después de 5 meses": 6,
    }

    alertas.sort(
        key=lambda alerta: (
            prioridad[alerta["estado"]],
            alerta["fecha_vencimiento"] or timezone.localdate(),
        )
    )

    return alertas