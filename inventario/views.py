import csv
from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Case, CharField, F, Q, Sum, Value, When
from django.http import HttpResponseBadRequest, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import ListView, CreateView, UpdateView, View
from .forms import (
    CategoriaForm,
    EntradaForm,
    MovimientoHistorialForm,
    ProductoForm,
    SalidaForm,
    LotesForm,
)
from .models import Categoria, Entrada, Lote, Producto, Salida
from .servicios_vencimientos import clasificar_vencimiento

# 0. Panel Principal / Inicio
def inicio_view(request):
    productos_activos = Producto.objects.filter(esta_activo=True).count()
    stock_total = (
        Producto.objects.filter(esta_activo=True).aggregate(total=Sum("stock"))["total"] or 0
    )

    hoy = timezone.localdate()
    limite_alerta = hoy + timedelta(days=30)

    # Contamos alertas activas (lotes vencidos, vencen hoy o próximos hasta 30 días con existencias)
    cantidad_alertas = Lote.objects.filter(
        fecha_vencimiento__isnull=False,
        fecha_vencimiento__lte=limite_alerta,
        existencias__gt=0,
    ).count()

    # Lotes para "Vencimientos a la vista": próximos a vencer (con stock > 0) o vencidos
    lotes_candidatos = (
        Lote.objects.select_related("producto")
        .filter(fecha_vencimiento__isnull=False)
        .order_by("fecha_vencimiento", "identificador")
    )

    vencimientos_a_la_vista = []
    for lote in lotes_candidatos:
        info = clasificar_vencimiento(lote.fecha_vencimiento, hoy)
        estado_str = info["estado"]

        if estado_str == "Vencido":
            etiqueta_badge = "Vencido"
            badge_tipo = "vencido"
        elif estado_str == "Vence hoy":
            etiqueta_badge = "Vence hoy"
            badge_tipo = "hoy"
        elif estado_str.startswith("Por vencer") and lote.existencias > 0:
            etiqueta_badge = "Por vencer"
            badge_tipo = "por_vencer"
        else:
            continue

        lote.etiqueta_badge = etiqueta_badge
        lote.badge_tipo = badge_tipo
        vencimientos_a_la_vista.append(lote)

    vencimientos_a_la_vista = vencimientos_a_la_vista[:6]

    return render(
        request,
        "inicio.html",
        {
            "productos_activos": productos_activos,
            "stock_total": stock_total,
            "cantidad_alertas": cantidad_alertas,
            "vencimientos_a_la_vista": vencimientos_a_la_vista,
        },
    )


# 1. Listado de Productos
class ProductoListView(PermissionRequiredMixin, ListView):
    model = Producto
    permission_required = "inventario.view_producto"
    raise_exception = True
    template_name = 'inventario/producto_list.html'
    context_object_name = 'productos'
    paginate_by = 10

    def get_queryset(self):
        queryset = (
            Producto.objects.all()
            .select_related('categoria', 'unidad_medida')
            .order_by('nombre')
        )

        query = self.request.GET.get('q', '').strip()
        categoria_id = self.request.GET.get('categoria', '').strip()
        estado_stock = self.request.GET.get('estado', '').strip()
        activo = self.request.GET.get('activo', '').strip()

        if query:
            queryset = queryset.filter(
                Q(nombre__icontains=query)
                | Q(codigo__icontains=query)
                | Q(categoria__nombre__icontains=query)
            )

        if categoria_id:
            queryset = queryset.filter(categoria_id=categoria_id)

        estados_validos = {choice[0] for choice in Producto.Estado.choices}
        if estado_stock in estados_validos:
            queryset = queryset.filter(estado=estado_stock)

        if activo == '1':
            queryset = queryset.filter(esta_activo=True)
        elif activo == '0':
            queryset = queryset.filter(esta_activo=False)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get('q', '').strip()
        categoria_id = self.request.GET.get('categoria', '').strip()
        estado_stock = self.request.GET.get('estado', '').strip()
        activo = self.request.GET.get('activo', '').strip()

        parametros = self.request.GET.copy()
        parametros.pop('page', None)

        context.update({
            'query': query,
            'categoria_id': categoria_id,
            'estado_filtro': estado_stock,
            'activo_filtro': activo,
            'categorias': Categoria.objects.order_by('nombre'),
            'estados_stock': Producto.Estado.choices,
            'filtros_query': parametros.urlencode(),
            'tiene_filtros': any([query, categoria_id, estado_stock, activo]),
            'puede_crear_categoria': self.request.user.has_perm('inventario.add_categoria'),
        })
        return context


