import uuid
from datetime import date

from django import forms
from django.utils.safestring import mark_safe

from django.core.validators import MinValueValidator

from .contenido import clave_contenido, contenidos_compatibles, clave_nombre_producto, normalizar_contenido, obtener_unidad
from .models import (
    Categoria, Lote, Marca, Movimiento, Producto, Ubicacion, UnidadMedida, normalizar_nombre,
)

FECHA_VENCIMIENTO_MIN = date(1901, 1, 1)
FECHA_VENCIMIENTO_MAX = date(2099, 12, 31)
MAX_EXISTENCIAS_LOTE = 999999


class LoteNuevoForm(forms.Form):
    """Alta de mercadería recibida: crea el lote y su entrada en una sola operación."""

    submission_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.none(), widget=forms.Select(attrs={'class': 'form-select'})
    )
    destino = forms.ModelChoiceField(
        queryset=Ubicacion.objects.none(), label="Ubicación de destino",
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    cantidad = forms.IntegerField(
        min_value=1, max_value=MAX_EXISTENCIAS_LOTE, label="Cantidad recibida",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': MAX_EXISTENCIAS_LOTE}),
    )
    motivo = forms.ChoiceField(
        choices=[(m.value, m.label) for m in Movimiento.MOTIVOS_ENTRADA
                 if m not in (Movimiento.Motivo.AJUSTE_INVENTARIO, Movimiento.Motivo.DEVOLUCION_REINTEGRACION)],
        initial=Movimiento.Motivo.COMPRA, widget=forms.Select(attrs={'class': 'form-select'}),
        label="Motivo de la entrada",
        help_text=mark_safe(
            "<strong>Compra:</strong> mercadería nueva que llegó de un proveedor.<br>"
            "<strong>Saldo inicial:</strong> lo que ya tenías antes de usar el sistema."
        ),
    )
    fecha_vencimiento = forms.DateField(
        required=False, label="Vencimiento (si se conoce)",
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={
                'class': 'form-control', 'type': 'date',
                'min': FECHA_VENCIMIENTO_MIN.isoformat(), 'max': FECHA_VENCIMIENTO_MAX.isoformat(),
            },
        ),
    )
    codigo_fabricante = forms.CharField(
        required=False, max_length=100, label="Código del fabricante (recomendado)",
        help_text="Escríbelo tal como aparece en el envase. Así el sistema reconoce si esta mercadería es del mismo lote y se puede ubicar un producto ante un retiro.",
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tal como aparece en el envase'}),
    )
    costo_unitario = forms.DecimalField(
        required=False, min_value=0, max_digits=12, decimal_places=2, label="Costo unitario (opcional)",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Producto.objects.filter(esta_activo=True).order_by('nombre')
        self.fields['destino'].queryset = Ubicacion.objects.filter(activa=True).select_related('sede')
        self.fields['producto'].empty_label = "Selecciona un producto"
        self.fields['destino'].empty_label = "Selecciona la ubicación"

    def clean_fecha_vencimiento(self):
        fecha = self.cleaned_data.get('fecha_vencimiento')
        if fecha is not None and (fecha < FECHA_VENCIMIENTO_MIN or fecha > FECHA_VENCIMIENTO_MAX):
            raise forms.ValidationError(
                f"Ingresa una fecha de vencimiento entre {FECHA_VENCIMIENTO_MIN.strftime('%d/%m/%Y')} "
                f"y {FECHA_VENCIMIENTO_MAX.strftime('%d/%m/%Y')}."
            )
        return fecha


class LotesForm(forms.ModelForm):
    """Edición de datos del lote. Las cantidades no se editan aquí: cambian solo con movimientos."""

    class Meta:
        model = Lote
        fields = ['codigo_fabricante', 'fecha_vencimiento', 'costo_unitario']
        widgets = {
            'codigo_fabricante': forms.TextInput(attrs={'class': 'form-control'}),
            'costo_unitario': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'fecha_vencimiento': forms.DateInput(
                format='%Y-%m-%d',
                attrs={'class': 'form-control', 'type': 'date'},
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fecha_vencimiento'].required = False
        self.fields['fecha_vencimiento'].widget.attrs.update({
            'min': FECHA_VENCIMIENTO_MIN.isoformat(),
            'max': FECHA_VENCIMIENTO_MAX.isoformat(),
        })

    def clean_fecha_vencimiento(self):
        fecha = self.cleaned_data.get('fecha_vencimiento')
        if fecha is None:
            return fecha
        if fecha < FECHA_VENCIMIENTO_MIN or fecha > FECHA_VENCIMIENTO_MAX:
            raise forms.ValidationError(
                f"Ingresa una fecha de vencimiento entre {FECHA_VENCIMIENTO_MIN.strftime('%d/%m/%Y')} "
                f"y {FECHA_VENCIMIENTO_MAX.strftime('%d/%m/%Y')}."
            )
        return fecha


class ProductoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = [
            'nombre', 'marca', 'categoria', 'subcategoria', 'formato', 'contenido_neto', 'unidad_medida',
            'precio_venta', 'stock_minimo', 'stock_minimo_peluqueria', 'codigo_barras',
            'descripcion', 'beneficios', 'modo_uso', 'composicion', 'ideal_para', 'caracteristicas', 'esta_activo',
        ]
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre del producto'}),
            'marca': forms.Select(attrs={'class': 'form-select'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'subcategoria': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Opcional. Ej. Hidratación', 'list': 'lista-subcategorias', 'maxlength': 80}),
            'formato': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Botella, pote, sachet'}),
            'contenido_neto': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'unidad_medida': forms.Select(attrs={'class': 'form-select'}),
            'precio_venta': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'stock_minimo': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'stock_minimo_peluqueria': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'codigo_barras': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'beneficios': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'modo_uso': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'composicion': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'ideal_para': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'caracteristicas': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Vegano, libre de parabenos…'}),
            'esta_activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    imagen = forms.FileField(
        required=False, label="Imagen del producto (opcional)",
        widget=forms.ClearableFileInput(attrs={'accept': 'image/jpeg,image/png,image/webp'}),
        help_text="JPG, PNG o WebP de hasta 5 MB. Se reduce automáticamente.",
    )
    quitar_imagen = forms.BooleanField(required=False, label="Quitar la imagen actual")

    # Stock inicial opcional: solo al crear. Genera el primer lote y su entrada.
    stock_inicial = forms.IntegerField(
        required=False, min_value=1, max_value=MAX_EXISTENCIAS_LOTE, label="Cantidad inicial (opcional)",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'placeholder': 'Unidades que ya tienes'}),
    )
    ubicacion_inicial = forms.ModelChoiceField(
        queryset=Ubicacion.objects.none(), required=False, label="Ubicación del stock inicial",
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    vencimiento_inicial = forms.DateField(
        required=False, label="Vencimiento del lote (si se conoce)",
        widget=forms.DateInput(format='%Y-%m-%d', attrs={
            'class': 'form-control', 'type': 'date',
            'min': FECHA_VENCIMIENTO_MIN.isoformat(), 'max': FECHA_VENCIMIENTO_MAX.isoformat()}),
    )
    codigo_fabricante_inicial = forms.CharField(
        required=False, max_length=100, label="Código del fabricante del lote (opcional)",
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    field_order = [
        'nombre', 'marca', 'categoria', 'subcategoria', 'formato', 'contenido_neto', 'unidad_medida', 'precio_venta',
        'stock_minimo', 'stock_minimo_peluqueria', 'codigo_barras', 'imagen', 'quitar_imagen', 'descripcion',
        'beneficios', 'modo_uso', 'composicion', 'ideal_para', 'caracteristicas', 'esta_activo',
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not (self.instance.pk and self.instance.tiene_imagen):
            del self.fields['quitar_imagen']
        for nombre_campo in ('contenido_neto', 'precio_venta', 'stock_minimo', 'stock_minimo_peluqueria'):
            self.fields[nombre_campo].validators.append(MinValueValidator(0))
        self.fields['ubicacion_inicial'].queryset = Ubicacion.objects.filter(activa=True).select_related('sede')
        self.fields['ubicacion_inicial'].empty_label = "Selecciona la ubicación"
        if self.instance.pk:
            for nombre_campo in ('stock_inicial', 'ubicacion_inicial', 'vencimiento_inicial', 'codigo_fabricante_inicial'):
                del self.fields[nombre_campo]
        self.subcategorias_existentes = list(
            Producto.objects.exclude(subcategoria='').order_by('subcategoria')
            .values_list('subcategoria', flat=True).distinct()
        )
        self.fields['marca'].empty_label = "Selecciona una marca (opcional)"
        self.fields['categoria'].empty_label = "Selecciona una categoría"
        self.fields['unidad_medida'].empty_label = "Selecciona la unidad"
        self.fields['marca'].required = False
        self.fields['stock_minimo_peluqueria'].required = False
        self.fields['stock_minimo'].help_text = "Avisar cuando queden menos de estas unidades en tienda."
        self.fields['stock_minimo_peluqueria'].help_text = "Avisar cuando queden menos en peluquería (0 = no avisar)."
        self.fields['codigo_barras'].required = False
        self.fields['unidad_medida'].required = False
        self.fields['unidad_medida'].queryset = UnidadMedida.objects.order_by('nombre')
        # Una vez que el producto tiene movimientos, la marca no puede cambiar (el SKU ya la usa).
        if self.instance.pk and self.instance.movimientos.exists():
            self.fields['marca'].disabled = True

    def clean_codigo_barras(self):
        valor = (self.cleaned_data.get('codigo_barras') or '').strip()
        return valor or None

    def clean_nombre(self):
        return " ".join((self.cleaned_data.get('nombre') or '').split()).upper()

    def clean_subcategoria(self):
        return " ".join((self.cleaned_data.get('subcategoria') or '').split()).upper()

    def clean_formato(self):
        return " ".join((self.cleaned_data.get('formato') or '').split()).upper()

    def clean_imagen(self):
        archivo = self.cleaned_data.get('imagen')
        self._imagen_nueva = None
        if not archivo:
            return archivo
        if archivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("La imagen supera los 5 MB.")
        from io import BytesIO

        from PIL import Image, UnidentifiedImageError

        try:
            imagen = Image.open(archivo)
            if imagen.format not in ('JPEG', 'PNG', 'WEBP'):
                raise forms.ValidationError("Usa una imagen JPG, PNG o WebP.")
            imagen.load()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise forms.ValidationError("No se pudo leer la imagen. Prueba con otro archivo JPG, PNG o WebP.")
        imagen = imagen.convert('RGBA' if imagen.mode in ('RGBA', 'LA', 'P') else 'RGB')
        imagen.thumbnail((900, 900))
        salida = BytesIO()
        imagen.save(salida, format='WEBP', quality=82)
        self._imagen_nueva = salida.getvalue()
        return archivo

    def save(self, commit=True):
        producto = super().save(commit=False)
        if getattr(self, '_imagen_nueva', None):
            producto.imagen_datos = self._imagen_nueva
            producto.imagen_tipo = 'image/webp'
            producto.tiene_imagen = True
        elif self.cleaned_data.get('quitar_imagen'):
            producto.imagen_datos = None
            producto.imagen_tipo = ''
            producto.tiene_imagen = False
        if commit:
            producto.save()
        return producto

    def clean_stock_minimo_peluqueria(self):
        return self.cleaned_data.get('stock_minimo_peluqueria') or 0

    def clean_vencimiento_inicial(self):
        fecha = self.cleaned_data.get('vencimiento_inicial')
        if fecha is not None and (fecha < FECHA_VENCIMIENTO_MIN or fecha > FECHA_VENCIMIENTO_MAX):
            raise forms.ValidationError("Ingresa una fecha de vencimiento entre 01/01/1901 y 31/12/2099.")
        return fecha

    def clean(self):
        datos = super().clean()
        # 1000 g se guarda como 1 kg; 0,5 l como 500 ml.
        contenido, unidad = datos.get('contenido_neto'), datos.get('unidad_medida')
        if contenido is not None and unidad is None:
            self.add_error('unidad_medida', "Indica la unidad del contenido (g, kg, ml, l…).")
        elif contenido is not None:
            nuevo_valor, nuevo_simbolo = normalizar_contenido(contenido, unidad.simbolo)
            if nuevo_simbolo.lower() != unidad.simbolo.lower() or nuevo_valor != contenido:
                datos['contenido_neto'] = nuevo_valor
                datos['unidad_medida'] = obtener_unidad(nuevo_simbolo)
        nombre = datos.get('nombre')
        if nombre:
            # Mismo nombre + marca + contenido = mismo producto, aunque cambien mayúsculas, tildes,
            # unidades equivalentes (1000 g = 1 kg) o el contenido escrito dentro del nombre.
            unidad_nueva = datos.get('unidad_medida')
            nombre_clave = clave_nombre_producto(nombre)
            contenido_clave = clave_contenido(datos.get('contenido_neto'), unidad_nueva.simbolo if unidad_nueva else '')
            candidatos = Producto.objects.filter(marca=datos.get('marca')).select_related('unidad_medida')
            if self.instance.pk:
                candidatos = candidatos.exclude(pk=self.instance.pk)
            for otro in candidatos:
                if clave_nombre_producto(otro.nombre) == nombre_clave and contenidos_compatibles(
                    contenido_clave,
                    clave_contenido(otro.contenido_neto, otro.unidad_medida.simbolo if otro.unidad_medida else ''),
                ):
                    self.add_error('nombre', f"Ya existe este producto ({otro.codigo} · {otro.nombre}). Revisa el listado antes de crearlo de nuevo.")
                    break
        if datos.get('stock_inicial') and not datos.get('ubicacion_inicial'):
            self.add_error('ubicacion_inicial', "Indica dónde está guardado el stock inicial.")
        return datos


class MarcaForm(forms.ModelForm):
    class Meta:
        model = Marca
        fields = ['nombre']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre de la marca', 'maxlength': 100}),
        }

    def clean_nombre(self):
        nombre = (self.cleaned_data.get('nombre') or '').strip()
        if not nombre:
            raise forms.ValidationError("Debes ingresar un nombre para la marca.")
        existentes = Marca.objects.all()
        if self.instance and self.instance.pk:
            existentes = existentes.exclude(pk=self.instance.pk)
        clave = normalizar_nombre(nombre)
        if any(normalizar_nombre(n) == clave for n in existentes.values_list('nombre', flat=True)):
            raise forms.ValidationError("Ya existe una marca con este nombre (aunque cambien mayúsculas, tildes o símbolos).")
        return " ".join(nombre.split()).upper()


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre']
        widgets = {
            'nombre': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'Nombre de la categoría',
                    'maxlength': 100,
                }
            ),
        }

    def clean_nombre(self):
        nombre = (self.cleaned_data.get('nombre') or '').strip()
        if not nombre:
            raise forms.ValidationError("Debes ingresar un nombre para la categoría.")

        categorias_existentes = Categoria.objects.all()
        if self.instance and self.instance.pk:
            categorias_existentes = categorias_existentes.exclude(pk=self.instance.pk)
        clave = normalizar_nombre(nombre)
        if any(normalizar_nombre(n) == clave for n in categorias_existentes.values_list('nombre', flat=True)):
            raise forms.ValidationError("Ya existe una categoría con este nombre (aunque cambien mayúsculas, tildes o símbolos).")

        return " ".join(nombre.split()).upper()


class MovimientoForm(forms.Form):
    """Entrada, salida o traslado sobre un lote existente."""

    TIPOS = [("entrada", "Entrada (+)"), ("salida", "Salida (-)"), ("traslado", "Traslado")]

    submission_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    tipo = forms.ChoiceField(choices=TIPOS)
    producto = forms.ModelChoiceField(queryset=Producto.objects.none())
    lote = forms.ModelChoiceField(queryset=Lote.objects.none())
    cantidad = forms.IntegerField(min_value=1, max_value=MAX_EXISTENCIAS_LOTE)
    motivo = forms.ChoiceField(choices=[("", "Selecciona un motivo..."), *Movimiento.Motivo.choices])
    origen = forms.ModelChoiceField(queryset=Ubicacion.objects.none(), required=False)
    destino = forms.ModelChoiceField(queryset=Ubicacion.objects.none(), required=False)
    observaciones = forms.CharField(required=False, max_length=300)
    confirma_envase_sellado = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Producto.objects.filter(esta_activo=True).order_by('nombre')
        self.fields['lote'].queryset = Lote.objects.select_related('producto').order_by('producto__nombre', 'identificador')
        ubicaciones = Ubicacion.objects.filter(activa=True).select_related('sede')
        self.fields['origen'].queryset = ubicaciones
        self.fields['destino'].queryset = ubicaciones

    def clean_cantidad(self):
        cantidad = self.cleaned_data.get('cantidad')
        if cantidad is None or cantidad <= 0:
            raise forms.ValidationError("La cantidad debe ser mayor que cero.")
        return cantidad

    def clean(self):
        datos = super().clean()
        producto, lote = datos.get('producto'), datos.get('lote')
        if producto and lote and lote.producto_id != producto.pk:
            self.add_error('lote', "El lote seleccionado no pertenece al producto elegido.")
        return datos


class LoteChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.identificador} - {obj.producto.nombre}"


class MovimientoHistorialForm(forms.Form):
    TIPO_CHOICES = (
        ("", "Todos los movimientos"),
        ("entrada", "Entrada"),
        ("salida", "Salida"),
        ("traslado", "Traslado"),
    )

    fecha_desde = forms.DateField(
        required=False,
        label="Desde",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    fecha_hasta = forms.DateField(
        required=False,
        label="Hasta",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    tipo = forms.ChoiceField(
        required=False,
        choices=TIPO_CHOICES,
        label="Tipo de movimiento",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    producto = forms.ModelChoiceField(
        required=False,
        queryset=Producto.objects.order_by("nombre"),
        empty_label="Todos los productos",
        label="Producto",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    categoria = forms.ModelChoiceField(
        required=False,
        queryset=Categoria.objects.order_by("nombre"),
        empty_label="Todas las categorías",
        label="Categoría",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    # Texto libre en lugar de una lista con todos los lotes: con miles de lotes la lista hacía lenta la pantalla.
    lote = forms.CharField(
        required=False,
        max_length=40,
        label="Lote",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "N.º de lote o código del fabricante"}),
    )
    buscar = forms.CharField(
        required=False,
        label="Buscar",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Producto, código, lote o responsable",
            }
        ),
    )

    def clean(self):
        cleaned_data = super().clean()
        fecha_desde = cleaned_data.get("fecha_desde")
        fecha_hasta = cleaned_data.get("fecha_hasta")
        if fecha_desde and fecha_hasta and fecha_desde > fecha_hasta:
            self.add_error("fecha_hasta", "La fecha Hasta debe ser igual o posterior a Desde.")
        return cleaned_data

class ParametrosAlertasForm(forms.Form):
    """Días de los tres avisos de vencimiento. Deben ir de menor a mayor."""

    dias_alerta_1 = forms.IntegerField(
        min_value=1, max_value=730, label="Aviso 1 · urgente (días antes de vencer)",
        help_text="Se avisa cuando faltan estos días o menos.",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 730}),
    )
    dias_alerta_2 = forms.IntegerField(
        min_value=1, max_value=730, label="Aviso 2 · intermedio (días antes de vencer)",
        help_text="Segundo aviso, más temprano que el urgente.",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 730}),
    )
    dias_alerta_3 = forms.IntegerField(
        min_value=1, max_value=730, label="Aviso 3 · temprano (días antes de vencer)",
        help_text="Primer aviso en el tiempo. Con más días de anticipación, el lote se considera vigente.",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 730}),
    )

    def clean(self):
        datos = super().clean()
        a, b, c = (datos.get(k) for k in ('dias_alerta_1', 'dias_alerta_2', 'dias_alerta_3'))
        if None not in (a, b, c) and not (a < b < c):
            raise forms.ValidationError("Los plazos deben ir de menor a mayor: el aviso 1 (urgente) debe ser menor que el 2, y este menor que el 3.")
        return datos
