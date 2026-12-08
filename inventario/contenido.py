"""Contenido de los productos: conversión de unidades y comparación para detectar duplicados.

Ejemplo: "1000 gr" y "1 kg" son lo mismo y quedan guardados como 1 kg.
"""
import re
from decimal import Decimal

# Cada unidad pertenece a una familia y tiene un factor respecto a la unidad base (g o ml).
UNIDADES_CONOCIDAS = {
    "g": ("peso", Decimal(1)), "gr": ("peso", Decimal(1)), "grs": ("peso", Decimal(1)),
    "gramo": ("peso", Decimal(1)), "gramos": ("peso", Decimal(1)),
    "kg": ("peso", Decimal(1000)), "kl": ("peso", Decimal(1000)), "kilo": ("peso", Decimal(1000)),
    "kilos": ("peso", Decimal(1000)), "kgs": ("peso", Decimal(1000)),
    "ml": ("volumen", Decimal(1)), "cc": ("volumen", Decimal(1)),
    "l": ("volumen", Decimal(1000)), "lt": ("volumen", Decimal(1000)), "lts": ("volumen", Decimal(1000)),
    "litro": ("volumen", Decimal(1000)), "litros": ("volumen", Decimal(1000)),
}
BASE_Y_MAYOR = {"peso": ("g", "kg"), "volumen": ("ml", "l")}
NOMBRES_UNIDAD = {"g": "Gramo", "kg": "Kilogramo", "ml": "Mililitro", "l": "Litro"}

# Texto de contenido dentro de un nombre: "1KL", "90 G", "300ML", "1.5 LT"
PATRON_CONTENIDO_EN_NOMBRE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:" + "|".join(sorted(UNIDADES_CONOCIDAS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def cantidad_base(valor, simbolo):
    """Cantidad en gramos o mililitros, con su familia. None si no se puede convertir."""
    clave = (simbolo or "").strip().lower()
    if valor is None or clave not in UNIDADES_CONOCIDAS:
        return None
    familia, factor = UNIDADES_CONOCIDAS[clave]
    return familia, Decimal(valor) * factor


def normalizar_contenido(valor, simbolo):
    """Devuelve (valor, símbolo) en la unidad más natural: 1000 g → 1 kg; 0,5 kg → 500 g."""
    base = cantidad_base(valor, simbolo)
    if base is None:
        return valor, simbolo
    familia, cantidad = base
    chica, grande = BASE_Y_MAYOR[familia]
    if cantidad >= 1000:
        return (cantidad / 1000).quantize(Decimal("0.01")).normalize(), grande
    return cantidad.quantize(Decimal("0.01")).normalize(), chica


def clave_contenido(valor, simbolo):
    """Clave para comparar contenidos: 1000 g y 1 kg dan la misma."""
    if valor is None:
        return None
    base = cantidad_base(valor, simbolo)
    if base is not None:
        return base
    return (str(simbolo or "").lower(), Decimal(valor))


def contenidos_compatibles(a, b):
    """Dos contenidos coinciden si son iguales o si a uno de los dos no se le registró contenido."""
    return a is None or b is None or a == b


def quitar_contenido_del_nombre(nombre):
    """Quita del nombre el contenido escrito ('… CARIBE 1KL' → '… CARIBE')."""
    return " ".join(PATRON_CONTENIDO_EN_NOMBRE.sub(" ", nombre or "").split())


def texto_contenido(valor, simbolo, formato=""):
    """'300 ml (envase)'. Si falta el contenido, solo el formato; si falta todo, un guion."""
    partes = ""
    if valor is not None:
        numero = format(Decimal(valor).normalize(), "f")
        partes = f"{numero} {simbolo}".strip()
    if formato:
        return f"{partes} ({formato.lower()})" if partes else formato.lower()
    return partes or "—"


def obtener_unidad(simbolo):
    """Unidad de medida con ese símbolo; la crea si no existe todavía."""
    from .models import UnidadMedida

    clave = (simbolo or "").strip().lower()
    unidad = UnidadMedida.objects.filter(simbolo__iexact=clave).order_by("pk").first()
    if unidad is None:
        unidad, _ = UnidadMedida.objects.get_or_create(
            nombre=NOMBRES_UNIDAD.get(clave, clave.capitalize()), defaults={"simbolo": clave}
        )
    return unidad


def clave_nombre_producto(nombre):
    """Nombre comparable: sin mayúsculas, tildes, símbolos ni contenido escrito ('… 1KL')."""
    from .models import normalizar_nombre

    return normalizar_nombre(quitar_contenido_del_nombre(nombre))
