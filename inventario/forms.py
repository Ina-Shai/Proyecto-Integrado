import uuid
from datetime import date

from django import forms

from .models import Categoria, Lote, Marca, Movimiento, Producto, Ubicacion, UnidadMedida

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
        choices=[(m.value, m.label) for m in Movimiento.MOTIVOS_ENTRADA if m != Movimiento.Motivo.AJUSTE_INVENTARIO],
        initial=Movimiento.Motivo.COMPRA, widget=forms.Select(attrs={'class': 'form-select'}),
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
        required=False, max_length=100, label="Código del fabricante (opcional)",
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
            'nombre', 'marca', 'categoria', 'formato', 'contenido_neto', 'unidad_medida',
            'precio_venta', 'stock_minimo', 'codigo_barras', 'esta_activo',
        ]
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre del producto'}),
            'marca': forms.Select(attrs={'class': 'form-select'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'formato': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Botella, pote, sachet'}),
            'contenido_neto': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'unidad_medida': forms.Select(attrs={'class': 'form-select'}),
            'precio_venta': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'stock_minimo': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'codigo_barras': forms.TextInput(attrs={'class': 'form-control'}),
            'esta_activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['marca'].required = False
        self.fields['codigo_barras'].required = False
        self.fields['unidad_medida'].required = False
        self.fields['unidad_medida'].queryset = UnidadMedida.objects.order_by('nombre')
        # Una vez que el producto tiene movimientos, la marca no puede cambiar (el SKU ya la usa).
        if self.instance.pk and self.instance.movimientos.exists():
            self.fields['marca'].disabled = True

    def clean_codigo_barras(self):
        valor = (self.cleaned_data.get('codigo_barras') or '').strip()
        return valor or None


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
        existentes = Marca.objects.filter(nombre__iexact=nombre)
        if self.instance and self.instance.pk:
            existentes = existentes.exclude(pk=self.instance.pk)
        if existentes.exists():
            raise forms.ValidationError("Ya existe una marca con este nombre.")
        return nombre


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

        categorias_existentes = Categoria.objects.filter(nombre__iexact=nombre)
        if self.instance and self.instance.pk:
            categorias_existentes = categorias_existentes.exclude(pk=self.instance.pk)
        if categorias_existentes.exists():
            raise forms.ValidationError("Ya existe una categoría con este nombre.")

        return nombre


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
    lote = LoteChoiceField(
        required=False,
        queryset=Lote.objects.select_related("producto").order_by("identificador"),
        empty_label="Todos los lotes",
        label="Lote",
        widget=forms.Select(attrs={"class": "form-select"}),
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