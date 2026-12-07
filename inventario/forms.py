import uuid
from datetime import date

from django import forms

from .models import Categoria, Entrada, Lote, Producto, Salida

FECHA_VENCIMIENTO_MIN = date(1901, 1, 1)
FECHA_VENCIMIENTO_MAX = date(2099, 12, 31)
MAX_EXISTENCIAS_LOTE = 999999

class LotesForm(forms.ModelForm):
    class Meta:
        model = Lote
        fields = ['producto', 'ubicacion', 'identificador', 'existencias', 'fecha_vencimiento']
        widgets = {
            'producto': forms.Select(attrs={'class': 'form-select'}),
            'ubicacion': forms.Select(attrs={'class': 'form-select'}),
            'identificador': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. L-2026-001'}),
            'existencias': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'fecha_vencimiento': forms.DateInput(
                format='%Y-%m-%d',
                attrs={'class': 'form-control', 'type': 'date'},
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Producto.objects.filter(esta_activo=True).order_by('nombre')
        self.fields['producto'].required = True
        self.fields['ubicacion'].required = True
        self.fields['identificador'].required = True
        self.fields['existencias'].required = True
        self.fields['existencias'].widget.attrs.update({
            'min': 0,
            'max': MAX_EXISTENCIAS_LOTE,
        })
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

    def clean_identificador(self):
        identificador = (self.cleaned_data.get('identificador') or '').strip()
        if not identificador:
            raise forms.ValidationError("Debes ingresar un identificador de lote.")

        query = Lote.objects.filter(identificador__iexact=identificador)
        if self.instance and self.instance.pk:
            query = query.exclude(pk=self.instance.pk)

        if query.exists():
            raise forms.ValidationError("Ya existe un lote registrado con este identificador.")

        return identificador

    def clean_existencias(self):
        existencias = self.cleaned_data.get('existencias')
        if existencias is not None and existencias > MAX_EXISTENCIAS_LOTE:
            raise forms.ValidationError(
                f"Ingresa una cantidad de existencias menor o igual a {MAX_EXISTENCIAS_LOTE}."
            )
        return existencias

class ProductoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = ['codigo', 'nombre', 'categoria', 'unidad_medida', 'esta_activo']
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. PROD-001'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre del producto'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'unidad_medida': forms.Select(attrs={'class': 'form-select'}),
            'esta_activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_codigo(self):
        codigo = (self.cleaned_data.get('codigo') or '').strip()
        if not codigo:
            raise forms.ValidationError("Debes ingresar un código de producto.")

        query = Producto.objects.filter(codigo__iexact=codigo)

        if self.instance and self.instance.pk:
            query = query.exclude(pk=self.instance.pk)

        if query.exists():
            raise forms.ValidationError("Ya existe un producto registrado con este código.")

        return codigo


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


class EntradaForm(forms.ModelForm):
    submission_key = forms.UUIDField(
        widget=forms.HiddenInput,
        initial=uuid.uuid4,
    )
    motivo = forms.ChoiceField(
        choices=[("", "Selecciona un motivo..."), *Entrada.Motivo.choices],
        widget=forms.Select(attrs={"class": "form-select", "id": "id_motivo_entrada"}),
    )

    class Meta:
        model = Entrada
        fields = ["producto", "lote", "cantidad", "motivo"]
        widgets = {
            "producto": forms.Select(attrs={"class": "form-select", "id": "id_producto"}),
            "lote": forms.Select(attrs={"class": "form-select", "id": "id_lote"}),
            "cantidad": forms.NumberInput(
                attrs={"class": "form-control", "id": "id_cantidad", "min": 1}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["producto"].queryset = Producto.objects.filter(
            esta_activo=True
        ).order_by("nombre")
        self.fields["lote"].queryset = Lote.objects.select_related("producto").order_by(
            "producto__nombre", "identificador"
        )
        self.fields["producto"].required = True
        self.fields["lote"].required = True
        self.fields["cantidad"].required = True


class SalidaForm(forms.ModelForm):
    submission_key = forms.UUIDField(
        widget=forms.HiddenInput,
        initial=uuid.uuid4,
    )
    motivo = forms.ChoiceField(
        choices=[("", "Selecciona un motivo..."), *Salida.Motivo.choices],
        widget=forms.Select(attrs={"class": "form-select", "id": "id_motivo_salida"}),
    )

    class Meta:
        model = Salida
        fields = ["producto", "lote", "cantidad", "motivo", "observaciones"]
        widgets = {
            'producto': forms.Select(attrs={'class': 'form-select', 'id': 'id_producto'}),
            'lote': forms.Select(attrs={'class': 'form-select', 'id': 'id_lote'}),
            'cantidad': forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_cantidad', 'min': 1}),
            'observaciones': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'id': 'id_observaciones',
                    'maxlength': 300,
                    'placeholder': 'Ej. Venta en salón, consumo interno... (máx. 300)',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Producto.objects.filter(esta_activo=True).order_by('nombre')
        self.fields['lote'].queryset = Lote.objects.select_related('producto').order_by('producto__nombre', 'identificador')
        self.fields['producto'].required = True
        self.fields['lote'].required = True
        self.fields['cantidad'].required = True

    def clean_cantidad(self):
        cantidad = self.cleaned_data.get('cantidad')
        if cantidad is None or cantidad <= 0:
            raise forms.ValidationError("La cantidad a retirar debe ser mayor que cero.")
        return cantidad

    def clean(self):
        cleaned_data = super().clean()
        producto = cleaned_data.get('producto')
        lote = cleaned_data.get('lote')
        cantidad = cleaned_data.get('cantidad')

        if producto and lote and lote.producto_id != producto.pk:
            self.add_error('lote', "El lote seleccionado no pertenece al producto elegido.")

        if lote and cantidad is not None and cantidad > lote.existencias:
            self.add_error('cantidad', f"Stock insuficiente en el lote (disponibles: {lote.existencias}).")

        if producto and cantidad is not None and cantidad > producto.stock:
            self.add_error('cantidad', f"Stock insuficiente del producto (disponibles: {producto.stock}).")

        return cleaned_data


class LoteChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.identificador} - {obj.producto.nombre}"


class MovimientoHistorialForm(forms.Form):
    TIPO_CHOICES = (
        ("", "Todos los movimientos"),
        ("entrada", "Entrada"),
        ("salida", "Salida"),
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