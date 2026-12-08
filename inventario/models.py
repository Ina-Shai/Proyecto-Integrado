import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone
import re
import unicodedata
from datetime import date

UMBRAL_STOCK_BAJO = 10
FECHA_VENCIMIENTO_MIN = date(1901, 1, 1)
FECHA_VENCIMIENTO_MAX = date(2099, 12, 31)
MAX_EXISTENCIAS_LOTE = 999999


def _incluir_en_update_fields(kwargs, *campos):
    update_fields = kwargs.get("update_fields")
    if update_fields is not None:
        kwargs["update_fields"] = set(update_fields) | set(campos)



class Categoria(models.Model):
    nombre = models.CharField(max_length=100, unique=True, verbose_name="Nombre de la categoría")

    class Meta:
        verbose_name = "Categoría"
        verbose_name_plural = "Categorías"

    def __str__(self):
        return self.nombre


class UnidadMedida(models.Model):
    nombre = models.CharField(max_length=50, unique=True, verbose_name="Nombre de la unidad")
    simbolo = models.CharField(max_length=10, verbose_name="Símbolo")
    class Meta:
        verbose_name = "Unidad de medida"
        verbose_name_plural = "Unidades de medida"

    def __str__(self):
        return f"{self.nombre} ({self.simbolo})"



def normalizar_nombre(texto):
    """Forma comparable de un nombre: sin tildes, en minúsculas y sin símbolos ni espacios repetidos.

    "Shampoo  LOREnzo. Rivera" y "shampoo lorenzo rivera" dan el mismo resultado,
    así se detectan duplicados que solo difieren en el formato.
    """
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sin_tildes.lower()).split())


class Sede(models.Model):
    """Local físico del negocio. Hoy existe una sola; permite crecer a más sedes sin rediseñar."""

    nombre = models.CharField(max_length=100, unique=True)
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Sede"
        verbose_name_plural = "Sedes"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Ubicacion(models.Model):
    """Lugar donde está físicamente el stock. Tipo 'venta' = disponible para vender; 'uso_interno' = no."""

    class Tipo(models.TextChoices):
        VENTA = "venta", "Venta"
        USO_INTERNO = "uso_interno", "Uso interno"

    sede = models.ForeignKey(Sede, on_delete=models.PROTECT, related_name="ubicaciones")
    nombre = models.CharField(max_length=100)
    tipo = models.CharField(max_length=20, choices=Tipo.choices, default=Tipo.VENTA)
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Ubicación"
        verbose_name_plural = "Ubicaciones"
        ordering = ["sede__nombre", "nombre"]
        constraints = [
            models.UniqueConstraint(fields=["sede", "nombre"], name="ubicacion_unica_por_sede"),
        ]

    def __str__(self):
        return self.nombre

    @property
    def es_de_venta(self):
        return self.tipo == self.Tipo.VENTA


NOMBRE_SEDE_PRINCIPAL = "Principal"
NOMBRE_TIENDA = "Tienda"
NOMBRE_PELUQUERIA = "Peluquería"


def _ubicacion_base(nombre, tipo):
    sede, _ = Sede.objects.get_or_create(nombre=NOMBRE_SEDE_PRINCIPAL)
    ubicacion, _ = Ubicacion.objects.get_or_create(sede=sede, nombre=nombre, defaults={"tipo": tipo})
    return ubicacion


def ubicacion_tienda():
    return _ubicacion_base(NOMBRE_TIENDA, Ubicacion.Tipo.VENTA)


def ubicacion_peluqueria():
    return _ubicacion_base(NOMBRE_PELUQUERIA, Ubicacion.Tipo.USO_INTERNO)


