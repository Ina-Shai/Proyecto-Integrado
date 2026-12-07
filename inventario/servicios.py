"""Operaciones que cambian el inventario.

Regla central: los saldos (SaldoLote) solo se modifican aquí, y siempre junto con un Movimiento
dentro de la misma transacción. Si algo falla, no se guarda nada.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from .models import Lote, Movimiento, SaldoLote, Ubicacion

MAX_CANTIDAD_MOVIMIENTO = 999999

TIPO_ENTRADA = Movimiento.Tipo.ENTRADA
TIPO_SALIDA = Movimiento.Tipo.SALIDA
TIPO_TRASLADO = Movimiento.Tipo.TRASLADO
M = Movimiento.Motivo


def _error(campo, mensaje):
    return ValidationError({campo: mensaje})


def _validar_basico(*, tipo, producto, lote, cantidad, origen, destino, motivo, observaciones):
    if lote.producto_id != producto.pk:
        raise _error("lote", "El lote seleccionado no pertenece al producto elegido.")
    if not isinstance(cantidad, int) or cantidad <= 0:
        raise _error("cantidad", "La cantidad debe ser un número entero mayor que cero.")
    if cantidad > MAX_CANTIDAD_MOVIMIENTO:
        raise _error("cantidad", f"La cantidad no puede superar las {MAX_CANTIDAD_MOVIMIENTO} unidades.")

    if tipo == TIPO_ENTRADA:
        if destino is None:
            raise _error("destino", "Selecciona la ubicación donde entra la mercadería.")
        if motivo not in (*Movimiento.MOTIVOS_ENTRADA, M.CORRECCION):
            raise _error("motivo", "El motivo no corresponde a una entrada.")
    elif tipo == TIPO_SALIDA:
        if origen is None:
            raise _error("origen", "Selecciona la ubicación de donde sale la mercadería.")
        if motivo not in (*Movimiento.MOTIVOS_SALIDA, M.CORRECCION):
            raise _error("motivo", "El motivo no corresponde a una salida.")
        if motivo == M.MERMA and not (observaciones or "").strip():
            raise _error("observaciones", "Ingresa las observaciones de la merma.")
    elif tipo == TIPO_TRASLADO:
        if origen is None or destino is None:
            raise _error("destino", "Selecciona la ubicación de origen y la de destino.")
        if origen.pk == destino.pk:
            raise _error("destino", "El origen y el destino del traslado deben ser distintos.")
        if motivo not in (M.TRASLADO_INTERNO, M.CORRECCION):
            raise _error("motivo", "El motivo no corresponde a un traslado.")
    else:
        raise _error("tipo", "Selecciona un tipo de movimiento válido.")

    for ubicacion in (origen, destino):
        if ubicacion is not None and not ubicacion.activa:
            raise _error("origen" if ubicacion is origen else "destino", "La ubicación seleccionada está inactiva.")


@transaction.atomic
def registrar_movimiento(
    *,
    tipo,
    producto,
    lote,
    cantidad,
    responsable,
    motivo,
    origen=None,
    destino=None,
    observaciones="",
    idempotency_key=None,
    corrige_a=None,
    confirma_envase_sellado=False,
):
    """Registra un movimiento y actualiza los saldos. Devuelve (movimiento, creado).

    Si ya existe un movimiento con la misma clave de envío (idempotency_key), no se repite el efecto
    y se devuelve el existente con creado=False.
    """
    if idempotency_key is not None:
        existente = Movimiento.objects.filter(idempotency_key=idempotency_key).first()
        if existente is not None:
            return existente, False

    observaciones = (observaciones or "").strip()
    if motivo != M.MERMA and motivo != M.CORRECCION and tipo != TIPO_TRASLADO:
        observaciones = observaciones or ""
    _validar_basico(
        tipo=tipo, producto=producto, lote=lote, cantidad=cantidad,
        origen=origen, destino=destino, motivo=motivo, observaciones=observaciones,
    )
    if tipo == TIPO_ENTRADA:
        origen = None
    elif tipo == TIPO_SALIDA:
        destino = None

    if motivo == M.VENTA and not lote.es_vendible():
        raise _error(
            "lote",
            "Este lote no se puede vender: está vencido, vence hoy o no tiene fecha de vencimiento conocida.",
        )

    if tipo == TIPO_TRASLADO and origen.tipo == Ubicacion.Tipo.USO_INTERNO and destino.tipo == Ubicacion.Tipo.VENTA:
        if not confirma_envase_sellado:
            raise _error(
                "destino",
                "Para devolver producto a una ubicación de venta debes confirmar que el envase está sellado y sin uso.",
            )
        if not lote.es_vendible():
            raise _error("lote", "Este lote no puede volver a venta: está vencido o no tiene fecha de vencimiento.")

    # Bloqueo de filas en orden fijo (por id de ubicación) para evitar bloqueos cruzados entre transacciones.
    ubicaciones_ids = sorted({u.pk for u in (origen, destino) if u is not None})
    if destino is not None:
        SaldoLote.objects.get_or_create(lote=lote, ubicacion=destino, defaults={"cantidad": 0})
    saldos = {
        s.ubicacion_id: s
        for s in SaldoLote.objects.select_for_update()
        .filter(lote=lote, ubicacion_id__in=ubicaciones_ids)
        .order_by("ubicacion_id")
    }

    if origen is not None:
        saldo_origen = saldos.get(origen.pk)
        disponible = saldo_origen.cantidad if saldo_origen else 0
        if cantidad > disponible:
            raise _error(
                "cantidad",
                f"Stock insuficiente en {origen.nombre} (disponibles: {disponible}).",
            )
        SaldoLote.objects.filter(pk=saldo_origen.pk).update(cantidad=F("cantidad") - cantidad)
    if destino is not None:
        SaldoLote.objects.filter(pk=saldos[destino.pk].pk).update(cantidad=F("cantidad") + cantidad)

    movimiento = Movimiento(
        tipo=tipo, producto=producto, lote=lote, cantidad=cantidad, origen=origen, destino=destino,
        motivo=motivo, responsable=responsable, observaciones=observaciones or None,
        corrige_a=corrige_a, idempotency_key=idempotency_key,
    )
    movimiento.save()
    return movimiento, True


@transaction.atomic
def registrar_entrada_con_lote(
    *,
    producto,
    cantidad,
    destino,
    responsable,
    motivo=M.COMPRA,
    fecha_vencimiento=None,
    codigo_fabricante="",
    costo_unitario=None,
    observaciones="",
    idempotency_key=None,
):
    """Crea un lote nuevo y su entrada en una sola operación (alta de mercadería recibida)."""
    if idempotency_key is not None:
        existente = Movimiento.objects.filter(idempotency_key=idempotency_key).first()
        if existente is not None:
            return existente, False
    lote = Lote(
        producto=producto, fecha_vencimiento=fecha_vencimiento,
        codigo_fabricante=(codigo_fabricante or "").strip(), costo_unitario=costo_unitario,
    )
    lote.full_clean(exclude=["identificador"])
    lote.save()
    return registrar_movimiento(
        tipo=TIPO_ENTRADA, producto=producto, lote=lote, cantidad=cantidad, responsable=responsable,
        motivo=motivo, destino=destino, observaciones=observaciones, idempotency_key=idempotency_key,
    )


@transaction.atomic
def corregir_movimiento(original, *, responsable, observaciones=""):
    """Deshace un movimiento registrando el movimiento contrario, que referencia al original."""
    original = Movimiento.objects.select_for_update().get(pk=original.pk)
    if original.correcciones.exists():
        raise ValidationError("Este movimiento ya fue corregido.")
    if original.corrige_a_id:
        raise ValidationError("Una corrección no se puede corregir; registra un movimiento nuevo.")

    if original.tipo == TIPO_ENTRADA:
        tipo, origen, destino = TIPO_SALIDA, original.destino, None
    elif original.tipo == TIPO_SALIDA:
        tipo, origen, destino = TIPO_ENTRADA, None, original.origen
    else:
        tipo, origen, destino = TIPO_TRASLADO, original.destino, original.origen

    movimiento, _ = registrar_movimiento(
        tipo=tipo, producto=original.producto, lote=original.lote, cantidad=original.cantidad,
        responsable=responsable, motivo=M.CORRECCION, origen=origen, destino=destino,
        observaciones=observaciones or f"Corrige el movimiento n.º {original.pk}", corrige_a=original,
    )
    return movimiento
