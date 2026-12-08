"""Ayudas para las pruebas: crean datos mínimos usando los mismos servicios que usa el sistema."""
from datetime import date, timedelta

from django.contrib.auth import get_user_model

from cuentas.models import Cuenta

from .models import Categoria, Lote, Marca, Movimiento, Producto, Ubicacion, UnidadMedida, ubicacion_peluqueria, ubicacion_tienda
from .servicios import registrar_entrada_con_lote


def crear_usuario(username="operador", superusuario=True):
    usuario = get_user_model().objects.create_user(
        username=username, email=f"{username}@example.com", password="clave-segura-123",
        is_staff=superusuario, is_superuser=superusuario,
    )
    Cuenta.objects.create(usuario=usuario, correo=usuario.email, correo_verificado=True)
    return usuario


def crear_producto(nombre="Producto de prueba", marca=None, categoria=None, **extra):
    categoria = categoria or Categoria.objects.get_or_create(nombre="Cuidado")[0]
    unidad = extra.pop("unidad_medida", None) or UnidadMedida.objects.get_or_create(
        nombre="Mililitro", defaults={"simbolo": "ml"})[0]
    return Producto.objects.create(nombre=nombre, categoria=categoria, unidad_medida=unidad, marca=marca, **extra)


def crear_lote_con_stock(producto, cantidad, responsable, destino=None, vence_en_dias=365, **extra):
    """Crea un lote con `cantidad` unidades. vence_en_dias=None deja el vencimiento desconocido."""
    destino = destino or ubicacion_tienda()
    fecha = date.today() + timedelta(days=vence_en_dias) if vence_en_dias is not None else None
    movimiento, _ = registrar_entrada_con_lote(
        producto=producto, cantidad=cantidad, destino=destino, responsable=responsable,
        fecha_vencimiento=fecha, **extra,
    )
    return movimiento.lote