class Marca(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    codigo = models.CharField(
        max_length=4,
        unique=True,
        blank=True,
        verbose_name="Código de marca",
        help_text="Se usa como prefijo del SKU de sus productos. Se genera automáticamente.",
    )

    class Meta:
        verbose_name = "Marca"
        verbose_name_plural = "Marcas"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    def clean(self):
        super().clean()
        existente = Marca.objects.filter(nombre__iexact=(self.nombre or "").strip())
        if self.pk:
            existente = existente.exclude(pk=self.pk)
        if existente.exists():
            raise ValidationError({"nombre": "Ya existe una marca con este nombre."})

    def save(self, *args, **kwargs):
        self.nombre = (self.nombre or "").strip()
        if not self.codigo:
            self.codigo = generar_codigo_marca(self.nombre)
        else:
            self.codigo = self.codigo.strip().upper()
        super().save(*args, **kwargs)


def generar_codigo_marca(nombre):
    """Tres letras del nombre; si ya existe, cuatro letras; si aún choca, se agrega un dígito."""
    letras = "".join(ch for ch in unicodedata.normalize("NFKD", nombre).upper() if ch.isascii() and ch.isalpha())
    letras = (letras + "XXXX")[:4]
    candidatos = [letras[:3], letras[:4]]
    for candidato in candidatos:
        if not Marca.objects.filter(codigo=candidato).exists():
            return candidato
    for n in range(1, 10):
        candidato = f"{letras[:3]}{n}"
        if not Marca.objects.filter(codigo=candidato).exists():
            return candidato
    raise ValidationError("No se pudo generar un código de marca único. Ingresa uno manualmente.")


class Secuencia(models.Model):
    """Contadores correlativos. Se bloquea la fila dentro de la transacción para no repetir números."""

    clave = models.CharField(max_length=50, unique=True)
    ultimo_valor = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Secuencia"
        verbose_name_plural = "Secuencias"

    def __str__(self):
        return f"{self.clave}: {self.ultimo_valor}"


def siguiente_valor(clave):
    """Entrega el siguiente número de la secuencia. Debe llamarse dentro de una transacción."""
    with transaction.atomic():
        Secuencia.objects.get_or_create(clave=clave)
        secuencia = Secuencia.objects.select_for_update().get(clave=clave)
        secuencia.ultimo_valor += 1
        secuencia.save(update_fields=["ultimo_valor"])
        return secuencia.ultimo_valor


class ProductoQuerySet(models.QuerySet):
    def con_stock(self):
        """Agrega el stock calculado desde los saldos: total y por tipo de ubicación."""
        return self.annotate(
            stock_total=Coalesce(Sum("lotes__saldos__cantidad"), 0),
            stock_venta=Coalesce(
                Sum("lotes__saldos__cantidad", filter=Q(lotes__saldos__ubicacion__tipo=Ubicacion.Tipo.VENTA)), 0
            ),
            stock_uso_interno=Coalesce(
                Sum(
                    "lotes__saldos__cantidad",
                    filter=Q(lotes__saldos__ubicacion__tipo=Ubicacion.Tipo.USO_INTERNO),
                ),
                0,
            ),
        )

    def con_historial_ubicacion(self):
        """Marca si el producto alguna vez tuvo unidades en tienda o en peluquería (aunque hoy tenga 0)."""
        def tuvo(tipo):
            return Exists(
                SaldoLote.objects.filter(lote__producto_id=OuterRef("pk"), ubicacion__tipo=tipo)
            )

        return self.annotate(
            tuvo_tienda=tuvo(Ubicacion.Tipo.VENTA), tuvo_peluqueria=tuvo(Ubicacion.Tipo.USO_INTERNO)
        )

    def con_estado_stock(self, estado):
        """Filtra por estado de stock derivado (no se guarda en la base)."""
        qs = self.con_stock()
        if estado == Producto.Estado.SIN_STOCK:
            return qs.filter(stock_total=0)
        minimo_total = F("stock_minimo") + F("stock_minimo_peluqueria")
        if estado == Producto.Estado.STOCK_BAJO:
            return qs.filter(stock_total__gt=0, stock_total__lt=minimo_total)
        if estado == Producto.Estado.DISPONIBLE:
            return qs.filter(stock_total__gte=minimo_total, stock_total__gt=0)
        return qs


class Producto(models.Model):
    class Estado(models.TextChoices):
        DISPONIBLE = "disponible", "Disponible"
        STOCK_BAJO = "stock_bajo", "Stock bajo"
        SIN_STOCK = "sin_stock", "Agotado"

    codigo = models.CharField(
        max_length=50, unique=True, db_index=True, blank=True, verbose_name="SKU",
        help_text="Se genera automáticamente a partir de la marca. No se reutiliza.",
    )
    codigo_barras = models.CharField(
        max_length=64, unique=True, null=True, blank=True, verbose_name="Código de barras (opcional)"
    )
    nombre = models.CharField(max_length=150, verbose_name="Nombre del producto")
    marca = models.ForeignKey(
        Marca, on_delete=models.PROTECT, related_name="productos", null=True, blank=True, verbose_name="Marca"
    )
    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name="productos", verbose_name="Categoría"
    )
    unidad_medida = models.ForeignKey(
        UnidadMedida, on_delete=models.PROTECT, related_name="productos", verbose_name="Unidad de medida",
        null=True, blank=True,
    )
    subcategoria = models.CharField(max_length=80, blank=True, verbose_name="Subcategoría")
    formato = models.CharField(max_length=50, blank=True, verbose_name="Formato")
    contenido_neto = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="Contenido neto"
    )
    precio_venta = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Precio de venta (CLP, IVA incluido)"
    )
    stock_minimo = models.PositiveIntegerField(default=UMBRAL_STOCK_BAJO, verbose_name="Stock mínimo en tienda")
    stock_minimo_peluqueria = models.PositiveIntegerField(
        default=0, verbose_name="Stock mínimo en peluquería",
        help_text="0 = sin aviso para la peluquería.",
    )
    descripcion = models.TextField(blank=True, verbose_name="Descripción")
    beneficios = models.TextField(blank=True, verbose_name="Beneficios")
    modo_uso = models.TextField(blank=True, verbose_name="Modo de uso")
    composicion = models.TextField(blank=True, verbose_name="Composición (ingredientes)")
    ideal_para = models.TextField(blank=True, verbose_name="Ideal para")
    caracteristicas = models.CharField(
        max_length=300, blank=True, verbose_name="Características",
        help_text="Por ejemplo: vegano, libre de parabenos, cruelty free.",
    )
    # La imagen se guarda reducida en la base de datos: funciona igual en cualquier hosting, sin servicio de archivos.
    imagen_datos = models.BinaryField(null=True, blank=True, editable=False)
    imagen_tipo = models.CharField(max_length=30, blank=True, editable=False)
    tiene_imagen = models.BooleanField(default=False, editable=False)
    esta_activo = models.BooleanField(default=True, verbose_name="Está activo")
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, verbose_name="Última actualización")

    class _Gestor(models.Manager.from_queryset(ProductoQuerySet)):
        def get_queryset(self):
            # Las listas no necesitan los bytes de la imagen; se leen solo al servirla.
            return super().get_queryset().defer("imagen_datos")

    objects = _Gestor()

    class Meta:
        verbose_name = "Producto"
        verbose_name_plural = "Productos"
        ordering = ["nombre"]
        constraints = [
            models.UniqueConstraint(Lower("codigo"), name="producto_codigo_unico_sin_mayusculas"),
        ]

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"

    # El stock y el estado se calculan desde los saldos; no se guardan.
    @property
    def contenido_texto(self):
        from .contenido import texto_contenido

        simbolo = self.unidad_medida.simbolo if self.unidad_medida_id else ""
        return texto_contenido(self.contenido_neto, simbolo, self.formato)

    @property
    def stock(self):
        if hasattr(self, "stock_total"):
            return self.stock_total
        return SaldoLote.objects.filter(lote__producto_id=self.pk).aggregate(t=Sum("cantidad"))["t"] or 0

    def _stock_por_tipo(self, tipo, atributo):
        if hasattr(self, atributo):
            return getattr(self, atributo)
        return (
            SaldoLote.objects.filter(lote__producto_id=self.pk, ubicacion__tipo=tipo)
            .aggregate(t=Sum("cantidad"))["t"] or 0
        )

    @property
    def stock_en_tienda(self):
        return self._stock_por_tipo(Ubicacion.Tipo.VENTA, "stock_venta")

    @property
    def stock_en_peluqueria(self):
        return self._stock_por_tipo(Ubicacion.Tipo.USO_INTERNO, "stock_uso_interno")

    @classmethod
    def _estado_de(cls, stock, minimo):
        if stock == 0:
            return cls.Estado.SIN_STOCK
        if stock < minimo:
            return cls.Estado.STOCK_BAJO
        return cls.Estado.DISPONIBLE

    @property
    def estado(self):
        """Estado general: total de unidades contra la suma de los mínimos de tienda y peluquería."""
        return self._estado_de(self.stock, self.stock_minimo + self.stock_minimo_peluqueria)

    @property
    def estado_tienda(self):
        return self._estado_de(self.stock_en_tienda, self.stock_minimo)

    @property
    def estado_peluqueria(self):
        return self._estado_de(self.stock_en_peluqueria, self.stock_minimo_peluqueria)

    def get_estado_display(self):
        return self.Estado(self.estado).label

    def get_estado_tienda_display(self):
        return self.Estado(self.estado_tienda).label

    def get_estado_peluqueria_display(self):
        return self.Estado(self.estado_peluqueria).label

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = generar_sku(self.marca)
        super().save(*args, **kwargs)


