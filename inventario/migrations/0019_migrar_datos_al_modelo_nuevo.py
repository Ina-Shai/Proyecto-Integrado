from django.conf import settings
from django.db import migrations


def migrar_datos(apps, schema_editor):
    """Convierte el modelo anterior (stock guardado en el lote, tablas Entrada/Salida) al nuevo
    (saldos por lote y ubicación, libro único de movimientos) sin perder información."""
    Sede = apps.get_model("inventario", "Sede")
    Ubicacion = apps.get_model("inventario", "Ubicacion")
    Lote = apps.get_model("inventario", "Lote")
    SaldoLote = apps.get_model("inventario", "SaldoLote")
    Movimiento = apps.get_model("inventario", "Movimiento")
    Entrada = apps.get_model("inventario", "Entrada")
    Salida = apps.get_model("inventario", "Salida")
    Secuencia = apps.get_model("inventario", "Secuencia")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))

    sede, _ = Sede.objects.get_or_create(nombre="Principal")
    tienda, _ = Ubicacion.objects.get_or_create(sede=sede, nombre="Tienda", defaults={"tipo": "venta"})
    peluqueria, _ = Ubicacion.objects.get_or_create(
        sede=sede, nombre="Peluquería", defaults={"tipo": "uso_interno"}
    )
    Ubicacion.objects.get_or_create(sede=sede, nombre="En terreno", defaults={"tipo": "uso_interno"})
    por_codigo = {"tienda": tienda, "peluqueria": peluqueria}

    lotes = list(Lote.objects.order_by("id"))
    if lotes:
        # Los identificadores escritos a mano pasan a "código del fabricante" y cada lote recibe su número interno.
        for lote in lotes:
            Lote.objects.filter(pk=lote.pk).update(identificador=f"TMP-{lote.pk}")
        for numero, lote in enumerate(lotes, start=1):
            Lote.objects.filter(pk=lote.pk).update(
                codigo_fabricante=lote.identificador[:100],
                identificador=f"L-{numero:06d}",
            )
        Secuencia.objects.update_or_create(clave="lote", defaults={"ultimo_valor": len(lotes)})

    responsable = User.objects.filter(is_superuser=True).order_by("id").first() or User.objects.order_by("id").first()
    ubicacion_de = {lote.pk: por_codigo.get(lote.ubicacion, tienda) for lote in lotes}
    neto = {lote.pk: 0 for lote in lotes}
    nuevos = []

    for e in Entrada.objects.all().order_by("fecha", "id"):
        if e.lote_id is None:
            continue
        neto[e.lote_id] = neto.get(e.lote_id, 0) + e.cantidad
        nuevos.append(Movimiento(
            tipo="entrada", producto_id=e.producto_id, lote_id=e.lote_id, cantidad=e.cantidad,
            destino=ubicacion_de.get(e.lote_id, tienda), motivo=e.motivo or "ajuste_inventario",
            fecha=e.fecha, responsable_id=e.responsable_id, observaciones=e.observaciones,
            idempotency_key=e.idempotency_key,
        ))
    for sa in Salida.objects.all().order_by("fecha", "id"):
        if sa.lote_id is None:
            continue
        neto[sa.lote_id] = neto.get(sa.lote_id, 0) - sa.cantidad
        nuevos.append(Movimiento(
            tipo="salida", producto_id=sa.producto_id, lote_id=sa.lote_id, cantidad=sa.cantidad,
            origen=ubicacion_de.get(sa.lote_id, tienda), motivo=sa.motivo or "ajuste_inventario",
            fecha=sa.fecha, responsable_id=sa.responsable_id, observaciones=sa.observaciones,
            idempotency_key=sa.idempotency_key,
        ))

    # Las existencias que tenían los lotes pueden no coincidir con la suma de sus movimientos
    # (se cargaron a mano). Se registra la diferencia como saldo inicial o ajuste, para que el libro cuadre.
    for lote in lotes:
        diferencia = lote.existencias - neto.get(lote.pk, 0)
        if diferencia > 0 and responsable:
            nuevos.append(Movimiento(
                tipo="entrada", producto_id=lote.producto_id, lote_id=lote.pk, cantidad=diferencia,
                destino=ubicacion_de[lote.pk], motivo="apertura", responsable=responsable,
                observaciones="Saldo inicial al migrar al modelo nuevo",
            ))
        elif diferencia < 0 and responsable:
            nuevos.append(Movimiento(
                tipo="salida", producto_id=lote.producto_id, lote_id=lote.pk, cantidad=-diferencia,
                origen=ubicacion_de[lote.pk], motivo="ajuste_inventario", responsable=responsable,
                observaciones="Ajuste al migrar: las existencias del lote eran menores que sus movimientos",
            ))
        if lote.existencias > 0:
            SaldoLote.objects.create(lote_id=lote.pk, ubicacion=ubicacion_de[lote.pk], cantidad=lote.existencias)

    Movimiento.objects.bulk_create(nuevos)
    _actualizar_permisos(apps)


def _actualizar_permisos(apps):
    """Los roles que podían operar entradas/salidas pasan a operar movimientos; marcas siguen a productos."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    Group = apps.get_model("auth", "Group")
    nuevos = {
        "marca": "Marca", "sede": "Sede", "ubicacion": "Ubicación",
        "saldolote": "Saldo de lote", "movimiento": "Movimiento",
    }
    acciones = {"add": "Can add", "change": "Can change", "delete": "Can delete", "view": "Can view"}
    for modelo, nombre in nuevos.items():
        ct, _ = ContentType.objects.get_or_create(app_label="inventario", model=modelo)
        for accion, texto in acciones.items():
            Permission.objects.get_or_create(
                content_type=ct, codename=f"{accion}_{modelo}", defaults={"name": f"{texto} {nombre.lower()}"},
            )

    def permiso(modelo, accion):
        return Permission.objects.filter(
            content_type__app_label="inventario", codename=f"{accion}_{modelo}"
        ).first()

    for grupo in Group.objects.all():
        tiene = set(grupo.permissions.filter(content_type__app_label="inventario").values_list("codename", flat=True))
        for accion in acciones:
            if f"{accion}_entrada" in tiene or f"{accion}_salida" in tiene:
                p = permiso("movimiento", accion)
                if p:
                    grupo.permissions.add(p)
            if f"{accion}_producto" in tiene and accion in ("view", "add"):
                p = permiso("marca", accion)
                if p:
                    grupo.permissions.add(p)


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0018_nucleo_saldos_movimientos"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(migrar_datos, migrations.RunPython.noop),
    ]
