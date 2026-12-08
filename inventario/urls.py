from django.urls import path
from . import views
from .views import (
    ProductoListView,
    ProductoCreateView,
    CategoriaCreateView,
    ProductoUpdateView,
    ProductoDesactivarView,
    LotesCreateView,
    MarcaCreateView,
)

urlpatterns = [
    path('', views.inicio_view, name='home'),
    path('inicio/', views.inicio_view, name='inicio'),
    path('inventario/', views.inventario_view, name='inventario'),
    path('productos/', ProductoListView.as_view(), name='producto_list'),
    path('productos/importar/', views.importar_planilla_view, name='importar_planilla'),
    path('productos/nuevo/', ProductoCreateView.as_view(), name='producto_create'),
    path('marcas/nueva/', MarcaCreateView.as_view(), name='marca_create'),
    path('marcas/rapida/', views.marca_rapida_view, name='marca_rapida'),
    path('categorias/rapida/', views.categoria_rapida_view, name='categoria_rapida'),
    path('categorias/nueva/', CategoriaCreateView.as_view(), name='categoria_create'),
    path('productos/<int:pk>/editar/', ProductoUpdateView.as_view(), name='producto_update'),
    path('productos/<int:pk>/desactivar/', ProductoDesactivarView.as_view(), name='producto_desactivar'),
    path('movimientos/', views.movimientos_view, name='movimientos'),
    path('movimientos/nuevo/', views.movimiento_nuevo_view, name='movimiento_nuevo'),
    path('movimientos/<int:pk>/corregir/', views.corregir_movimiento_view, name='corregir_movimiento'),
    path('movimientos/historial/', views.historial_movimientos_view, name='historial_movimientos'),
    path(
        'movimientos/historial/exportar/',
        views.exportar_historial_movimientos_view,
        name='exportar_historial_movimientos',
    ),
    path("lotes/", views.lotes_view, name="lotes"),
    path("alertas/", views.alertas_view, name="alertas"),
    path('lotes/nuevo/', LotesCreateView.as_view(), name='lotes_create'),
    path("lotes/<int:pk>/editar/", views.LotesUpdateView.as_view(), name="lote_editar"),
]