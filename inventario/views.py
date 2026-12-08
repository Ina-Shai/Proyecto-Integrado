import csv
from datetime import timedelta
from django.contrib import messages
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import connection, IntegrityError, transaction
from django.db.models import Case, CharField, F, Q, Sum, Value, When
from django.db.models.functions import Coalesce
from django.http import HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import ListView, CreateView, UpdateView, View
from cuentas.decorators import administrador_required
from cuentas.roles import es_administrador
from .forms import (
    ParametrosAlertasForm,
    CategoriaForm,
    LoteNuevoForm,
    LotesForm,
    MarcaForm,
    MovimientoForm,
    MovimientoHistorialForm,
    ProductoForm,
)
from .models import Categoria, Lote, Movimiento, Parametro, Producto, SaldoLote, Ubicacion
from .servicios import (
    corregir_movimiento,
    registrar_entrada_con_lote,
    registrar_movimiento,
)
from .servicios_vencimientos import clasificar_vencimiento, etiquetas_vencimiento, obtener_umbrales

# 0. Panel Principal / Inicio
def inicio_view(request):
    productos_activos = Producto.objects.filter(esta_activo=True).count()
    stock_total = (
        SaldoLote.objects.filter(lote__producto__esta_activo=True).aggregate(total=Sum("cantidad"))["total"] or 0
    )

    hoy = timezone.localdate()
    umbrales = obtener_umbrales()
    limite_alerta = hoy + timedelta(days=umbrales[0])

    # Contamos alertas activas (lotes vencidos, vencen hoy o próximos hasta 30 días con existencias)
    cantidad_alertas = (
        Lote.objects.con_existencias()
        .filter(fecha_vencimiento__isnull=False, fecha_vencimiento__lte=limite_alerta, existencias_total__gt=0)
        .count()
    )

    # Lotes para "Vencimientos a la vista": próximos a vencer (con stock > 0) o vencidos
    lotes_candidatos = (
        Lote.objects.con_existencias().select_related("producto")
        .filter(fecha_vencimiento__isnull=False)
        .order_by("fecha_vencimiento", "identificador")
    )

    vencimientos_a_la_vista = []
    for lote in lotes_candidatos:
        info = clasificar_vencimiento(lote.fecha_vencimiento, hoy, umbrales)
        tipo_info = info["tipo"]

        if tipo_info == "vencido":
            etiqueta_badge = "Vencido"
            badge_tipo = "vencido"
        elif tipo_info == "hoy":
            etiqueta_badge = "Vence hoy"
            badge_tipo = "hoy"
        elif tipo_info in ("un_mes", "tres_meses", "cinco_meses") and lote.existencias > 0:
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
def _subcategorias_existentes():
    return list(
        Producto.objects.exclude(subcategoria="").order_by("subcategoria")
        .values_list("subcategoria", flat=True).distinct()
    )