def generar_sku(marca):
    """SKU = código de marca + correlativo (ETN-001). Sin marca, prefijo GEN. Nunca se reutiliza."""
    prefijo = marca.codigo if marca else "GEN"
    while True:
        candidato = f"{prefijo}-{siguiente_valor(f'sku:{prefijo}'):03d}"
        if not Producto.objects.filter(codigo__iexact=candidato).exists():
            return candidato


class LoteQuerySet(models.QuerySet):
    def con_existencias(self):
        return self.annotate(existencias_total=Coalesce(Sum("saldos__cantidad"), 0))


class Lote(models.Model):
    class Estado(models.TextChoices):
        VIGENTE = "vigente", "Vigente"
        VENCIDO = "vencido", "Vencido"
        SIN_VENCIMIENTO = "sin_vencimiento", "Sin vencimiento"

    producto = models.ForeignKey(
        Producto, on_delete=models.PROTECT, related_name="lotes", verbose_name="Producto"
    )
    identificador = models.CharField(
        max_length=50, unique=True, blank=True, verbose_name="N.º de lote",
        help_text="Se genera automáticamente (L-000045).",
    )
    codigo_fabricante = models.CharField(
        max_length=100, blank=True, verbose_name="Código del fabricante (opcional)"
    )
    fecha_vencimiento = models.DateField(verbose_name="Vencimiento", blank=True, null=True)
    costo_unitario = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name="Costo unitario (opcional)"
    )
    fecha_creacion = models.DateTimeField(default=timezone.now, editable=False)

    objects = LoteQuerySet.as_manager()

    class Meta:
        verbose_name = "Lote"
        verbose_name_plural = "Lotes"
        ordering = ["fecha_vencimiento"]

    def __str__(self):
        return f"Lote de {self.producto.nombre} - Vence el {self.fecha_vencimiento}"

    @property
    def estado(self):
        if self.fecha_vencimiento is None:
            return self.Estado.SIN_VENCIMIENTO
        if timezone.localdate() >= self.fecha_vencimiento:
            return self.Estado.VENCIDO
        return self.Estado.VIGENTE

    def get_estado_display(self):
        return self.Estado(self.estado).label

    @property
    def existencias(self):
        if hasattr(self, "existencias_total"):
            return self.existencias_total
        return self.saldos.aggregate(t=Sum("cantidad"))["t"] or 0

    @property
    def ubicaciones_con_saldo(self):
        return [s.ubicacion for s in self.saldos.all() if s.cantidad > 0]

    @property
    def ubicacion(self):
        """Texto con las ubicaciones donde hay unidades de este lote (para listados)."""
        nombres = [u.nombre for u in self.ubicaciones_con_saldo]
        return ", ".join(nombres) if nombres else "Sin stock"

    def es_vendible(self, hoy=None):
        """Un lote vencido, que vence hoy o sin fecha conocida no se puede vender."""
        hoy = hoy or timezone.localdate()
        return self.fecha_vencimiento is not None and self.fecha_vencimiento > hoy

    def save(self, *args, **kwargs):
        if not self.identificador:
            while True:
                candidato = f"L-{siguiente_valor('lote'):06d}"
                if not Lote.objects.filter(identificador=candidato).exists():
                    self.identificador = candidato
                    break
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.fecha_vencimiento is not None:
            if self.fecha_vencimiento < FECHA_VENCIMIENTO_MIN or self.fecha_vencimiento > FECHA_VENCIMIENTO_MAX:
                raise ValidationError({
                    "fecha_vencimiento": (
                        f"La fecha de vencimiento debe estar entre {FECHA_VENCIMIENTO_MIN.strftime('%d/%m/%Y')} "
                        f"y {FECHA_VENCIMIENTO_MAX.strftime('%d/%m/%Y')}."
                    )
                })


