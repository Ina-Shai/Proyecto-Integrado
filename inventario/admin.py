from django.contrib import admin

from .models import (
    Categoria, Lote, Marca, Movimiento, Producto, SaldoLote, Sede, Ubicacion, UnidadMedida,
)

admin.site.index_title = "Administración de productos"
admin.site.site_header = "Administración de Riza Tus Rizos"
admin.site.site_title = "Riza Tus Rizos"


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ("nombre",)
    search_fields = ("nombre",)


@admin.register(UnidadMedida)
class UnidadMedidaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "simbolo")
    search_fields = ("nombre", "simbolo")


@admin.register(Sede)
class SedeAdmin(admin.ModelAdmin):
    list_display = ("nombre", "activa")


@admin.register(Ubicacion)
class UbicacionAdmin(admin.ModelAdmin):
    list_display = ("nombre", "sede", "tipo", "activa")
    list_filter = ("sede", "tipo", "activa")


@admin.register(Marca)
class MarcaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "codigo")
    search_fields = ("nombre", "codigo")


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "marca", "categoria", "esta_activo", "precio_venta", "stock_minimo")
    list_filter = ("esta_activo", "categoria", "marca")
    search_fields = ("codigo", "nombre")
    list_select_related = ("categoria", "marca")


@admin.register(Lote)
class LoteAdmin(admin.ModelAdmin):
    list_display = ("identificador", "producto", "codigo_fabricante", "fecha_vencimiento")
    search_fields = ("identificador", "codigo_fabricante", "producto__nombre")
    list_select_related = ("producto",)


class SoloLecturaAdmin(admin.ModelAdmin):
    """Los saldos y movimientos no se editan a mano: solo cambian mediante las pantallas de inventario."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SaldoLote)
class SaldoLoteAdmin(SoloLecturaAdmin):
    list_display = ("lote", "ubicacion", "cantidad")
    list_select_related = ("lote", "ubicacion")


@admin.register(Movimiento)
class MovimientoAdmin(SoloLecturaAdmin):
    list_display = ("id", "tipo", "producto", "lote", "cantidad", "origen", "destino", "motivo", "fecha", "responsable")
    list_filter = ("tipo", "motivo", "fecha")
    search_fields = ("producto__nombre", "lote__identificador")
    list_select_related = ("producto", "lote", "responsable", "origen", "destino")