class ProductoListView(PermissionRequiredMixin, ListView):
    model = Producto
    permission_required = "inventario.view_producto"
    raise_exception = True
    template_name = 'inventario/producto_list.html'
    context_object_name = 'productos'
    paginate_by = 25

    def get_queryset(self):
        queryset = (
            Producto.objects.con_stock()
            .select_related('categoria', 'unidad_medida', 'marca')
            .order_by('nombre')
        )

        query = self.request.GET.get('q', '').strip()
        categoria_id = self.request.GET.get('categoria', '').strip()
        subcategoria = self.request.GET.get('subcategoria', '').strip()
        estado_stock = self.request.GET.get('estado', '').strip()
        activo = self.request.GET.get('activo', '').strip()

        if query:
            queryset = queryset.filter(
                Q(nombre__icontains=query)
                | Q(subcategoria__icontains=query)
                | Q(codigo__icontains=query)
                | Q(categoria__nombre__icontains=query)
                | Q(marca__nombre__icontains=query)
            )

        if categoria_id:
            queryset = queryset.filter(categoria_id=categoria_id)
        if subcategoria:
            queryset = queryset.filter(subcategoria=subcategoria)

        estados_validos = {choice[0] for choice in Producto.Estado.choices}
        if estado_stock in estados_validos:
            queryset = queryset.con_estado_stock(estado_stock)

        if activo == '1':
            queryset = queryset.filter(esta_activo=True)
        elif activo == '0':
            queryset = queryset.filter(esta_activo=False)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get('q', '').strip()
        categoria_id = self.request.GET.get('categoria', '').strip()
        subcategoria = self.request.GET.get('subcategoria', '').strip()
        estado_stock = self.request.GET.get('estado', '').strip()
        activo = self.request.GET.get('activo', '').strip()

        parametros = self.request.GET.copy()
        parametros.pop('page', None)

        context.update({
            'query': query,
            'categoria_id': categoria_id,
            'subcategoria_filtro': subcategoria,
            'subcategorias': _subcategorias_existentes(),
            'estado_filtro': estado_stock,
            'activo_filtro': activo,
            'categorias': Categoria.objects.order_by('nombre'),
            'estados_stock': Producto.Estado.choices,
            'filtros_query': parametros.urlencode(),
            'tiene_filtros': any([query, categoria_id, subcategoria, estado_stock, activo]),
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


class MarcaCreateView(PermissionRequiredMixin, CreateView):
    permission_required = "inventario.add_marca"
    raise_exception = True
    form_class = MarcaForm
    template_name = 'inventario/marca_form.html'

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

    def form_valid(self, form):
        self.object = form.save()
        messages.success(self.request, f"Marca creada. Su código es {self.object.codigo}.")
        return redirect(self.get_return_url())


# 2. Registro de Productos
class ProductoCreateView(PermissionRequiredMixin, CreateView):
    model = Producto
    permission_required = "inventario.add_producto"
    raise_exception = True
    form_class = ProductoForm
    template_name = 'inventario/producto_form.html'
    success_url = reverse_lazy('producto_list')

    def _volver_a(self):
        destino = self.request.POST.get('next') or self.request.GET.get('next')
        if destino and url_has_allowed_host_and_scheme(
            destino, allowed_hosts={self.request.get_host()}, require_https=self.request.is_secure()
        ):
            return destino
        return None

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['next_url'] = self._volver_a() or ''
        contexto['puede_crear_categoria'] = self.request.user.has_perm('inventario.add_categoria')
        contexto['puede_crear_marca'] = self.request.user.has_perm('inventario.add_marca')
        contexto['puede_registrar_stock'] = self.request.user.has_perm('inventario.add_movimiento')
        return contexto

    def form_valid(self, form):
        datos = form.cleaned_data
        cantidad = datos.get('stock_inicial')
        if cantidad and not self.request.user.has_perm('inventario.add_movimiento'):
            raise PermissionDenied
        try:
            with transaction.atomic():
                self.object = form.save()
                if cantidad:
                    registrar_entrada_con_lote(
                        producto=self.object,
                        cantidad=cantidad,
                        destino=datos['ubicacion_inicial'],
                        responsable=self.request.user,
                        motivo=Movimiento.Motivo.APERTURA,
                        fecha_vencimiento=datos.get('vencimiento_inicial'),
                        codigo_fabricante=datos.get('codigo_fabricante_inicial') or '',
                    )
        except ValidationError as exc:
            _agregar_errores_a_form(self.request, form, exc)
            return self.form_invalid(form)
        if cantidad:
            messages.success(self.request, "Producto registrado con su stock inicial.")
        else:
            messages.success(self.request, "Producto registrado exitosamente.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        destino = self._volver_a()
        if destino:
            separador = '&' if '?' in destino else '?'
            return f"{destino}{separador}producto={self.object.pk}"
        return str(self.success_url)


def _crear_nombre_rapido(request, formulario, permiso):
    """Alta rápida (categoría o marca) desde un desplegable; responde JSON."""
    if not request.user.has_perm(permiso):
        return JsonResponse({'error': 'No tienes permiso para esta acción.'}, status=403)
    form = formulario(request.POST)
    if not form.is_valid():
        return JsonResponse({'error': ' '.join(form.errors.get('nombre', ['Dato no válido.']))}, status=400)
    objeto = form.save()
    return JsonResponse({'id': objeto.pk, 'nombre': objeto.nombre})


@login_required
@require_POST
def categoria_rapida_view(request):
    return _crear_nombre_rapido(request, CategoriaForm, 'inventario.add_categoria')


@login_required
@require_POST
def marca_rapida_view(request):
    return _crear_nombre_rapido(request, MarcaForm, 'inventario.add_marca')


# 2.1 Registro de Lotes (alta de mercadería: crea el lote y su entrada)
class LotesCreateView(PermissionRequiredMixin, View):
    permission_required = "inventario.add_lote"
    raise_exception = True
    template_name = 'inventario/formulario_lote.html'

    def get(self, request):
        form = LoteNuevoForm(initial={
            'destino': Ubicacion.objects.filter(tipo=Ubicacion.Tipo.VENTA, activa=True).first(),
            'producto': request.GET.get('producto') or None,
        })
        return render(request, self.template_name, {'form': form, 'es_alta': True})

    def post(self, request):
        if not request.user.has_perm("inventario.add_movimiento"):
            raise PermissionDenied
        form = LoteNuevoForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            decision = request.POST.get("decision", "")
            coincidencia = None
            codigo = (datos["codigo_fabricante"] or "").strip()
            if codigo and decision != "nuevo":
                coincidencia = (
                    Lote.objects.con_existencias()
                    .filter(producto=datos["producto"], codigo_fabricante__iexact=codigo,
                            fecha_vencimiento=datos["fecha_vencimiento"])
                    .order_by("identificador").first()
                )
            if coincidencia and decision != "sumar":
                # Mismo producto, mismo código del fabricante y mismo vencimiento: probablemente es el mismo lote.
                return render(request, self.template_name, {"form": form, "es_alta": True, "coincidencia": coincidencia})
            try:
                if coincidencia and decision == "sumar":
                    movimiento, creado = registrar_movimiento(
                        tipo="entrada", producto=datos["producto"], lote=coincidencia, cantidad=datos["cantidad"],
                        responsable=request.user, motivo=datos["motivo"], destino=datos["destino"],
                        idempotency_key=datos["submission_key"],
                    )
                    if creado:
                        messages.success(
                            request,
                            f"Se sumaron {movimiento.cantidad} unidades al lote {coincidencia.identificador} "
                            f"(ahora tiene {coincidencia.existencias_total + movimiento.cantidad}).",
                        )
                    else:
                        messages.info(request, "Este movimiento ya fue registrado.")
                    return redirect('lotes')
                movimiento, creado = registrar_entrada_con_lote(
                    producto=datos['producto'],
                    cantidad=datos['cantidad'],
                    destino=datos['destino'],
                    responsable=request.user,
                    motivo=datos['motivo'],
                    fecha_vencimiento=datos['fecha_vencimiento'],
                    codigo_fabricante=datos['codigo_fabricante'],
                    costo_unitario=datos['costo_unitario'],
                    idempotency_key=datos['submission_key'],
                )
            except ValidationError as exc:
                _agregar_errores_a_form(request, form, exc)
            else:
                if creado:
                    messages.success(
                        request,
                        f"Lote {movimiento.lote.identificador} registrado con {movimiento.cantidad} unidades.",
                    )
                else:
                    messages.info(request, "Este movimiento ya fue registrado.")
                return redirect('lotes')
        else:
            messages.error(request, "Revisa los datos del formulario.")
        return render(request, self.template_name, {'form': form, 'es_alta': True})


def _agregar_errores_a_form(request, form, exc):
    """Pasa los errores de validación del servicio al formulario; los que no son de un campo van como mensaje."""
    if hasattr(exc, "message_dict"):
        for campo, msgs in exc.message_dict.items():
            for msg in msgs:
                if campo in form.fields:
                    form.add_error(campo, msg)
                else:
                    messages.error(request, msg)
    else:
        for msg in exc.messages:
            messages.error(request, msg)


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

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['puede_eliminar'] = self.request.user.has_perm('inventario.delete_producto')
        contexto['sin_historial'] = _puede_eliminarse(self.object)
        return contexto

    def form_valid(self, form):
        messages.success(self.request, "Producto actualizado exitosamente.")
        return super().form_valid(form)


def _adjuntar_resumen_lotes(productos):
    """Agrega a cada producto cuántos lotes con unidades tiene y cuál vence primero (general, tienda y peluquería)."""
    ids = [p.pk for p in productos]
    grupos = {p.pk: {"general": {}, "tienda": {}, "peluqueria": {}} for p in productos}
    filas = SaldoLote.objects.filter(lote__producto_id__in=ids, cantidad__gt=0).values_list(
        "lote__producto_id", "lote_id", "lote__fecha_vencimiento", "ubicacion__tipo")
    for producto_id, lote_id, vence, tipo in filas:
        grupos[producto_id]["general"][lote_id] = vence
        if tipo == Ubicacion.Tipo.VENTA:
            grupos[producto_id]["tienda"][lote_id] = vence
        elif tipo == Ubicacion.Tipo.USO_INTERNO:
            grupos[producto_id]["peluqueria"][lote_id] = vence

    def resumen(lotes):
        fechas = [f for f in lotes.values() if f is not None]
        return {"cantidad": len(lotes), "vence": min(fechas) if fechas else None,
                "sin_fecha": any(f is None for f in lotes.values())}

    for p in productos:
        p.lotes_general = resumen(grupos[p.pk]["general"])
        p.lotes_tienda = resumen(grupos[p.pk]["tienda"])
        p.lotes_peluqueria = resumen(grupos[p.pk]["peluqueria"])


def _puede_eliminarse(producto):
    """Solo se elimina un producto sin lotes ni movimientos; con historial se desactiva."""
    return not producto.lotes.exists() and not producto.movimientos.exists()


class ProductoEliminarView(PermissionRequiredMixin, View):
    permission_required = "inventario.delete_producto"
    raise_exception = True
    template_name = "inventario/producto_confirmar_eliminar.html"

    def get(self, request, pk):
        producto = get_object_or_404(Producto, pk=pk)
        return render(request, self.template_name, {"producto": producto, "puede_eliminar": _puede_eliminarse(producto)})

    def post(self, request, pk):
        producto = get_object_or_404(Producto, pk=pk)
        if not _puede_eliminarse(producto):
            messages.error(request, "Este producto tiene historial y no se puede eliminar. Puedes desactivarlo.")
            return redirect("producto_list")
        datos = {"codigo": producto.codigo, "nombre": producto.nombre}
        try:
            with transaction.atomic():
                producto.delete()
        except IntegrityError:
            messages.error(request, "Este producto tiene historial y no se puede eliminar. Puedes desactivarlo.")
            return redirect("producto_list")
        from cuentas.auditoria import registrar_bitacora

        registrar_bitacora(request, "eliminar_producto", "Producto", datos["codigo"], anterior=datos)
        messages.success(request, f"El producto {datos['nombre']} fue eliminado.")
        return redirect("producto_list")


# 4. Desactivación de Producto
class ProductoDesactivarView(PermissionRequiredMixin, View):
    permission_required = "inventario.change_producto"
    raise_exception = True
    def post(self, request, pk, *args, **kwargs):
        producto = get_object_or_404(Producto, pk=pk)
        deseado = request.POST.get("activo")
        producto.esta_activo = (deseado == "1") if deseado in ("0", "1") else not producto.esta_activo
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
    subcategoria = request.GET.get("subcategoria", "").strip()

    base_qs = (
        Producto.objects.filter(esta_activo=True)
        .con_stock()
        .con_historial_ubicacion()
        .select_related("categoria", "unidad_medida", "marca")
        .order_by("nombre")
    )

    from .exportaciones import filtrar_productos_inventario

    base_qs = filtrar_productos_inventario(base_qs, query, categoria_id, subcategoria)

    productos_general = list(base_qs)
    # Cada lista incluye lo que hay hoy y lo que alguna vez estuvo allí (para ver también los agotados).
    productos_tienda = [p for p in productos_general if p.stock_venta > 0 or p.tuvo_tienda]
    productos_peluqueria = [p for p in productos_general if p.stock_uso_interno > 0 or p.tuvo_peluqueria]
    _adjuntar_resumen_lotes(productos_general)
    for prod in productos_general:
        prod.stock_tienda = prod.stock_venta
        prod.stock_peluqueria = prod.stock_uso_interno

    POR_PAGINA = 15
    pagina_general = Paginator(productos_general, POR_PAGINA).get_page(request.GET.get("pg"))
    pagina_tienda = Paginator(productos_tienda, POR_PAGINA).get_page(request.GET.get("pt"))
    pagina_peluqueria = Paginator(productos_peluqueria, POR_PAGINA).get_page(request.GET.get("pp"))

    hoy = timezone.localdate()
    limite_alerta = hoy + timedelta(days=obtener_umbrales()[0])

    # Tres totales en una sola consulta (cada consulta a la base cuesta un viaje de red).
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT (SELECT COUNT(*) FROM {Producto._meta.db_table}), "
            f"(SELECT COALESCE(SUM(cantidad), 0) FROM {SaldoLote._meta.db_table}), "
            f"(SELECT COUNT(*) FROM {Movimiento._meta.db_table})"
        )
        productos_registrados, unidades_disponibles, movimientos_registrados = cursor.fetchone()
    unidades_disponibles = int(unidades_disponibles or 0)
    lotes_atencion = (
        Lote.objects.con_existencias()
        .filter(fecha_vencimiento__isnull=False, fecha_vencimiento__lte=limite_alerta, existencias_total__gt=0)
        .count()
    )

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
            "pagina_general": pagina_general,
            "pagina_tienda": pagina_tienda,
            "pagina_peluqueria": pagina_peluqueria,
            "categorias": categorias,
            "query": query,
            "categoria_id": categoria_id,
            "subcategoria_filtro": subcategoria,
            "subcategorias": _subcategorias_existentes(),
            "resumen_general": resumen_general,
        },
    )