class SaldoLote(models.Model):
    """Cantidad de un lote en una ubicación. Solo cambia mediante movimientos (ver servicios.py)."""

    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="saldos")
    ubicacion = models.ForeignKey(Ubicacion, on_delete=models.PROTECT, related_name="saldos")
    cantidad = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Saldo de lote"
        verbose_name_plural = "Saldos de lote"
        constraints = [
            models.UniqueConstraint(fields=["lote", "ubicacion"], name="saldo_unico_por_lote_ubicacion"),
            models.CheckConstraint(condition=models.Q(cantidad__gte=0), name="saldo_no_negativo"),
        ]

    def __str__(self):
        return f"{self.lote.identificador} @ {self.ubicacion}: {self.cantidad}"


class Movimiento(models.Model):
    """Libro de movimientos: no se edita ni se borra. Un error se corrige con otro movimiento."""

    class Tipo(models.TextChoices):
        ENTRADA = "entrada", "Entrada"
        SALIDA = "salida", "Salida"
        TRASLADO = "traslado", "Traslado"

    class Motivo(models.TextChoices):
        COMPRA = "compra", "Compra"
        AJUSTE_INVENTARIO = "ajuste_inventario", "Ajuste de inventario"
        DEVOLUCION_REINTEGRACION = "devolucion_reintegracion", "Devolución / reintegración"
        APERTURA = "apertura", "Saldo inicial"
        VENTA = "venta", "Venta"
        USO_SALON = "uso_salon", "Uso en salón"
        VENCIDO = "vencido", "Vencido"
        MERMA = "merma", "Merma"
        TALLER_MUESTRA = "taller_muestra", "Taller o muestra"
        TRASLADO_INTERNO = "traslado_interno", "Traslado entre ubicaciones"
        CORRECCION = "correccion", "Corrección de un movimiento"

    MOTIVOS_ENTRADA = (
        Motivo.COMPRA, Motivo.AJUSTE_INVENTARIO, Motivo.DEVOLUCION_REINTEGRACION, Motivo.APERTURA,
    )
    MOTIVOS_SALIDA = (
        Motivo.VENTA, Motivo.USO_SALON, Motivo.VENCIDO, Motivo.MERMA, Motivo.TALLER_MUESTRA,
        Motivo.AJUSTE_INVENTARIO,
    )

    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name="movimientos")
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="movimientos")
    cantidad = models.PositiveIntegerField()
    origen = models.ForeignKey(
        Ubicacion, on_delete=models.PROTECT, related_name="salidas_de_stock", null=True, blank=True
    )
    destino = models.ForeignKey(
        Ubicacion, on_delete=models.PROTECT, related_name="entradas_de_stock", null=True, blank=True
    )
    motivo = models.CharField(max_length=32, choices=Motivo.choices, verbose_name="Motivo")
    fecha = models.DateTimeField(default=timezone.now, editable=False)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="movimientos_registrados"
    )
    observaciones = models.CharField(max_length=300, blank=True, null=True)
    corrige_a = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="correcciones"
    )
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "Movimiento"
        verbose_name_plural = "Movimientos"
        ordering = ["-fecha", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(cantidad__gt=0), name="movimiento_cantidad_positiva"),
        ]

    def __str__(self):
        return f"{self.get_tipo_display()} #{self.pk} - {self.producto.nombre} ({self.cantidad})"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Los movimientos no se pueden modificar. Registra otro movimiento para corregir.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Los movimientos no se pueden eliminar.")


