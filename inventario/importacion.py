"""Carga inicial desde la planilla Excel (hojas Productos y Lotes).

Es idempotente: volver a cargar la misma planilla no duplica productos ni stock.
"""
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Categoria, Marca, Movimiento, Producto, Ubicacion, UnidadMedida, normalizar_nombre
from .servicios import registrar_entrada_con_lote

MAX_FILAS = 5000
UNIDADES = {"g": "Gramo", "kg": "Kilogramo", "ml": "Mililitro", "l": "Litro", "un": "Unidad"}


@dataclass
class Resultado:
    productos_creados: int = 0
    productos_existentes: int = 0
    lotes_creados: int = 0
    lotes_repetidos: int = 0
    errores: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errores


class _Cancelar(Exception):
    pass


def _texto(valor):
    return str(valor).strip() if valor is not None and str(valor).strip() else ""


def _numero(valor, entero=False):
    if valor in (None, ""):
        return None
    try:
        n = Decimal(str(valor).replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"'{valor}' no es un número")
    if n < 0:
        raise ValueError("no puede ser negativo")
    return int(n) if entero else n


def _filas(hoja):
    filas = hoja.iter_rows(values_only=True)
    cabecera = [_texto(c).lower() for c in next(filas, ())]
    for n, fila in enumerate(filas, start=2):
        if n > MAX_FILAS + 1:
            raise ValueError(f"La hoja {hoja.title} supera las {MAX_FILAS} filas.")
        datos = {cabecera[i]: fila[i] for i in range(min(len(cabecera), len(fila))) if cabecera[i]}
        if any(_texto(v) for v in datos.values()):
            yield n, datos


def importar_planilla(archivo, responsable, solo_revisar=True):
    """Lee el .xlsx y carga productos y lotes. Con solo_revisar=True no guarda nada."""
    import openpyxl

    contenido = archivo.read()
    huella = hashlib.sha256(contenido).hexdigest()
    archivo.seek(0)
    try:
        libro = openpyxl.load_workbook(archivo, data_only=True, read_only=True)
    except Exception:
        r = Resultado()
        r.errores.append("No se pudo leer el archivo. Debe ser un Excel (.xlsx) sin contraseña.")
        return r
    resultado = Resultado()
    if "Productos" not in libro.sheetnames:
        resultado.errores.append("Falta la hoja 'Productos'.")
        return resultado
    try:
        with transaction.atomic():
            _cargar_productos(libro["Productos"], resultado)
            if "Lotes" in libro.sheetnames:
                _cargar_lotes(libro["Lotes"], resultado, responsable, huella)
            if solo_revisar or resultado.errores:
                raise _Cancelar
    except _Cancelar:
        pass
    except ValueError as exc:
        resultado.errores.append(str(exc))
    return resultado


def _cargar_productos(hoja, resultado):
    claves_existentes = {}
    for p in Producto.objects.select_related("marca"):
        claves_existentes[(normalizar_nombre(p.nombre), p.marca_id)] = p
    vistos = set()
    for n, d in _filas(hoja):
        nombre = " ".join(_texto(d.get("nombre")).split())
        if not nombre:
            resultado.errores.append(f"Productos fila {n}: falta el nombre.")
            continue
        try:
            marca = None
            if _texto(d.get("marca")):
                clave_m = normalizar_nombre(_texto(d["marca"]))
                marca = next((m for m in Marca.objects.all() if normalizar_nombre(m.nombre) == clave_m), None)
                if marca is None:
                    marca = Marca.objects.create(nombre=" ".join(_texto(d["marca"]).split()))
            clave = (normalizar_nombre(nombre), marca.pk if marca else None)
            if clave in claves_existentes or clave in vistos:
                resultado.productos_existentes += 1
                continue
            nombre_cat = " ".join(_texto(d.get("categoria")).split()) or "Sin categoría"
            clave_c = normalizar_nombre(nombre_cat)
            categoria = next((c for c in Categoria.objects.all() if normalizar_nombre(c.nombre) == clave_c), None)
            categoria = categoria or Categoria.objects.create(nombre=nombre_cat)
            unidad = None
            simbolo = _texto(d.get("unidad_contenido")).lower()
            if simbolo:
                unidad = UnidadMedida.objects.filter(simbolo__iexact=simbolo).first() or UnidadMedida.objects.create(
                    nombre=UNIDADES.get(simbolo, simbolo), simbolo=simbolo
                )
            sku = _texto(d.get("sku")).upper()
            if sku and Producto.objects.filter(codigo__iexact=sku).exists():
                raise ValueError(f"el SKU {sku} ya pertenece a otro producto")
            producto = Producto(
                codigo=sku, nombre=nombre, marca=marca, categoria=categoria, unidad_medida=unidad,
                formato=_texto(d.get("formato")), contenido_neto=_numero(d.get("contenido_neto")),
                precio_venta=_numero(d.get("precio_venta"), entero=True) or 0,
                stock_minimo=_numero(d.get("stock_minimo"), entero=True) or 0,
            )
            producto.full_clean(exclude=["codigo"])
            producto.save()
            vistos.add(clave)
            resultado.productos_creados += 1
        except (ValueError, ValidationError) as exc:
            detalle = "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            resultado.errores.append(f"Productos fila {n} ({nombre}): {detalle}")


def _cargar_lotes(hoja, resultado, responsable, huella):
    for n, d in _filas(hoja):
        sku = _texto(d.get("sku")).upper()
        if not sku or not _texto(d.get("cantidad")):
            continue
        try:
            producto = Producto.objects.filter(codigo__iexact=sku).first()
            if producto is None:
                raise ValueError(f"no existe un producto con SKU {sku}")
            ubicacion = Ubicacion.objects.filter(nombre__iexact=_texto(d.get("ubicacion")) or "Tienda", activa=True).first()
            if ubicacion is None:
                raise ValueError(f"la ubicación '{_texto(d.get('ubicacion'))}' no existe")
            vence = d.get("fecha_vencimiento")
            if isinstance(vence, datetime):
                vence = vence.date()
            elif _texto(vence) and not isinstance(vence, date):
                vence = datetime.strptime(_texto(vence), "%d/%m/%Y").date()
            elif not _texto(vence):
                vence = None
            clave = uuid.uuid5(uuid.NAMESPACE_URL, f"{huella}:{n}")
            _, creado = registrar_entrada_con_lote(
                producto=producto, cantidad=_numero(d.get("cantidad"), entero=True), destino=ubicacion,
                responsable=responsable, motivo=Movimiento.Motivo.APERTURA, fecha_vencimiento=vence,
                codigo_fabricante=_texto(d.get("codigo_fabricante")), costo_unitario=_numero(d.get("costo_unitario")),
                idempotency_key=clave,
            )
            if creado:
                resultado.lotes_creados += 1
            else:
                resultado.lotes_repetidos += 1
        except (ValueError, ValidationError) as exc:
            detalle = "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            resultado.errores.append(f"Lotes fila {n} ({sku}): {detalle}")