LOTES_POR_PAGINA = 25


def _filtros_query(**filtros):
    """Filtros activos como texto de URL, para conservarlos al cambiar de página."""
    return urlencode({k: v for k, v in filtros.items() if v})


# 5. Gestión de Lotes
@permission_required("inventario.view_lote", raise_exception=True)
def lotes_view(request):
    hoy = timezone.localdate()
    limite_alerta = hoy + timedelta(days=obtener_umbrales()[0])
    query = request.GET.get("q", "").strip()
    estado_filtro = request.GET.get("estado", "").strip()

    lotes_qs = (
        Lote.objects.con_existencias()
        .select_related("producto")
        .prefetch_related("saldos__ubicacion")
        .order_by("fecha_vencimiento", "identificador")
    )
    if query:
        lotes_qs = lotes_qs.filter(
            Q(identificador__icontains=query)
            | Q(codigo_fabricante__icontains=query)
            | Q(producto__nombre__icontains=query)
        )

    # El filtro por estado se resuelve en la base y la lista se pagina: dibujar los lotes de una sola vez es lento
    # (y mucho más con un servidor pequeño y la base lejos).
    if estado_filtro == "vencido":
        lotes_qs = lotes_qs.filter(fecha_vencimiento__lt=hoy)
    elif estado_filtro == "sin_vencimiento":
        lotes_qs = lotes_qs.filter(fecha_vencimiento__isnull=True)
    elif estado_filtro == "vigente":
        lotes_qs = lotes_qs.filter(fecha_vencimiento__gte=hoy)
    else:
        estado_filtro = ""

    page_obj = Paginator(lotes_qs, LOTES_POR_PAGINA).get_page(request.GET.get("page"))

    return render(
        request,
        "lotes.html",
        {
            "lotes": page_obj.object_list,
            "page_obj": page_obj,
            "filtros_query": _filtros_query(q=query, estado=estado_filtro),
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
    umbrales = obtener_umbrales()
    etiquetas = etiquetas_vencimiento(umbrales)
    limite_alerta = hoy + timedelta(days=umbrales[2])

    query = request.GET.get("q", "").strip()
    estado_filtro = request.GET.get("estado", "").strip()

    # Solo importan los lotes que tienen unidades físicas.
    lotes_qs = (
        Lote.objects.con_existencias()
        .filter(existencias_total__gt=0)
        .select_related("producto", "producto__categoria")
        .prefetch_related("saldos__ubicacion")
        .order_by("fecha_vencimiento", "identificador")
    )

    if query:
        lotes_qs = lotes_qs.filter(
            Q(identificador__icontains=query)
            | Q(codigo_fabricante__icontains=query)
            | Q(producto__nombre__icontains=query)
            | Q(producto__codigo__icontains=query)
        )

    tipos_alerta = ("vencido", "hoy", "un_mes", "tres_meses", "cinco_meses", "sin_fecha")
    tipos_por_vencer = ("un_mes", "tres_meses", "cinco_meses")

    resumen = {"vencidos": 0, "vence_hoy": 0, "proximos": 0, "sin_fecha": 0}
    pks_alerta = []

    # Se clasifica solo con (id, fecha): una consulta liviana aunque haya miles de lotes. Los lotes completos
    # (producto, ubicaciones) se cargan únicamente para la página que se muestra.
    for pk, fecha in lotes_qs.values_list("pk", "fecha_vencimiento"):
        tipo = clasificar_vencimiento(fecha, hoy, umbrales)["tipo"]
        if tipo == "vencido":
            resumen["vencidos"] += 1
        elif tipo == "hoy":
            resumen["vence_hoy"] += 1
        elif tipo in tipos_por_vencer:
            resumen["proximos"] += 1
        elif tipo == "sin_fecha":
            resumen["sin_fecha"] += 1

        if estado_filtro == "todos":
            incluir = True
        elif estado_filtro == "por_vencer":
            incluir = tipo in tipos_por_vencer
        elif estado_filtro:
            incluir = estado_filtro == tipo
        else:
            incluir = tipo in tipos_alerta
        if incluir:
            pks_alerta.append(pk)

    page_obj = Paginator(pks_alerta, LOTES_POR_PAGINA).get_page(request.GET.get("page"))
    por_pk = {lote.pk: lote for lote in lotes_qs.filter(pk__in=list(page_obj.object_list))}
    lotes_alerta = []
    for pk in page_obj.object_list:
        lote = por_pk[pk]
        resultado = clasificar_vencimiento(lote.fecha_vencimiento, hoy, umbrales)
        dias_restantes = resultado["dias_restantes"]
        lote.dias_restantes = dias_restantes
        lote.dias_vencido = abs(dias_restantes) if dias_restantes is not None else 0
        lote.alerta_tipo = resultado["tipo"]
        lote.estado_etiqueta = resultado["estado"]
        lotes_alerta.append(lote)

    return render(
        request,
        "alertas.html",
        {
            "lotes": lotes_alerta,
            "page_obj": page_obj,
            "filtros_query": _filtros_query(q=query, estado=estado_filtro),
            "hoy": hoy,
            "limite_alerta": limite_alerta,
            "etiquetas": etiquetas,
            "umbrales": umbrales,
            "query": query,
            "estado_filtro": estado_filtro,
            "resumen": resumen,
        },
    )


# 6. Registro de Entradas, Salidas y Traslados (Movimientos)
@permission_required("inventario.view_movimiento", raise_exception=True)
def movimientos_view(request):
    recientes = Movimiento.objects.select_related("producto", "lote", "responsable", "origen", "destino")[:25]
    return render(request, "movimientos.html", {"movimientos_recientes": recientes})


@permission_required("inventario.add_movimiento", raise_exception=True)
def movimiento_nuevo_view(request):
    productos = Producto.objects.con_stock().filter(esta_activo=True).order_by("nombre")
    lotes = (
        Lote.objects.con_existencias()
        .select_related("producto")
        .prefetch_related("saldos__ubicacion")
        .order_by("producto__nombre", "identificador")
    )
    ubicaciones = Ubicacion.objects.filter(activa=True).select_related("sede")
    formulario = MovimientoForm()
    tipo_movimiento = "entrada"

    # Atajo desde las alertas: /movimientos/nuevo/?lote=ID&tipo=traslado|salida llena el formulario.
    lote_sugerido = Lote.objects.filter(pk=request.GET.get("lote")).select_related("producto").first() if request.GET.get("lote", "").isdigit() else None
    if lote_sugerido and request.method == "GET":
        tipo_movimiento = request.GET.get("tipo") if request.GET.get("tipo") in ("traslado", "salida") else "salida"
        saldo_origen = (
            SaldoLote.objects.filter(lote=lote_sugerido, cantidad__gt=0).select_related("ubicacion")
            .order_by("-ubicacion__tipo").first()
        )
        formulario = MovimientoForm(initial={
            "tipo": tipo_movimiento,
            "producto": lote_sugerido.producto_id,
            "lote": lote_sugerido.pk,
            "origen": saldo_origen.ubicacion_id if saldo_origen else None,
            "motivo": Movimiento.Motivo.TRASLADO_INTERNO if tipo_movimiento == "traslado" else Movimiento.Motivo.MERMA,
        })

    if request.method == "POST":
        tipo_movimiento = request.POST.get("tipo", "entrada")
        formulario = MovimientoForm(request.POST)
        if formulario.is_valid():
            d = formulario.cleaned_data
            try:
                movimiento, creado = registrar_movimiento(
                    tipo=d["tipo"],
                    producto=d["producto"],
                    lote=d["lote"],
                    cantidad=d["cantidad"],
                    responsable=request.user,
                    motivo=d["motivo"],
                    origen=d["origen"],
                    destino=d["destino"],
                    observaciones=d["observaciones"],
                    idempotency_key=d["submission_key"],
                    confirma_envase_sellado=d["confirma_envase_sellado"],
                )
            except ValidationError as exc:
                _agregar_errores_a_form(request, formulario, exc)
            else:
                if creado:
                    etiqueta = {"entrada": "Entrada registrada", "salida": "Salida registrada", "traslado": "Traslado registrado"}
                    messages.success(request, f"{etiqueta[movimiento.tipo]} ({movimiento.cantidad} unidades) correctamente.")
                else:
                    messages.info(request, "Este movimiento ya fue registrado.")
                return redirect("movimientos")
        else:
            messages.error(request, "Revisa los datos del formulario.")

    recientes = Movimiento.objects.select_related("producto", "lote", "responsable", "origen", "destino")[:15]

    return render(
        request,
        "movimiento_form.html",
        {
            "productos": productos,
            "productos_con_lotes": set(Lote.objects.values_list("producto_id", flat=True)),
            "lotes": lotes,
            "ubicaciones": ubicaciones,
            "movimientos_recientes": recientes,
            "movimiento_form": formulario,
            "tipo_movimiento": tipo_movimiento,
            "motivos_por_tipo": {
                "entrada": [(m.value, m.label) for m in Movimiento.MOTIVOS_ENTRADA],
                "salida": [(m.value, m.label) for m in Movimiento.MOTIVOS_SALIDA],
                "traslado": [(Movimiento.Motivo.TRASLADO_INTERNO.value, Movimiento.Motivo.TRASLADO_INTERNO.label)],
            },
        },
    )


@permission_required("inventario.add_movimiento", raise_exception=True)
def corregir_movimiento_view(request, pk):
    if request.method != "POST":
        return HttpResponseBadRequest("Método no permitido.")
    original = get_object_or_404(Movimiento, pk=pk)
    try:
        corregir_movimiento(original, responsable=request.user, observaciones=request.POST.get("observaciones", ""))
    except ValidationError as exc:
        for msg in exc.messages:
            messages.error(request, msg)
    else:
        messages.success(request, f"Se registró la corrección del movimiento n.º {pk}.")
    return redirect("historial_movimientos")


def _aplicar_filtros_movimiento(queryset, filtros):
    if filtros["tipo"]:
        queryset = queryset.filter(tipo=filtros["tipo"])
    if filtros["fecha_desde"]:
        queryset = queryset.filter(fecha__date__gte=filtros["fecha_desde"])
    if filtros["fecha_hasta"]:
        queryset = queryset.filter(fecha__date__lte=filtros["fecha_hasta"])
    if filtros["producto"]:
        queryset = queryset.filter(producto_id=filtros["producto"].pk)
    if filtros["lote"]:
        texto_lote = filtros["lote"].strip()
        queryset = queryset.filter(
            Q(lote__identificador__icontains=texto_lote) | Q(lote__codigo_fabricante__icontains=texto_lote)
        )
    if filtros["categoria"]:
        queryset = queryset.filter(producto__categoria=filtros["categoria"])

    termino = filtros["buscar"].strip()
    if termino:
        queryset = queryset.filter(
            Q(producto__nombre__icontains=termino)
            | Q(producto__codigo__icontains=termino)
            | Q(lote__identificador__icontains=termino)
            | Q(lote__codigo_fabricante__icontains=termino)
            | Q(responsable__username__icontains=termino)
            | Q(observaciones__icontains=termino)
            | Q(producto__categoria__nombre__icontains=termino)
        )
    return queryset


def _proyectar_movimientos(queryset):
    return (
        queryset.annotate(
            movimiento_id=F("pk"),
            tipo_texto=Case(
                *(When(tipo=valor, then=Value(etiqueta)) for valor, etiqueta in Movimiento.Tipo.choices),
                default=Value(""),
                output_field=CharField(),
            ),
            producto_texto=F("producto__nombre"),
            categoria_texto=F("producto__categoria__nombre"),
            lote_texto=F("lote__identificador"),
            responsable_texto=F("responsable__username"),
            origen_texto=Coalesce(F("origen__nombre"), Value("-")),
            destino_texto=Coalesce(F("destino__nombre"), Value("-")),
            motivo_texto=Case(
                *(When(motivo=valor, then=Value(etiqueta)) for valor, etiqueta in Movimiento.Motivo.choices),
                default=Value("Sin especificar"),
                output_field=CharField(),
            ),
            observaciones_texto=F("observaciones"),
        )
        .values(
            "movimiento_id",
            "tipo",
            "tipo_texto",
            "fecha",
            "cantidad",
            "producto_texto",
            "categoria_texto",
            "lote_texto",
            "responsable_texto",
            "origen_texto",
            "destino_texto",
            "motivo_texto",
            "observaciones_texto",
            "corrige_a_id",
        )
        .order_by("-fecha", "-movimiento_id")
    )


def _consultar_movimientos(filtros):
    return _proyectar_movimientos(_aplicar_filtros_movimiento(Movimiento.objects.all(), filtros))


@permission_required("inventario.view_movimiento", raise_exception=True)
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


def _neutralizar_formula(valor):
    """Evita la inyección de fórmulas: Excel interpreta como fórmula el texto que empieza
    con =, +, - o @ (también tabulación o retorno). Se antepone un apóstrofo para que se lea como texto."""
    if isinstance(valor, str) and valor != "-" and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


@permission_required("inventario.view_movimiento", raise_exception=True)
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
        "Origen",
        "Destino",
        "Usuario Responsable",
        "Motivo",
        "Observaciones",
    )

    def generar_csv():
        yield "\ufeff"
        yield writer.writerow(encabezado)
        for movimiento in movimientos.iterator(chunk_size=2000):
            yield writer.writerow(
                _neutralizar_formula(celda)
                for celda in (
                    movimiento["tipo_texto"],
                    timezone.localtime(movimiento["fecha"]).isoformat(),
                    movimiento["cantidad"],
                    movimiento["producto_texto"],
                    movimiento["categoria_texto"] or "-",
                    movimiento["lote_texto"] or "-",
                    movimiento["origen_texto"],
                    movimiento["destino_texto"],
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

@login_required
def importar_planilla_view(request):
    """Carga inicial de productos y lotes desde un Excel: primero se revisa, luego se confirma."""
    if not (request.user.has_perm("inventario.add_producto") and request.user.has_perm("inventario.add_movimiento")):
        raise PermissionDenied
    from .importacion import importar_planilla

    contexto = {}
    if request.method == "POST":
        archivo = request.FILES.get("archivo")
        if archivo is None or not archivo.name.lower().endswith(".xlsx"):
            messages.error(request, "Elige un archivo Excel (.xlsx).")
        elif archivo.size > 5 * 1024 * 1024:
            messages.error(request, "El archivo supera los 5 MB.")
        else:
            confirmar = request.POST.get("accion") == "importar"
            resultado = importar_planilla(archivo, request.user, solo_revisar=not confirmar)
            contexto = {"resultado": resultado, "confirmado": confirmar and resultado.ok, "nombre_archivo": archivo.name}
            if confirmar and resultado.ok:
                messages.success(request, "Carga terminada.")
    return render(request, "inventario/importar_planilla.html", contexto)



# --- Fichas de producto y reportes descargables ---
@permission_required("inventario.view_producto", raise_exception=True)
def producto_detalle_view(request, pk):
    producto = get_object_or_404(
        Producto.objects.con_stock().select_related("categoria", "marca", "unidad_medida"), pk=pk
    )
    lotes = (
        Lote.objects.filter(producto=producto).con_existencias().prefetch_related("saldos__ubicacion")
        .order_by("fecha_vencimiento", "identificador")
    )
    return render(request, "inventario/producto_detalle.html", {"producto": producto, "lotes": lotes})


@permission_required("inventario.view_producto", raise_exception=True)
def producto_imagen_view(request, pk):
    from django.http import Http404, HttpResponse

    producto = get_object_or_404(Producto.objects.only("imagen_datos", "imagen_tipo", "tiene_imagen"), pk=pk)
    if not producto.tiene_imagen:
        raise Http404
    respuesta = HttpResponse(bytes(producto.imagen_datos), content_type=producto.imagen_tipo or "image/webp")
    respuesta["Cache-Control"] = "private, max-age=3600"
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta


def _formato(request):
    return "csv" if request.GET.get("formato") == "csv" else "xlsx"


@permission_required("inventario.view_producto", raise_exception=True)
def exportar_productos_view(request):
    from .exportaciones import ENCABEZADOS_PRODUCTOS, filas_productos, respuesta_tabular

    productos = (
        Producto.objects.con_stock().select_related("categoria", "marca", "unidad_medida").order_by("codigo")
    )
    return respuesta_tabular("catalogo_productos", ENCABEZADOS_PRODUCTOS, filas_productos(productos), _formato(request))


@permission_required("inventario.view_producto", raise_exception=True)
def exportar_inventario_view(request):
    from .exportaciones import filtrar_productos_inventario, respuesta_tabular

    productos = filtrar_productos_inventario(
        Producto.objects.filter(esta_activo=True).con_stock().select_related("categoria", "marca", "unidad_medida").order_by("nombre"),
        request.GET.get("q", "").strip(), request.GET.get("categoria", "").strip(),
        request.GET.get("subcategoria", "").strip(),
    )
    encabezados = [
        "SKU", "Producto", "Marca", "Categoría", "Subcategoría", "Contenido", "Stock total", "Stock tienda", "Stock peluquería",
        "Estado general", "Estado tienda", "Estado peluquería",
    ]
    filas = (
        [p.codigo, p.nombre, p.marca.nombre if p.marca else "", p.categoria.nombre, p.subcategoria, p.contenido_texto, p.stock, p.stock_en_tienda,
         p.stock_en_peluqueria, p.get_estado_display(), p.get_estado_tienda_display(), p.get_estado_peluqueria_display()]
        for p in productos
    )
    return respuesta_tabular("inventario", encabezados, filas, _formato(request))


@permission_required("inventario.view_lote", raise_exception=True)
def exportar_lotes_view(request):
    from .exportaciones import respuesta_tabular

    lotes = (
        Lote.objects.con_existencias().select_related("producto").prefetch_related("saldos__ubicacion")
        .order_by("producto__nombre", "identificador")
    )
    encabezados = [
        "N.º de lote", "Código del fabricante", "SKU", "Producto", "Vencimiento", "Estado", "Existencias totales",
        "En tienda", "En peluquería", "Costo unitario",
    ]

    def filas():
        for lote in lotes:
            por_tipo = {Ubicacion.Tipo.VENTA: 0, Ubicacion.Tipo.USO_INTERNO: 0}
            for saldo in lote.saldos.all():
                por_tipo[saldo.ubicacion.tipo] = por_tipo.get(saldo.ubicacion.tipo, 0) + saldo.cantidad
            yield [
                lote.identificador, lote.codigo_fabricante, lote.producto.codigo, lote.producto.nombre,
                lote.fecha_vencimiento.strftime("%d/%m/%Y") if lote.fecha_vencimiento else "Sin fecha",
                lote.get_estado_display(), lote.existencias_total, por_tipo[Ubicacion.Tipo.VENTA],
                por_tipo[Ubicacion.Tipo.USO_INTERNO], lote.costo_unitario,
            ]

    return respuesta_tabular("lotes", encabezados, filas(), _formato(request))


@administrador_required
def parametros_view(request):
    """Ajuste de los plazos de aviso de vencimiento (solo administradores)."""
    from .servicios_vencimientos import CLAVES_UMBRALES

    if request.method == "POST":
        form = ParametrosAlertasForm(request.POST)
        if form.is_valid():
            anteriores = dict(zip(CLAVES_UMBRALES, obtener_umbrales()))
            nuevos = {k: form.cleaned_data[k] for k in CLAVES_UMBRALES}
            with transaction.atomic():
                for clave, valor in nuevos.items():
                    Parametro.objects.update_or_create(clave=clave, defaults={"valor": valor, "nombre": clave})
            if anteriores != nuevos:
                from cuentas.auditoria import registrar_bitacora

                registrar_bitacora(request, "actualizar_parametros", "Parámetros", "alertas", anterior=anteriores, nuevo=nuevos)
            messages.success(request, "Parámetros guardados. Las alertas ya usan los nuevos plazos.")
            return redirect("parametros")
    else:
        form = ParametrosAlertasForm(initial=dict(zip(CLAVES_UMBRALES, obtener_umbrales())))
    return render(request, "inventario/parametros.html", {"form": form, "etiquetas": etiquetas_vencimiento(obtener_umbrales())})


@login_required
def reportes_view(request):
    """Descarga de reportes técnicos en Excel o CSV, según los permisos de cada persona."""
    usuario = request.user
    puede_productos = usuario.has_perm("inventario.view_producto")
    puede_lotes = usuario.has_perm("inventario.view_lote")
    puede_mov = usuario.has_perm("inventario.view_movimiento")
    puede_bitacora = es_administrador(usuario)
    if not (puede_productos or puede_lotes or puede_mov or puede_bitacora):
        raise PermissionDenied
    return render(request, "inventario/reportes.html", {
        "puede_productos": puede_productos, "puede_lotes": puede_lotes, "puede_mov": puede_mov,
        "puede_bitacora": puede_bitacora, "categorias": Categoria.objects.order_by("nombre"),
        "subcategorias": _subcategorias_existentes(),
    })