class CategoriaCreateView(PermissionRequiredMixin, CreateView):
    permission_required = "inventario.add_categoria"
    raise_exception = True
    form_class = CategoriaForm
    template_name = 'inventario/categoria_form.html'

    def get_return_url(self):
        return_url = self.request.POST.get('next') or self.request.GET.get('next')
        if return_url and url_has_allowed_host_and_scheme(
            return_url,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return return_url
        return reverse_lazy('producto_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['next_url'] = self.get_return_url()
        return context

    def get_success_url(self):
        return self.get_return_url()

    def form_valid(self, form):
        try:
            self.object = form.save()
        except IntegrityError:
            form.add_error('nombre', "Ya existe una categoría con este nombre.")
            return self.form_invalid(form)

        messages.success(self.request, "Categoría creada exitosamente.")
        return redirect(self.get_success_url())

    def form_invalid(self, form):
        messages.error(
            self.request,
            "No se pudo crear la categoría. Revisa los errores indicados.",
        )
        return super().form_invalid(form)


# 2. Registro de Productos
class ProductoCreateView(PermissionRequiredMixin, CreateView):
    model = Producto
    permission_required = "inventario.add_producto"
    raise_exception = True
    form_class = ProductoForm
    template_name = 'inventario/producto_form.html'
    success_url = reverse_lazy('producto_list')

    def form_valid(self, form):
        messages.success(self.request, "Producto registrado exitosamente.")
        return super().form_valid(form)

# 2.1 Registro de Lotes
class LotesCreateView(PermissionRequiredMixin, CreateView):
    model = Lote
    permission_required = "inventario.add_lote"
    raise_exception = True
    form_class = LotesForm
    template_name = 'inventario/formulario_lote.html'
    success_url = reverse_lazy('lotes')

    def form_valid(self, form):
        messages.success(self.request, "Lote registrado exitosamente.")
        return super().form_valid(form)

class LotesUpdateView(PermissionRequiredMixin, UpdateView):
    model = Lote
    permission_required = "inventario.change_lote"
    raise_exception = True
    form_class = LotesForm
    template_name = 'inventario/formulario_lote.html'
    success_url = reverse_lazy('lotes')

    def form_valid(self, form):
        messages.success(self.request, "Lote actualizado exitosamente.")
        return super().form_valid(form)

# 3. Edición de Productos
class ProductoUpdateView(PermissionRequiredMixin, UpdateView):
    model = Producto
    permission_required = "inventario.change_producto"
    raise_exception = True
    form_class = ProductoForm
    template_name = 'inventario/producto_form.html'
    success_url = reverse_lazy('producto_list')

    def form_valid(self, form):
        messages.success(self.request, "Producto actualizado exitosamente.")
        return super().form_valid(form)


# 4. Desactivación de Producto
class ProductoDesactivarView(PermissionRequiredMixin, View):
    permission_required = "inventario.change_producto"
    raise_exception = True
    def post(self, request, pk, *args, **kwargs):
        producto = get_object_or_404(Producto, pk=pk)
        producto.esta_activo = not producto.esta_activo
        producto.save()

        if producto.esta_activo:
            messages.success(request, f"El producto {producto.nombre} ha sido activado.")
        else:
            messages.error(request, f"El producto {producto.nombre} ha sido desactivado.")

        return redirect('producto_list')

# 4.5. Inventario (Tienda y Peluquería)
@permission_required("inventario.view_producto", raise_exception=True)
def inventario_view(request):
    query = request.GET.get("q", "").strip()
    categoria_id = request.GET.get("categoria", "").strip()

    base_qs = (
        Producto.objects.filter(esta_activo=True)
        .select_related("categoria", "unidad_medida")
        .prefetch_related("lotes")
        .order_by("nombre")
    )

    if query:
        base_qs = base_qs.filter(
            Q(nombre__icontains=query)
            | Q(codigo__icontains=query)
            | Q(categoria__nombre__icontains=query)
            | Q(lotes__identificador__icontains=query)
        )

    if categoria_id:
        base_qs = base_qs.filter(categoria_id=categoria_id)

    productos_tienda = list(base_qs.filter(lotes__ubicacion=Lote.Ubicacion.TIENDA).distinct())
    productos_peluqueria = list(base_qs.filter(lotes__ubicacion=Lote.Ubicacion.PELUQUERIA).distinct())
    productos_general = list(base_qs)

    for prod in productos_tienda:
        prod.stock_tienda = sum(
            lote.existencias for lote in prod.lotes.all() if lote.ubicacion == Lote.Ubicacion.TIENDA
        )

    for prod in productos_peluqueria:
        prod.stock_peluqueria = sum(
            lote.existencias for lote in prod.lotes.all() if lote.ubicacion == Lote.Ubicacion.PELUQUERIA
        )

    hoy = timezone.localdate()
    limite_alerta = hoy + timedelta(days=30)

    productos_registrados = Producto.objects.count()
    unidades_disponibles = Lote.objects.aggregate(total=Sum("existencias"))["total"] or 0
    lotes_atencion = Lote.objects.filter(
        fecha_vencimiento__isnull=False,
        fecha_vencimiento__lte=limite_alerta,
        existencias__gt=0,
    ).count()
    movimientos_registrados = Entrada.objects.count() + Salida.objects.count()

    resumen_general = {
        "productos_registrados": productos_registrados,
        "unidades_disponibles": unidades_disponibles,
        "lotes_atencion": lotes_atencion,
        "movimientos_registrados": movimientos_registrados,
    }

    categorias = Categoria.objects.order_by("nombre")

    return render(
        request,
        "inventario.html",
        {
            "productos_tienda": productos_tienda,
            "productos_peluqueria": productos_peluqueria,
            "productos_general": productos_general,
            "categorias": categorias,
            "query": query,
            "categoria_id": categoria_id,
            "resumen_general": resumen_general,
        },
    )

# 5. Gestión de Lotes
@permission_required("inventario.view_lote", raise_exception=True)
def lotes_view(request):
    hoy = timezone.localdate()
    limite_alerta = hoy + timedelta(days=30)
    query = request.GET.get("q", "").strip()
    estado_filtro = request.GET.get("estado", "").strip()

    lotes_qs = Lote.objects.select_related("producto").order_by("fecha_vencimiento", "identificador")
    if query:
        lotes_qs = lotes_qs.filter(
            Q(identificador__icontains=query)
            | Q(producto__nombre__icontains=query)
        )

    def obtener_estado_lote(lote):
        if lote.fecha_vencimiento and lote.fecha_vencimiento < hoy:
            return "vencido"
        
        if not lote.fecha_vencimiento:
            return "sin_vencimiento"
        return "vigente"

    estados_validos = {"vencido", "sin_vencimiento", "vigente"}
    if estado_filtro in estados_validos:
        lotes = [lote for lote in lotes_qs if obtener_estado_lote(lote) == estado_filtro]
    else:
        estado_filtro = ""
        lotes = list(lotes_qs)

    return render(
        request,
        "lotes.html",
        {
            "lotes": lotes,
            "hoy": hoy,
            "limite_alerta": limite_alerta,
            "query": query,
            "estado_filtro": estado_filtro,
            "tiene_filtros": bool(query or estado_filtro),
        },
    )

# 7. Alertas de Lotes
@permission_required("inventario.view_lote", raise_exception=True)
def alertas_view(request):
    hoy = timezone.localdate()
    limite_alerta = hoy + timedelta(days=150)

    query = request.GET.get("q", "").strip()
    estado_filtro = request.GET.get("estado", "").strip()

    lotes_qs = (
        Lote.objects.select_related("producto", "producto__categoria")
        .order_by("fecha_vencimiento", "identificador")
    )

    if query:
        lotes_qs = lotes_qs.filter(
            Q(identificador__icontains=query)
            | Q(producto__nombre__icontains=query)
            | Q(producto__codigo__icontains=query)
        )

    mapa_tipo = {
        "Vencido": "vencido",
        "Vence hoy": "hoy",
        "Por vencer · dentro de 3 meses": "tres_meses",
        "Por vencer · entre 3 y 5 meses": "cinco_meses",
        "Vigente · después de 5 meses": "vigente",
        "Sin fecha de vencimiento": "sin_fecha",
    }

    lotes_alerta = []
    vencidos_count = 0
    vence_hoy_count = 0
    por_vencer_count = 0
    sin_fecha_count = 0

    for lote in lotes_qs:
        resultado = clasificar_vencimiento(lote.fecha_vencimiento, hoy)
        dias_restantes = resultado["dias_restantes"]
        tipo = mapa_tipo.get(resultado["estado"], "vigente")

        lote.dias_restantes = dias_restantes
        lote.dias_vencido = abs(dias_restantes) if dias_restantes is not None else 0
        lote.alerta_tipo = tipo
        lote.estado_etiqueta = resultado["estado"]

        if tipo == "vencido":
            vencidos_count += 1
        elif tipo == "hoy":
            vence_hoy_count += 1
        elif tipo in ("tres_meses", "cinco_meses") and lote.existencias > 0:
            por_vencer_count += 1
        elif tipo == "sin_fecha":
            sin_fecha_count += 1

        if estado_filtro:
            if estado_filtro == "por_vencer":
                if tipo in ("tres_meses", "cinco_meses"):
                    lotes_alerta.append(lote)
            elif estado_filtro == tipo:
                lotes_alerta.append(lote)
        else:
            if tipo in ("vencido", "hoy", "tres_meses", "cinco_meses", "vigente"):
                lotes_alerta.append(lote)

    resumen = {
        "vencidos": vencidos_count,
        "vence_hoy": vence_hoy_count,
        "proximos": por_vencer_count,
        "sin_fecha": sin_fecha_count,
    }

    return render(
        request,
        "alertas.html",
        {
            "lotes": lotes_alerta,
            "hoy": hoy,
            "limite_alerta": limite_alerta,
            "query": query,
            "estado_filtro": estado_filtro,
            "resumen": resumen,
        },
    )


# 6. Registro de Entradas y Salidas (Movimientos)
@permission_required("inventario.add_entrada", raise_exception=True)
def movimientos_view(request):
    productos = Producto.objects.order_by("nombre")
    lotes = Lote.objects.select_related("producto").order_by("producto__nombre", "identificador")
    entrada_form = EntradaForm()
    salida_form = SalidaForm()
    tipo_movimiento = "entrada"
    movimiento_form = entrada_form

    if request.method == "POST":
        tipo_movimiento = request.POST.get("tipo", "entrada")
        responsable = request.user

        if tipo_movimiento == "salida":
            salida_form = SalidaForm(request.POST)
            movimiento_form = salida_form
            if salida_form.is_valid():
                salida = salida_form.save(commit=False)
                salida.responsable = responsable
                submission_key = salida_form.cleaned_data["submission_key"]
                salida.idempotency_key = submission_key
                if Salida.objects.filter(idempotency_key=submission_key).exists():
                    messages.info(request, "Este movimiento ya fue registrado.")
                    return redirect("movimientos")
                try:
                    salida.save()
                except IntegrityError:
                    if Salida.objects.filter(idempotency_key=submission_key).exists():
                        messages.info(request, "Este movimiento ya fue registrado.")
                        return redirect("movimientos")
                    raise
                except ValidationError as exc:
                    if hasattr(exc, "message_dict"):
                        for campo, msgs in exc.message_dict.items():
                            for msg in msgs:
                                if campo in salida_form.fields:
                                    salida_form.add_error(campo, msg)
                                else:
                                    messages.error(request, msg)
                    else:
                        for msg in exc.messages:
                            messages.error(request, msg)
                else:
                    messages.success(request, f"Salida registrada (-{salida.cantidad}) correctamente.")
                    return redirect("movimientos")
            else:
                messages.error(request, "Revisa los datos del formulario de salida.")
        elif tipo_movimiento == "entrada":
            entrada_form = EntradaForm(request.POST)
            movimiento_form = entrada_form
            if not entrada_form.is_valid():
                for field_errors in entrada_form.errors.values():
                    for error in field_errors:
                        messages.error(request, error)
                return redirect("movimientos")

            entrada = entrada_form.save(commit=False)
            entrada.responsable = responsable
            submission_key = entrada_form.cleaned_data["submission_key"]
            entrada.idempotency_key = submission_key
            if Entrada.objects.filter(idempotency_key=submission_key).exists():
                messages.info(request, "Este movimiento ya fue registrado.")
                return redirect("movimientos")
            try:
                entrada.save()
            except IntegrityError:
                if Entrada.objects.filter(idempotency_key=submission_key).exists():
                    messages.info(request, "Este movimiento ya fue registrado.")
                    return redirect("movimientos")
                raise
            except ValidationError as exc:
                for error in exc.messages:
                    messages.error(request, error)
                return redirect("movimientos")

            messages.success(request, f"Entrada registrada (+{entrada.cantidad}) correctamente.")
            return redirect("movimientos")
        else:
            messages.error(request, "Selecciona un tipo de movimiento válido (entrada o salida).")
            tipo_movimiento = "entrada"

    entradas = Entrada.objects.select_related("producto", "lote", "responsable")[:15]
    salidas = Salida.objects.select_related("producto", "lote", "responsable")[:15]

    return render(
        request,
        "movimientos.html",
        {
            "productos": productos,
            "lotes": lotes,
            "entradas": entradas,
            "salidas": salidas,
            "entrada_form": entrada_form,
            "salida_form": salida_form,
            "movimiento_form": movimiento_form,
            "tipo_movimiento": tipo_movimiento,
            "motivos_entrada": Entrada.Motivo.choices,
            "motivos_salida": Salida.Motivo.choices,
        },
    )


def _aplicar_filtros_movimiento(queryset, filtros):
    if filtros["fecha_desde"]:
        queryset = queryset.filter(fecha__date__gte=filtros["fecha_desde"])
    if filtros["fecha_hasta"]:
        queryset = queryset.filter(fecha__date__lte=filtros["fecha_hasta"])
    if filtros["producto"]:
        queryset = queryset.filter(producto_id=filtros["producto"].pk)
    if filtros["lote"]:
        queryset = queryset.filter(lote_id=filtros["lote"].pk)
    if filtros["categoria"]:
        queryset = queryset.filter(producto__categoria=filtros["categoria"])

    termino = filtros["buscar"].strip()
    if termino:
        queryset = queryset.filter(
            Q(producto__nombre__icontains=termino)
            | Q(producto__codigo__icontains=termino)
            | Q(lote__identificador__icontains=termino)
            | Q(responsable__username__icontains=termino)
            | Q(observaciones__icontains=termino)
            | Q(producto__categoria__nombre__icontains=termino)
        )
    return queryset


def _proyectar_movimientos(queryset, tipo):
    opciones_motivo = (*Entrada.Motivo.choices, *Salida.Motivo.choices)
    return (
        queryset.order_by()
        .annotate(
            movimiento_id=F("pk"),
            tipo=Value(tipo, output_field=CharField()),
            producto_texto=F("producto__nombre"),
            categoria_texto=F("producto__categoria__nombre"),
            lote_texto=F("lote__identificador"),
            responsable_texto=F("responsable__username"),
            motivo_texto=Case(
                *(
                    When(motivo=valor, then=Value(etiqueta))
                    for valor, etiqueta in opciones_motivo
                ),
                default=Value("Sin especificar"),
                output_field=CharField(),
            ),
            observaciones_texto=F("observaciones"),
        )
        .values(
            "movimiento_id",
            "tipo",
            "fecha",
            "cantidad",
            "producto_texto",
            "categoria_texto",
            "lote_texto",
            "responsable_texto",
            "motivo_texto",
            "observaciones_texto",
        )
    )


def _consultar_movimientos(filtros):
    tipo = filtros["tipo"]
    movimientos = []

    if tipo in ("", "entrada"):
        entradas = _aplicar_filtros_movimiento(Entrada.objects.all(), filtros)
        movimientos.append(_proyectar_movimientos(entradas, "Entrada"))

    if tipo in ("", "salida"):
        salidas = _aplicar_filtros_movimiento(Salida.objects.all(), filtros)
        movimientos.append(_proyectar_movimientos(salidas, "Salida"))

    if len(movimientos) == 1:
        return movimientos[0].order_by("-fecha", "-movimiento_id")
    return movimientos[0].union(movimientos[1], all=True).order_by(
        "-fecha", "tipo", "-movimiento_id"
    )


@permission_required("inventario.view_entrada", raise_exception=True)
def historial_movimientos_view(request):
    filtro_form = MovimientoHistorialForm(request.GET)
    movimientos = _consultar_movimientos(filtro_form.cleaned_data) if filtro_form.is_valid() else []
    paginator = Paginator(movimientos, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    parametros = request.GET.copy()
    parametros.pop("page", None)
    filtros_query = parametros.urlencode()

    return render(
        request,
        "historial_movimientos.html",
        {
            "filtro_form": filtro_form,
            "page_obj": page_obj,
            "filtros_query": filtros_query,
            "total_movimientos": paginator.count,
        },
    )


class _Echo:
    def write(self, value):
        return value


@permission_required("inventario.view_entrada", raise_exception=True)
def exportar_historial_movimientos_view(request):
    filtro_form = MovimientoHistorialForm(request.GET)
    if not filtro_form.is_valid():
        return HttpResponseBadRequest("Los filtros enviados no son válidos.")

    movimientos = _consultar_movimientos(filtro_form.cleaned_data)
    writer = csv.writer(
        _Echo(),
        delimiter=";",
        lineterminator="\r\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    encabezado = (
        "Tipo de movimiento",
        "Fecha/Hora",
        "Cantidad",
        "Producto",
        "Categoría",
        "Lote",
        "Usuario Responsable",
        "Motivo",
        "Observaciones",
    )

    def generar_csv():
        yield "\ufeff"
        yield writer.writerow(encabezado)
        for movimiento in movimientos.iterator(chunk_size=2000):
            yield writer.writerow(
                (
                    movimiento["tipo"],
                    timezone.localtime(movimiento["fecha"]).isoformat(),
                    movimiento["cantidad"],
                    movimiento["producto_texto"],
                    movimiento["categoria_texto"] or "-",
                    movimiento["lote_texto"] or "-",
                    movimiento["responsable_texto"],
                    movimiento["motivo_texto"],
                    movimiento["observaciones_texto"] or "-",
                )
            )

    response = StreamingHttpResponse(generar_csv(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="historial_movimientos_{timezone.localdate().isoformat()}.csv"'
    )
    return response