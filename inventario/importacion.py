"""Carga inicial desde la planilla Excel (hojas Productos y Lotes).

Es idempotente: volver a cargar la misma planilla no duplica productos ni stock.
"""
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from .contenido import clave_contenido, contenidos_compatibles, clave_nombre_producto, normalizar_contenido, obtener_unidad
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
            codigos = {}
            if "Marcas" in libro.sheetnames:
                for _, m in _filas(libro["Marcas"]):
                    if _texto(m.get("marca")) and _texto(m.get("codigo_marca")):
                        codigos[normalizar_nombre(_texto(m["marca"]))] = _texto(m["codigo_marca"]).upper()
            _cargar_productos(libro["Productos"], resultado, codigos)
            if "Lotes" in libro.sheetnames:
                _cargar_lotes(libro["Lotes"], resultado, responsable, huella)
            if solo_revisar or resultado.errores:
                raise _Cancelar
    except _Cancelar:
        pass
    except IntegrityError:
        resultado.errores.append(
            "Hubo un conflicto con datos que ya existen (por ejemplo, otra carga en curso). "
            "Espera un momento y vuelve a intentarlo."
        )
    except ValueError as exc:
        resultado.errores.append(str(exc))
    return resultado


def _cargar_productos(hoja, resultado, codigos_marca=None):
    """Carga con pocas consultas: lee marcas, categorías, unidades y productos una sola vez."""
    codigos_marca = codigos_marca or {}
    marcas = {normalizar_nombre(m.nombre): m for m in Marca.objects.all()}
    categorias = {normalizar_nombre(c.nombre): c for c in Categoria.objects.all()}
    unidades = {u.simbolo.lower(): u for u in UnidadMedida.objects.all()}
    existentes = defaultdict(list)  # (nombre, marca) → contenidos ya cargados
    for p in Producto.objects.select_related("unidad_medida").only(
            "nombre", "marca_id", "contenido_neto", "unidad_medida__simbolo"):
        existentes[(clave_nombre_producto(p.nombre), p.marca_id)].append(
            clave_contenido(p.contenido_neto, p.unidad_medida.simbolo if p.unidad_medida_id else ""))
    skus_usados = {c.upper() for c in Producto.objects.values_list("codigo", flat=True)}
    nuevos = []
    for n, d in _filas(hoja):
        nombre = " ".join(_texto(d.get("nombre")).split()).upper()
        if not nombre:
            resultado.errores.append(f"Productos fila {n}: falta el nombre.")
            continue
        try:
            marca = None
            nombre_marca = " ".join(_texto(d.get("marca")).split()).upper()
            if nombre_marca:
                clave_m = normalizar_nombre(nombre_marca)
                marca = marcas.get(clave_m)
                if marca is None:
                    codigo = codigos_marca.get(clave_m, "")
                    marca = Marca(nombre=nombre_marca, codigo=codigo)
                    marca.save()
                    marcas[clave_m] = marca
            contenido = _numero(d.get("contenido_neto"))
            simbolo = _texto(d.get("unidad_contenido")).lower()
            if contenido is not None and simbolo:
                contenido, simbolo = normalizar_contenido(contenido, simbolo)  # 1000 g → 1 kg
            clave = (clave_nombre_producto(nombre), marca.pk if marca else None)
            clave_cont = clave_contenido(contenido, simbolo)
            if any(contenidos_compatibles(clave_cont, otro) for otro in existentes.get(clave, [])):
                resultado.productos_existentes += 1
                continue
            nombre_cat = " ".join(_texto(d.get("categoria")).split()).upper() or "SIN CATEGORÍA"
            clave_c = normalizar_nombre(nombre_cat)
            categoria = categorias.get(clave_c)
            if categoria is None:
                categoria = Categoria.objects.create(nombre=nombre_cat)
                categorias[clave_c] = categoria
            unidad = None
            if simbolo:
                unidad = unidades.get(simbolo)
                if unidad is None:
                    unidad = obtener_unidad(simbolo)
                    unidades[simbolo] = unidad
            sku = _texto(d.get("sku")).upper()
            if sku and sku in skus_usados:
                raise ValueError(f"el SKU {sku} ya pertenece a otro producto")
            producto = Producto(
                codigo=sku, nombre=nombre, marca=marca, categoria=categoria, unidad_medida=unidad,
                subcategoria=" ".join(_texto(d.get("subcategoria")).split()).upper()[:80],
                formato=" ".join(_texto(d.get("formato")).split()).upper(), contenido_neto=contenido,
                precio_venta=_numero(d.get("precio_venta"), entero=True) or 0,
                stock_minimo=_numero(d.get("stock_minimo"), entero=True) or 0,
                stock_minimo_peluqueria=_numero(d.get("stock_minimo_peluqueria"), entero=True) or 0,
                descripcion=_texto(d.get("descripcion")), beneficios=_texto(d.get("beneficios")),
                modo_uso=_texto(d.get("modo_uso")), composicion=_texto(d.get("composicion")),
                ideal_para=_texto(d.get("ideal_para")), caracteristicas=_texto(d.get("caracteristicas"))[:300],
            )
            producto.full_clean(exclude=["codigo"], validate_unique=False, validate_constraints=False)
            if sku:
                skus_usados.add(sku)
                nuevos.append(producto)
            else:
                producto.save()  # el sistema asigna el SKU
                skus_usados.add(producto.codigo.upper())
            existentes[clave].append(clave_cont)
            resultado.productos_creados += 1
        except (ValueError, ValidationError) as exc:
            detalle = "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            resultado.errores.append(f"Productos fila {n} ({nombre}): {detalle}")
    if nuevos and not resultado.errores:
        Producto.objects.bulk_create(nuevos)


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
