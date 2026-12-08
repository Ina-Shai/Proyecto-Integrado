"""Descarga de reportes (Excel o CSV) con las mismas reglas de seguridad contra fórmulas."""
import csv
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone

from .models import Producto


def neutralizar(valor):
    """Excel interpreta como fórmula el texto que empieza con = + - @; se antepone un apóstrofo."""
    if isinstance(valor, str) and valor != "-" and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def _limpio(valor):
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    return neutralizar(valor)


def respuesta_tabular(nombre_base, encabezados, filas, formato):
    """Devuelve la tabla como .xlsx (por defecto) o .csv listo para abrir en Excel."""
    sello = timezone.localtime().strftime("%Y-%m-%d")
    if formato == "csv":
        respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre_base}_{sello}.csv"'
        respuesta.write("﻿")  # BOM: Excel reconoce tildes y eñes
        escritor = csv.writer(respuesta, delimiter=";")
        escritor.writerow(encabezados)
        for fila in filas:
            escritor.writerow([_limpio(c) for c in fila])
        return respuesta

    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = nombre_base[:30]
    hoja.append(list(encabezados))
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="00AC69")
        celda.alignment = Alignment(vertical="center", wrap_text=True)
    anchos = [len(str(h)) + 2 for h in encabezados]
    for fila in filas:
        valores = [_limpio(c) for c in fila]
        hoja.append(valores)
        for i, v in enumerate(valores):
            anchos[i] = max(anchos[i], min(len(str(v)), 50) + 2)
    for i, ancho in enumerate(anchos, start=1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
    hoja.freeze_panes = "A2"
    hoja.auto_filter.ref = hoja.dimensions
    salida = BytesIO()
    libro.save(salida)
    respuesta = HttpResponse(
        salida.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre_base}_{sello}.xlsx"'
    return respuesta


def filtrar_productos_inventario(queryset, consulta="", categoria_id="", subcategoria=""):
    """Filtros del inventario. La búsqueda por lote usa una subconsulta para no multiplicar las sumas de stock."""
    from django.db.models import Exists, OuterRef, Q

    from .models import Lote

    if consulta:
        con_lote = Exists(
            Lote.objects.filter(producto_id=OuterRef("pk")).filter(
                Q(identificador__icontains=consulta) | Q(codigo_fabricante__icontains=consulta)
            )
        )
        queryset = queryset.filter(
            Q(nombre__icontains=consulta) | Q(codigo__icontains=consulta)
            | Q(categoria__nombre__icontains=consulta) | Q(subcategoria__icontains=consulta)
            | Q(marca__nombre__icontains=consulta) | con_lote
        )
    if categoria_id:
        queryset = queryset.filter(categoria_id=categoria_id)
    if subcategoria:
        queryset = queryset.filter(subcategoria=subcategoria)
    return queryset


ENCABEZADOS_PRODUCTOS = [
    "SKU", "Nombre", "Marca", "Categoría", "Subcategoría", "Formato", "Contenido neto", "Unidad", "Precio de venta (CLP)",
    "Stock mínimo tienda", "Stock mínimo peluquería", "Stock tienda", "Stock peluquería", "Stock total", "Estado",
    "Activo", "Código de barras", "Descripción", "Beneficios", "Modo de uso", "Composición", "Ideal para",
    "Características",
]


def filas_productos(queryset):
    for p in queryset:
        yield [
            p.codigo, p.nombre, p.marca.nombre if p.marca else "", p.categoria.nombre, p.subcategoria, p.formato, p.contenido_neto,
            p.unidad_medida.simbolo if p.unidad_medida else "", p.precio_venta, p.stock_minimo,
            p.stock_minimo_peluqueria, p.stock_en_tienda, p.stock_en_peluqueria, p.stock, p.get_estado_display(),
            p.esta_activo, p.codigo_barras, p.descripcion, p.beneficios, p.modo_uso, p.composicion, p.ideal_para,
            p.caracteristicas,
        ]