def resumen_alertas_stock():
    """Cuenta productos activos agotados o con stock bajo en las ubicaciones donde ya han tenido unidades."""
    base = Producto.objects.filter(esta_activo=True).con_stock().con_historial_ubicacion()
    cond_agotado = Q(tuvo_tienda=True, stock_venta=0) | Q(
        tuvo_peluqueria=True, stock_minimo_peluqueria__gt=0, stock_uso_interno=0
    )
    cond_bajo = Q(stock_venta__gt=0, stock_venta__lt=F("stock_minimo")) | Q(
        stock_uso_interno__gt=0, stock_uso_interno__lt=F("stock_minimo_peluqueria")
    )
    # Una sola consulta con los dos conteos (cada consulta a la base cuesta un viaje de red).
    conteo = base.aggregate(
        agotados=Count("pk", filter=cond_agotado),
        bajos=Count("pk", filter=~cond_agotado & cond_bajo),
    )
    agotados, bajos = conteo["agotados"], conteo["bajos"]
    return {"agotados": agotados, "bajos": bajos, "total": agotados + bajos}


class Parametro(models.Model):
    """Valores que la administradora puede ajustar sin tocar el código."""

    clave = models.CharField(max_length=50, unique=True)
    nombre = models.CharField(max_length=100)
    descripcion = models.CharField(max_length=250, blank=True)
    valor = models.PositiveIntegerField()

    class Meta:
        verbose_name = "Parámetro"
        verbose_name_plural = "Parámetros"
        ordering = ["clave"]

    def __str__(self):
        return f"{self.nombre}: {self.valor}"
