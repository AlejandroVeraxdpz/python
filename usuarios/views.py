
import csv
import json
import logging
import time
from functools import wraps

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.signals import user_logged_in
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.db.models.functions import TruncDate
from django.views.decorators.http import require_POST
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.deletion import ProtectedError
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from . import ai_engine, ollama_client
from modules import reportes as reportes_module

from .models import (
    Categoria, Cliente, Producto, Venta, DetalleVenta,
    Rol, Usuario, Compra, DetalleCompra,
    ConversacionIA, MensajeIA
)

from .forms import (
    CategoriaForm, ClienteForm, ProductoForm,
    VentaForm, DetalleVentaForm, RolForm,
    UsuarioForm, UsuarioEditarForm,
    CompraForm, DetalleCompraForm
)

logger = logging.getLogger(__name__)


def solo_admin(view_func):
    """Permite editar/eliminar solo al rol administrador.

    El rol Empleado únicamente puede crear registros; cualquier intento de
    editar o eliminar se devuelve al módulo con un mensaje claro.
    """
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')

        if not request.user.es_administrador():
            messages.error(
                request,
                'Tu rol solo tiene permiso para crear registros. '
                'Editar y eliminar está reservado para administradores.',
            )
            anterior = request.META.get('HTTP_REFERER')
            if anterior and url_has_allowed_host_and_scheme(
                anterior, {request.get_host()}, require_https=request.is_secure()
            ):
                return redirect(anterior)
            return redirect('dashboard')

        return view_func(request, *args, **kwargs)

    return _wrapped


def _params_get(request):
    """Parámetros GET actuales sin la página, para conservar filtros."""
    return {
        clave: valor
        for clave, valor in request.GET.items()
        if clave != 'pagina' and valor
    }


def _paginas_visibles(pagina, ventana=2):
    """Ventana de números de página alrededor de la actual."""
    total = pagina.paginator.num_pages
    actual = pagina.number
    inicio = max(1, actual - ventana)
    fin = min(total, actual + ventana)
    inicio = max(1, fin - (ventana * 2))
    return range(inicio, fin + 1)


# ==========================================
# FILTROS COMPARTIDOS (listados y exportación)
# ==========================================

def _filtrar_productos(request):
    """Aplica los filtros multicriterio de productos al queryset."""
    q = request.GET.get('q', '').strip()
    categoria_id = request.GET.get('categoria', '')
    orden = request.GET.get('orden', 'id')
    precio_min = request.GET.get('precio_min', '').strip()
    precio_max = request.GET.get('precio_max', '').strip()
    estado_stock = request.GET.get('stock', '').strip()

    productos = Producto.objects.select_related(
        'categoria'
    ).all().annotate(
        valor_stock=F('stock') * F('precio')
    )

    if q:
        productos = productos.filter(
            Q(nombre__icontains=q)
            | Q(descripcion__icontains=q)
            | Q(categoria__nombre__icontains=q)
        )

    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)

    if precio_min:
        try:
            productos = productos.filter(precio__gte=float(precio_min))
        except ValueError:
            pass

    if precio_max:
        try:
            productos = productos.filter(precio__lte=float(precio_max))
        except ValueError:
            pass

    if estado_stock == 'agotado':
        productos = productos.filter(stock=0)
    elif estado_stock == 'bajo':
        productos = productos.filter(
            stock__gt=0, stock__lte=F('stock_minimo')
        )
    elif estado_stock == 'disponible':
        productos = productos.filter(stock__gt=F('stock_minimo'))

    ordenes_validos = {
        'id': 'id', '-id': '-id',
        'nombre': 'nombre', '-nombre': '-nombre',
        'precio': 'precio', '-precio': '-precio',
        'stock': 'stock', '-stock': '-stock',
    }
    return productos.order_by(ordenes_validos.get(orden, 'id'))


def _filtrar_clientes(request):
    """Aplica los filtros multicriterio de clientes al queryset."""
    q = request.GET.get('q', '').strip()
    actividad = request.GET.get('actividad', '').strip()

    clientes = Cliente.objects.all().order_by('nombre')

    if q:
        clientes = clientes.filter(
            Q(nombre__icontains=q)
            | Q(email__icontains=q)
            | Q(telefono__icontains=q)
        )

    if actividad == 'con':
        clientes = clientes.filter(ventas__isnull=False).distinct()
    elif actividad == 'sin':
        clientes = clientes.filter(ventas__isnull=True)

    return clientes


def _filtrar_ventas(request):
    """Aplica los filtros multicriterio de ventas al queryset."""
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()
    monto_min = request.GET.get('monto_min', '').strip()
    monto_max = request.GET.get('monto_max', '').strip()

    ventas = Venta.objects.select_related('cliente').all()

    if q:
        ventas = ventas.filter(
            Q(cliente__nombre__icontains=q)
            | Q(cliente__email__icontains=q)
            | Q(estado__icontains=q)
        )

    if estado:
        ventas = ventas.filter(estado__iexact=estado)

    if fecha_desde:
        ventas = ventas.filter(created_at__date__gte=fecha_desde)

    if fecha_hasta:
        ventas = ventas.filter(created_at__date__lte=fecha_hasta)

    if monto_min:
        try:
            ventas = ventas.filter(total__gte=float(monto_min))
        except ValueError:
            pass

    if monto_max:
        try:
            ventas = ventas.filter(total__lte=float(monto_max))
        except ValueError:
            pass

    return ventas.order_by('-id')


def _filtrar_compras(request):
    """Aplica los filtros multicriterio de compras al queryset."""
    q = request.GET.get('q', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()

    compras = Compra.objects.all().order_by('-id')

    if q:
        compras = compras.filter(
            Q(proveedor__icontains=q)
            | Q(numero_factura__icontains=q)
        )

    if fecha_desde:
        compras = compras.filter(created_at__date__gte=fecha_desde)

    if fecha_hasta:
        compras = compras.filter(created_at__date__lte=fecha_hasta)

    return compras


# ==========================================
# AUTENTICACIÓN
# ==========================================

def login_view(request):
    siguiente = request.POST.get('next') or request.GET.get('next') or ''
    if siguiente and not url_has_allowed_host_and_scheme(
        siguiente,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        siguiente = ''

    if request.user.is_authenticated:
        return redirect(siguiente or 'dashboard')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')
        recordar = request.POST.get('remember-me')

        usuario = authenticate(
            request,
            username=email,
            password=password
        )

        if usuario is not None:
            receptores = user_logged_in.receivers[:]

            for receptor in receptores:
                user_logged_in.disconnect(
                    dispatch_uid=receptor[0][0]
                )

            login(
                request,
                usuario,
                backend='usuarios.backends.UsuarioBackend'
            )

            request.session.set_expiry(
                1209600 if recordar else 0
            )

            return redirect(siguiente or 'dashboard')

        messages.error(
            request,
            'Credenciales incorrectas. Verifique su correo y contraseña.'
        )

    return render(request, 'usuarios/login.html', {
        'next': siguiente,
    })


@require_POST
def logout_view(request):
    logout(request)
    messages.success(request, 'Sesión cerrada correctamente.')
    return redirect('login')


@login_required(login_url='login')
def dashboard_view(request):
    inicio_mes = timezone.now().replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )

    inventario = Producto.objects.aggregate(
        unidades=Sum('stock'),
        valor=Sum(F('stock') * F('precio')),
    )

    ventas_mes_qs = Venta.objects.filter(created_at__gte=inicio_mes)
    ventas_mes = {
        'total': ventas_mes_qs.aggregate(total=Sum('total'))['total'] or 0,
        'cantidad': ventas_mes_qs.count(),
    }

    compras_mes = Compra.objects.filter(
        created_at__gte=inicio_mes
    ).aggregate(total=Sum('total'))

    contexto = {
        'total_productos': Producto.objects.count(),
        'total_categorias': Categoria.objects.count(),
        'total_clientes': Cliente.objects.count(),
        'total_ventas': Venta.objects.count(),
        'total_compras': Compra.objects.count(),
        'total_usuarios': Usuario.objects.count(),
        'total_roles': Rol.objects.count(),
        'productos_bajo_stock': Producto.objects.filter(
            stock__lte=F('stock_minimo')
        ).count(),
        'valor_inventario': inventario['valor'] or 0,
        'unidades_inventario': inventario['unidades'] or 0,
        'ventas_mes_total': ventas_mes['total'] or 0,
        'compras_mes_total': compras_mes['total'] or 0,
        'stock_critico': Producto.objects.filter(
            stock__lte=F('stock_minimo')
        ).order_by('stock')[:5],
        'ventas_recientes': Venta.objects.select_related(
            'cliente'
        ).order_by('-id')[:5],
        'insights_ia': ai_engine.obtener_insights(),
    }

    return render(request, 'usuarios/dashboard.html', contexto)


# ==========================================
# CATEGORÍAS
# ==========================================

@login_required(login_url='login')
def categorias_view(request):
    q = request.GET.get('q', '').strip()

    categorias = Categoria.objects.all().order_by('nombre')
    if q:
        categorias = categorias.filter(
            Q(nombre__icontains=q) | Q(descripcion__icontains=q)
        )

    categorias = list(categorias.annotate(num_productos=Count('productos')))

    total_productos = Producto.objects.count()
    for categoria in categorias:
        if total_productos:
            categoria.pct = round(
                (categoria.num_productos / total_productos) * 100, 1
            )
        else:
            categoria.pct = 0

    resumen = {
        'total': Categoria.objects.count(),
        'productos': total_productos,
    }

    return render(request, 'usuarios/categorias.html', {
        'categorias': categorias,
        'q': q,
        'filtros': {'q': q},
        'resumen': resumen,
    })


@login_required(login_url='login')
def categoria_crear(request):
    form = CategoriaForm(request.POST or None)

    if form.is_valid():
        form.save()
        messages.success(request, 'Categoría registrada correctamente.')
        return redirect('categorias')

    return render(request, 'usuarios/categoria_form.html', {
        'form': form,
        'titulo': 'Registrar categoría'
    })


@login_required(login_url='login')
@solo_admin
def categoria_editar(request, pk):
    categoria = get_object_or_404(Categoria, pk=pk)
    form = CategoriaForm(request.POST or None, instance=categoria)

    if form.is_valid():
        form.save()
        messages.success(request, 'Categoría actualizada correctamente.')
        return redirect('categorias')

    return render(request, 'usuarios/categoria_form.html', {
        'form': form,
        'titulo': 'Editar categoría'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def categoria_eliminar(request, pk):
    categoria = get_object_or_404(Categoria, pk=pk)

    try:
        categoria.delete()
        messages.success(request, 'Categoría eliminada correctamente.')
    except ProtectedError:
        messages.error(
            request,
            'No puedes eliminar una categoría que tiene productos asociados.'
        )

    return redirect('categorias')


# ==========================================
# PRODUCTOS
# ==========================================

@login_required(login_url='login')
def productos_view(request):
    q = request.GET.get('q', '').strip()
    categoria_id = request.GET.get('categoria', '')
    orden = request.GET.get('orden', 'id')
    precio_min = request.GET.get('precio_min', '').strip()
    precio_max = request.GET.get('precio_max', '').strip()
    estado_stock = request.GET.get('stock', '').strip()

    productos = _filtrar_productos(request)

    resumen = {
        'total': Producto.objects.count(),
        'bajo_stock': Producto.objects.filter(
            stock__lte=F('stock_minimo')
        ).count(),
        'agotados': Producto.objects.filter(stock=0).count(),
        'valor': Producto.objects.aggregate(
            valor=Sum(F('stock') * F('precio'))
        )['valor'] or 0,
    }

    paginator = Paginator(productos, 15)
    pagina = paginator.get_page(request.GET.get('pagina'))

    filtros = {
        'q': q,
        'categoria': categoria_id,
        'precio_min': precio_min,
        'precio_max': precio_max,
        'stock': estado_stock,
        'orden': orden,
    }

    return render(request, 'usuarios/productos.html', {
        'productos': pagina,
        'pagina': pagina,
        'paginas': _paginas_visibles(pagina),
        'filtros': filtros,
        'categorias': Categoria.objects.all().order_by('nombre'),
        'resumen': resumen,
    })


@login_required(login_url='login')
def producto_crear(request):
    form = ProductoForm(request.POST or None)

    if form.is_valid():
        form.save()
        messages.success(request, 'Producto registrado correctamente.')
        return redirect('productos')

    return render(request, 'usuarios/producto_form.html', {
        'form': form,
        'titulo': 'Registrar producto'
    })
    
@login_required(login_url='login')
def producto_crear_desde_compra(request, compra_id):
    compra = get_object_or_404(Compra, pk=compra_id)

    categoria_id = request.GET.get('categoria')

    form = ProductoForm(
        request.POST or None,
        initial={'categoria': categoria_id}
    )

    if form.is_valid():
        producto = form.save()

        messages.success(
            request,
            'Producto creado correctamente. Ahora puedes agregarlo a la compra.'
        )

        url = reverse(
            'detalle_compra_crear',
            kwargs={'compra_id': compra.pk}
        )

        return redirect(f'{url}?categoria={producto.categoria_id}')

    return render(request, 'usuarios/producto_form.html', {
        'form': form,
        'titulo': 'Crear producto para la compra'
    })


@login_required(login_url='login')
@solo_admin
def producto_editar(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    form = ProductoForm(request.POST or None, instance=producto)

    if form.is_valid():
        form.save()
        messages.success(request, 'Producto actualizado correctamente.')
        return redirect('productos')

    return render(request, 'usuarios/producto_form.html', {
        'form': form,
        'titulo': 'Editar producto'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def producto_eliminar(request, pk):
    producto = get_object_or_404(Producto, pk=pk)

    try:
        producto.delete()
        messages.success(request, 'Producto eliminado correctamente.')
    except ProtectedError:
        messages.error(
            request,
            'No puedes eliminar un producto que aparece en ventas.'
        )

    return redirect('productos')


# ==========================================
# CLIENTES
# ==========================================

@login_required(login_url='login')
def clientes_view(request):
    q = request.GET.get('q', '').strip()
    actividad = request.GET.get('actividad', '').strip()

    clientes = _filtrar_clientes(request)

    resumen = {
        'total': Cliente.objects.count(),
        'con_ventas': Cliente.objects.filter(ventas__isnull=False).distinct().count(),
    }
    resumen['sin_ventas'] = resumen['total'] - resumen['con_ventas']

    paginator = Paginator(clientes, 15)
    pagina = paginator.get_page(request.GET.get('pagina'))

    return render(request, 'usuarios/clientes.html', {
        'clientes': pagina,
        'pagina': pagina,
        'paginas': _paginas_visibles(pagina),
        'q': q,
        'actividad': actividad,
        'filtros': {'q': q, 'actividad': actividad},
        'resumen': resumen,
    })


@login_required(login_url='login')
def cliente_crear(request):
    form = ClienteForm(request.POST or None)

    if form.is_valid():
        form.save()
        messages.success(request, 'Cliente registrado correctamente.')
        return redirect('clientes')

    return render(request, 'usuarios/cliente_form.html', {
        'form': form,
        'titulo': 'Registrar cliente'
    })


@login_required(login_url='login')
@solo_admin
def cliente_editar(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    form = ClienteForm(request.POST or None, instance=cliente)

    if form.is_valid():
        form.save()
        messages.success(request, 'Cliente actualizado correctamente.')
        return redirect('clientes')

    return render(request, 'usuarios/cliente_form.html', {
        'form': form,
        'titulo': 'Editar cliente'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def cliente_eliminar(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)

    try:
        cliente.delete()
        messages.success(request, 'Cliente eliminado correctamente.')
    except ProtectedError:
        messages.error(
            request,
            'No puedes eliminar un cliente que tiene ventas registradas.'
        )

    return redirect('clientes')


# ==========================================
# ROLES
# ==========================================

@login_required(login_url='login')
def roles_view(request):
    q = request.GET.get('q', '').strip()

    roles = Rol.objects.all().order_by('name')
    if q:
        roles = roles.filter(name__icontains=q)

    resumen = {
        'total': Rol.objects.count(),
        'usuarios': Usuario.objects.count(),
    }

    return render(request, 'usuarios/roles.html', {
        'roles': roles,
        'q': q,
        'filtros': {'q': q},
        'resumen': resumen,
    })


@login_required(login_url='login')
def rol_crear(request):
    form = RolForm(request.POST or None)

    if form.is_valid():
        form.save()
        messages.success(request, 'Rol registrado correctamente.')
        return redirect('roles')

    return render(request, 'usuarios/rol_form.html', {
        'form': form,
        'titulo': 'Registrar rol'
    })


@login_required(login_url='login')
@solo_admin
def rol_editar(request, pk):
    rol = get_object_or_404(Rol, pk=pk)
    form = RolForm(request.POST or None, instance=rol)

    if form.is_valid():
        form.save()
        messages.success(request, 'Rol actualizado correctamente.')
        return redirect('roles')

    return render(request, 'usuarios/rol_form.html', {
        'form': form,
        'titulo': 'Editar rol'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def rol_eliminar(request, pk):
    rol = get_object_or_404(Rol, pk=pk)

    try:
        rol.delete()
        messages.success(request, 'Rol eliminado correctamente.')
    except ProtectedError:
        messages.error(
            request,
            'No puedes eliminar un rol que está asignado a usuarios.'
        )

    return redirect('roles')


# ==========================================
# USUARIOS
# ==========================================

@login_required(login_url='login')
def usuarios_view(request):
    q = request.GET.get('q', '').strip()
    rol_id = request.GET.get('rol', '').strip()

    usuarios = Usuario.objects.select_related(
        'rol'
    ).all().order_by('name')

    if q:
        usuarios = usuarios.filter(
            Q(name__icontains=q) | Q(email__icontains=q)
        )

    if rol_id:
        usuarios = usuarios.filter(rol_id=rol_id)

    resumen = {
        'total': Usuario.objects.count(),
        'admins': Usuario.objects.filter(
            rol__name__iexact='admin'
        ).count(),
    }

    paginator = Paginator(usuarios, 15)
    pagina = paginator.get_page(request.GET.get('pagina'))

    return render(request, 'usuarios/usuarios.html', {
        'usuarios': pagina,
        'pagina': pagina,
        'paginas': _paginas_visibles(pagina),
        'q': q,
        'rol_sel': rol_id,
        'filtros': {'q': q, 'rol': rol_id},
        'roles': Rol.objects.all().order_by('name'),
        'resumen': resumen,
    })


@login_required(login_url='login')
def usuario_crear(request):
    form = UsuarioForm(request.POST or None)

    if form.is_valid():
        form.save()
        messages.success(request, 'Usuario registrado correctamente.')
        return redirect('usuarios')

    return render(request, 'usuarios/usuarios_form.html', {
        'form': form,
        'titulo': 'Registrar usuario'
    })


@login_required(login_url='login')
@solo_admin
def usuario_editar(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    form = UsuarioEditarForm(request.POST or None, instance=usuario)

    if form.is_valid():
        form.save()
        messages.success(request, 'Usuario actualizado correctamente.')
        return redirect('usuarios')

    return render(request, 'usuarios/usuarios_form.html', {
        'form': form,
        'titulo': 'Editar usuario'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def usuario_eliminar(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)

    if usuario.pk == request.user.pk:
        messages.error(request, 'No puedes eliminar tu propia cuenta.')
        return redirect('usuarios')

    try:
        usuario.delete()
        messages.success(request, 'Usuario eliminado correctamente.')
    except ProtectedError:
        messages.error(
            request,
            'No se puede eliminar este usuario porque tiene registros relacionados.'
        )

    return redirect('usuarios')


# ==========================================
# VENTAS
# ==========================================

@login_required(login_url='login')
def ventas_view(request):
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()
    monto_min = request.GET.get('monto_min', '').strip()
    monto_max = request.GET.get('monto_max', '').strip()

    ventas = _filtrar_ventas(request)

    estados = sorted(
        Venta.objects.exclude(estado='').values_list(
            'estado', flat=True
        ).distinct()
    )

    resumen = {
        'total': Venta.objects.count(),
        'monto': Venta.objects.aggregate(total=Sum('total'))['total'] or 0,
        'mes': Venta.objects.filter(
            created_at__month=timezone.now().month,
            created_at__year=timezone.now().year,
        ).aggregate(total=Sum('total'))['total'] or 0,
        'filtradas': ventas.count(),
        'monto_filtrado': ventas.aggregate(total=Sum('total'))['total'] or 0,
    }

    paginator = Paginator(ventas, 15)
    pagina = paginator.get_page(request.GET.get('pagina'))

    filtros = {
        'q': q,
        'estado': estado,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'monto_min': monto_min,
        'monto_max': monto_max,
    }

    return render(request, 'usuarios/ventas.html', {
        'ventas': pagina,
        'pagina': pagina,
        'paginas': _paginas_visibles(pagina),
        'filtros': filtros,
        'estados': estados,
        'resumen': resumen,
    })


@login_required(login_url='login')
def venta_crear(request):
    form = VentaForm(request.POST or None)

    if form.is_valid():
        venta = form.save(commit=False)
        venta.total = 0
        venta.save()

        messages.success(request, 'Venta creada. Ahora agrega sus productos.')
        return redirect('venta_detalles', pk=venta.pk)

    return render(request, 'usuarios/venta_form.html', {
        'form': form,
        'titulo': 'Registrar venta'
    })


@login_required(login_url='login')
@solo_admin
def venta_editar(request, pk):
    venta = get_object_or_404(Venta, pk=pk)
    form = VentaForm(request.POST or None, instance=venta)

    if form.is_valid():
        form.save()
        messages.success(request, 'Venta actualizada correctamente.')
        return redirect('ventas')

    return render(request, 'usuarios/venta_form.html', {
        'form': form,
        'titulo': 'Editar venta'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def venta_eliminar(request, pk):
    with transaction.atomic():
        venta = get_object_or_404(
            Venta.objects.select_for_update(),
            pk=pk
        )

        detalles = list(venta.detalles.select_related('producto'))

        for detalle in detalles:
            producto = Producto.objects.select_for_update().get(
                pk=detalle.producto_id
            )
            producto.stock += detalle.cantidad
            producto.save(update_fields=['stock'])

        venta.delete()

    messages.success(request, 'Venta eliminada y stock restablecido.')
    return redirect('ventas')


# ==========================================
# DETALLES DE VENTA
# ==========================================

@login_required(login_url='login')
def venta_detalles(request, pk):
    venta = get_object_or_404(
        Venta.objects.select_related('cliente'),
        pk=pk
    )

    detalles = venta.detalles.select_related('producto').all()

    return render(request, 'usuarios/detalles_venta.html', {
        'venta': venta,
        'detalles': detalles
    })


@login_required(login_url='login')
def detalle_crear(request, venta_id):
    venta = get_object_or_404(Venta, pk=venta_id)
    form = DetalleVentaForm(request.POST or None)

    if form.is_valid():
        with transaction.atomic():
            producto_id = form.cleaned_data['producto'].pk
            producto = get_object_or_404(
                Producto.objects.select_for_update(),
                pk=producto_id
            )

            cantidad = form.cleaned_data['cantidad']

            if producto.stock < cantidad:
                form.add_error(
                    'cantidad',
                    'No hay suficiente inventario disponible.'
                )
            else:
                detalle = form.save(commit=False)
                detalle.venta = venta
                detalle.producto = producto
                detalle.precio_unitario = producto.precio
                detalle.subtotal = producto.precio * cantidad
                detalle.save()

                producto.stock -= cantidad
                producto.save(update_fields=['stock'])

                subtotal = venta.detalles.aggregate(
                    total=Sum('subtotal')
                )['total'] or 0
                venta.total = max(subtotal - (venta.descuento or 0), 0)
                venta.save(update_fields=['total'])

                messages.success(
                    request,
                    'Producto agregado a la venta correctamente.'
                )
                return redirect('venta_detalles', pk=venta.pk)

    return render(request, 'usuarios/detalle_venta_form.html', {
        'form': form,
        'venta': venta,
        'titulo': 'Agregar producto a la venta'
    })


@login_required(login_url='login')
@solo_admin
def detalle_editar(request, pk):
    detalle = get_object_or_404(
        DetalleVenta.objects.select_related('venta', 'producto'),
        pk=pk
    )
    form = DetalleVentaForm(request.POST or None, instance=detalle)

    if form.is_valid():
        with transaction.atomic():
            detalle_actual = DetalleVenta.objects.select_for_update().get(
                pk=pk
            )

            producto_anterior = Producto.objects.select_for_update().get(
                pk=detalle_actual.producto_id
            )

            producto_nuevo_id = form.cleaned_data['producto'].pk

            producto_nuevo = Producto.objects.select_for_update().get(
                pk=producto_nuevo_id
            )

            cantidad_nueva = form.cleaned_data['cantidad']

            stock_disponible = producto_nuevo.stock

            if producto_nuevo.pk == producto_anterior.pk:
                stock_disponible += detalle_actual.cantidad

            if stock_disponible < cantidad_nueva:
                form.add_error(
                    'cantidad',
                    'No hay suficiente inventario disponible.'
                )
            else:
                producto_anterior.stock += detalle_actual.cantidad

                if producto_nuevo.pk != producto_anterior.pk:
                    producto_anterior.save(update_fields=['stock'])

                producto_nuevo.stock -= cantidad_nueva
                producto_nuevo.save(update_fields=['stock'])

                detalle_actual.producto = producto_nuevo
                detalle_actual.cantidad = cantidad_nueva
                detalle_actual.precio_unitario = producto_nuevo.precio
                detalle_actual.subtotal = (
                    producto_nuevo.precio * cantidad_nueva
                )
                detalle_actual.save()

                venta = detalle_actual.venta
                subtotal = venta.detalles.aggregate(
                    total=Sum('subtotal')
                )['total'] or 0
                venta.total = max(subtotal - (venta.descuento or 0), 0)
                venta.save(update_fields=['total'])

                messages.success(
                    request,
                    'Detalle de venta actualizado correctamente.'
                )
                return redirect('venta_detalles', pk=venta.pk)

    return render(request, 'usuarios/detalle_venta_form.html', {
        'form': form,
        'venta': detalle.venta,
        'titulo': 'Editar detalle de venta'
    })


@login_required(login_url='login')
@require_POST
@solo_admin
def detalle_eliminar(request, pk):
    with transaction.atomic():
        detalle = get_object_or_404(
            DetalleVenta.objects.select_for_update(),
            pk=pk
        )

        venta = detalle.venta

        producto = Producto.objects.select_for_update().get(
            pk=detalle.producto_id
        )

        producto.stock += detalle.cantidad
        producto.save(update_fields=['stock'])

        detalle.delete()

        subtotal = venta.detalles.aggregate(
            total=Sum('subtotal')
        )['total'] or 0
        venta.total = max(subtotal - (venta.descuento or 0), 0)

        venta.save(update_fields=['total'])

    messages.success(
        request,
        'Producto retirado de la venta y stock restablecido.'
    )

    return redirect('venta_detalles', pk=venta.pk)

# ==========================================
# COMPRAS
# ==========================================

@login_required(login_url='login')
def compras_view(request):
    q = request.GET.get('q', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()

    compras = _filtrar_compras(request)

    resumen = {
        'total': Compra.objects.count(),
        'monto': Compra.objects.aggregate(total=Sum('total'))['total'] or 0,
        'mes': Compra.objects.filter(
            created_at__month=timezone.now().month,
            created_at__year=timezone.now().year,
        ).aggregate(total=Sum('total'))['total'] or 0,
        'filtradas': compras.count(),
        'monto_filtrado': compras.aggregate(total=Sum('total'))['total'] or 0,
    }

    paginator = Paginator(compras, 15)
    pagina = paginator.get_page(request.GET.get('pagina'))

    filtros = {
        'q': q,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
    }

    return render(request, 'usuarios/compras.html', {
        'compras': pagina,
        'pagina': pagina,
        'paginas': _paginas_visibles(pagina),
        'filtros': filtros,
        'resumen': resumen,
    })


@login_required(login_url='login')
def compra_crear(request):
    form = CompraForm(request.POST or None)

    if form.is_valid():
        compra = form.save(commit=False)
        compra.total = 0
        compra.save()

        messages.success(
            request,
            'Compra creada. Ahora agrega sus productos.'
        )

        return redirect('compra_detalles', pk=compra.pk)

    return render(request, 'usuarios/compra_form.html', {
        'form': form,
        'titulo': 'Registrar compra'
    })


@login_required(login_url='login')
def compra_detalles(request, pk):
    compra = get_object_or_404(Compra, pk=pk)

    detalles = compra.detalles.select_related(
        'producto',
        'producto__categoria'
    ).all()

    return render(request, 'usuarios/detalles_compra.html', {
        'compra': compra,
        'detalles': detalles
    })



@login_required(login_url='login')
def detalle_compra_crear(request, compra_id):
    compra = get_object_or_404(Compra, pk=compra_id)

    categoria_id = request.POST.get('categoria') or request.GET.get('categoria')

    form = DetalleCompraForm(
        request.POST or None,
        categoria_id=categoria_id
    )

    if form.is_valid():
        with transaction.atomic():
            producto_id = form.cleaned_data['producto'].pk

            producto = get_object_or_404(
                Producto.objects.select_for_update(),
                pk=producto_id
            )

            cantidad = form.cleaned_data['cantidad']
            precio_compra = form.cleaned_data['precio_compra']
            subtotal = precio_compra * cantidad

            detalle = form.save(commit=False)
            detalle.compra = compra
            detalle.producto = producto
            detalle.subtotal = subtotal
            detalle.save()

            producto.stock += cantidad
            producto.save(update_fields=['stock'])

            compra.total = compra.detalles.aggregate(
                total=Sum('subtotal')
            )['total'] or 0

            compra.save(update_fields=['total'])

        messages.success(
            request,
            'Producto agregado y existencias actualizadas correctamente.'
        )

        return redirect('compra_detalles', pk=compra.pk)

    return render(request, 'usuarios/detalle_compra_form.html', {
        'form': form,
        'compra': compra,
        'titulo': 'Agregar producto a la compra'
    })



@login_required(login_url='login')
@require_POST
@solo_admin
def compra_eliminar(request, pk):
    with transaction.atomic():
        compra = get_object_or_404(
            Compra.objects.select_for_update(),
            pk=pk
        )

        detalles = list(compra.detalles.select_related('producto'))

        for detalle in detalles:
            producto = Producto.objects.select_for_update().get(
                pk=detalle.producto_id
            )

            if producto.stock < detalle.cantidad:
                messages.error(
                    request,
                    f'No se puede eliminar la compra: '
                    f'el stock actual de {producto.nombre} '
                    f'es insuficiente para revertirla.'
                )
                return redirect('compras')

            producto.stock -= detalle.cantidad
            producto.save(update_fields=['stock'])

        compra.delete()

    messages.success(
        request,
        'Compra eliminada y existencias actualizadas correctamente.'
    )

    return redirect('compras')


# ==========================================
# ASISTENTE IA LOCAL
# ==========================================

LIMITE_MENSAJES = 25
LIMITE_VENTANA_SEG = 60


def _permite_mensaje(request):
    """Rate limit simple por sesión: evita abusos sin afectar el uso normal."""
    ahora = time.time()
    control = request.session.get('ia_rate') or {}
    inicio = float(control.get('inicio', 0) or 0)
    if ahora - inicio >= LIMITE_VENTANA_SEG:
        control = {'inicio': ahora, 'total': 0}
    if control.get('total', 0) >= LIMITE_MENSAJES:
        return False, control
    control['inicio'] = control.get('inicio') or ahora
    control['total'] = control.get('total', 0) + 1
    request.session['ia_rate'] = control
    return True, control


@login_required(login_url='login')
@require_POST
def ia_chat(request):
    """Procesa un mensaje del asistente IA y devuelve la respuesta en JSON."""
    permitido, control = _permite_mensaje(request)
    if not permitido:
        return JsonResponse({
            'ok': False,
            'respuesta': (
                'Estás escribiendo muy rápido. Espera un momento '
                'y vuelve a intentarlo.'
            ),
            'sugerencias': ['Ayuda', 'Resumen de la tienda'],
        }, status=429)

    try:
        payload = json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = {}

    mensaje = (payload.get('mensaje') or '').strip()

    if not mensaje:
        return JsonResponse(
            {'ok': False, 'respuesta': 'Escribe una pregunta o instrucción.'},
            status=400
        )

    if len(mensaje) > 500:
        mensaje = mensaje[:500]

    try:
        resultado = ai_engine.responder(
            mensaje,
            usuario=request.user,
            session=request.session,
        )
    except Exception:
        logger.exception('Error procesando mensaje de Homero IA')
        return JsonResponse({
            'ok': False,
            'respuesta': (
                'Ocurrió un error inesperado al procesar tu solicitud. '
                'Intenta de nuevo o reformula el mensaje.'
            ),
            'sugerencias': ['Ayuda', 'Resumen de la tienda'],
        }, status=500)

    historial = request.session.get('ia_historial', [])
    historial.append({'rol': 'usuario', 'texto': mensaje})
    historial.append({'rol': 'ia', 'texto': resultado['respuesta'][:2000]})
    request.session['ia_historial'] = historial[-40:]

    return JsonResponse({'ok': True, **resultado})


@login_required(login_url='login')
@require_POST
def ia_facturar(request):
    """Envía por correo la factura en PDF de una venta (solo administradores)."""
    from django.core.mail import EmailMessage
    from django.conf import settings

    if not request.user.es_administrador():
        return JsonResponse(
            {'ok': False, 'respuesta': 'Tu rol no tiene permiso para facturar.'},
            status=403,
        )

    try:
        payload = json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = {}

    venta_id = payload.get('venta_id')
    ventas = Venta.objects.select_related('cliente').order_by('-id')
    if venta_id:
        try:
            ventas = ventas.filter(pk=int(venta_id))
        except (TypeError, ValueError):
            return JsonResponse(
                {'ok': False, 'respuesta': 'Venta no válida.'}, status=400
            )

    venta = ventas.first()
    if not venta:
        return JsonResponse({
            'ok': False,
            'respuesta': 'No hay ventas registradas para facturar.'
        })

    destinatario = (venta.cliente.email or '').strip()
    if not destinatario:
        return JsonResponse({
            'ok': False,
            'respuesta': 'El cliente de esa venta no tiene correo registrado.'
        }, status=400)

    try:
        items = list(venta.detalles.all())
        pdf_bytes = _factura_pdf_bytes(venta, items)
        asunto = f'Factura Venta #{venta.id} - Homero Pet Shop'
        from_email = settings.EMAIL_HOST_USER or 'no-responder@homero-pet-shop.com'

        correo = EmailMessage(
            asunto,
            _factura_cuerpo_texto(venta),
            from_email,
            [destinatario],
        )
        correo.attach(
            f'factura_venta_{venta.id}.pdf', pdf_bytes, 'application/pdf',
        )
        correo.send(fail_silently=False)
    except Exception:
        logger.exception('Error al generar o enviar la factura')
        return JsonResponse({
            'ok': False,
            'respuesta': 'No se pudo enviar la factura. Intenta de nuevo más tarde.'
        }, status=500)

    return JsonResponse({
        'ok': True,
        'respuesta': (
            f'**Factura enviada correctamente**\n\n'
            f'• Para: {destinatario}\n'
            f'• Venta: #{venta.id}\n'
            f'• Total: {venta.total}\n'
            f'• Fecha: {venta.created_at.strftime("%d/%m/%Y")}\n'
            f'• Método: {venta.metodo_pago}\n'
            f'• Adjunto: factura_venta_{venta.id}.pdf'
        )
    })


def _factura_pdf_bytes(venta, items=None):
    """Genera el PDF de la factura de una venta."""
    from .pdf_docs import factura_pdf

    if items is None:
        items = list(venta.detalles.select_related('producto'))
    return factura_pdf(
        venta, items,
        cliente=venta.cliente,
        empresa='Homero Pet Shop',
    )


def _factura_cuerpo_texto(venta):
    """Cuerpo en texto plano del correo de factura."""
    return (
        f'Hola, {venta.cliente.nombre}:\n\n'
        f'Adjuntamos la factura de la venta #{venta.id} registrada en '
        f'Homero Pet Shop.\n\n'
        f'Fecha: {venta.created_at.strftime("%d/%m/%Y %H:%M")}\n'
        f'Total: {venta.total}\n'
        f'Método de pago: {venta.metodo_pago or "no registrado"}\n\n'
        f'Gracias por tu compra.\n'
        f'Homero Pet Shop'
    )


@login_required(login_url='login')
def factura_pdf(request, pk):
    """Descarga la factura de una venta en PDF."""
    venta = get_object_or_404(
        Venta.objects.select_related('cliente'), pk=pk,
    )
    datos = _factura_pdf_bytes(venta)
    return _pdf_respuesta(f'factura_venta_{venta.id}.pdf', datos)


@login_required(login_url='login')
@require_POST
def factura_enviar(request, pk):
    """Envía la factura en PDF al correo registrado del cliente."""
    from django.contrib import messages
    from django.core.mail import EmailMessage
    from django.conf import settings

    venta = get_object_or_404(
        Venta.objects.select_related('cliente'), pk=pk,
    )
    destinatario = (venta.cliente.email or '').strip()

    if not destinatario:
        messages.error(
            request,
            'Este cliente no tiene correo registrado; edita el cliente '
            'para poder enviarle la factura.',
        )
        return redirect('venta_detalles', pk=venta.pk)

    try:
        datos = _factura_pdf_bytes(venta)
        correo = EmailMessage(
            f'Factura Venta #{venta.id} - Homero Pet Shop',
            _factura_cuerpo_texto(venta),
            settings.EMAIL_HOST_USER or 'no-responder@homero-pet-shop.com',
            [destinatario],
        )
        correo.attach(
            f'factura_venta_{venta.id}.pdf', datos, 'application/pdf',
        )
        correo.send(fail_silently=False)
    except Exception:
        logger.exception('Error al enviar la factura %s', venta.pk)
        messages.error(
            request,
            'No se pudo enviar la factura. Revisa la configuración de '
            'correo del servidor e intenta de nuevo.',
        )
        return redirect('venta_detalles', pk=venta.pk)

    messages.success(
        request,
        f'Factura #{venta.id} enviada a {destinatario} con el PDF adjunto.',
    )
    return redirect('venta_detalles', pk=venta.pk)


@login_required(login_url='login')
def ia_historial(request):
    """Historial de la conversación activa (BD) con fallback a la sesión."""
    historial = []
    conversacion_id = request.session.get('ia_conversacion_id')
    if conversacion_id:
        historial = list(
            MensajeIA.objects.filter(
                conversacion_id=conversacion_id,
                usuario=request.user,
            ).order_by('id').values('id', 'rol', 'mensaje', 'intencion', 'feedback')
        )
        historial = [
            {
                'rol': h['rol'],
                'texto': h['mensaje'],
                'intencion': h['intencion'],
                'feedback': h['feedback'],
                'id': h['id'],
            }
            for h in historial
        ]

    if not historial:
        historial = request.session.get('ia_historial', [])

    return JsonResponse({'ok': True, 'historial': historial[-40:]})


@login_required(login_url='login')
@require_POST
def ia_feedback(request):
    """Guarda 👍/👎 de una respuesta para medir la calidad del asistente."""
    try:
        payload = json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = {}

    try:
        mensaje_id = int(payload.get('mensaje_id'))
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Mensaje no válido.'}, status=400)

    try:
        valor = int(payload.get('feedback'))
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Feedback no válido.'}, status=400)

    if valor not in (-1, 0, 1):
        return JsonResponse({'ok': False, 'error': 'Feedback no válido.'}, status=400)

    actualizados = MensajeIA.objects.filter(
        pk=mensaje_id, usuario=request.user, rol='ia'
    ).update(feedback=valor if valor else None)

    if not actualizados:
        return JsonResponse({'ok': False, 'error': 'Mensaje no encontrado.'}, status=404)

    return JsonResponse({'ok': True, 'feedback': valor})


@login_required(login_url='login')
def ia_conversaciones(request):
    """Lista las conversaciones guardadas del usuario."""
    conversaciones = list(
        ConversacionIA.objects.filter(usuario=request.user)
        .order_by('-updated_at')
        .values('id', 'titulo', 'updated_at')[:20]
    )
    for item in conversaciones:
        item['updated_at'] = item['updated_at'].isoformat()
    return JsonResponse({'ok': True, 'conversaciones': conversaciones})


@login_required(login_url='login')
def ia_conversacion_detalle(request, pk):
    """Mensajes de una conversación concreta del usuario."""
    conversacion = get_object_or_404(ConversacionIA, pk=pk, usuario=request.user)
    mensajes = list(
        conversacion.mensajes.order_by('id').values(
            'id', 'rol', 'mensaje', 'intencion', 'feedback',
            'confianza', 'latencia_ms', 'modelo', 'created_at'
        )[:100]
    )
    for mensaje in mensajes:
        mensaje['created_at'] = mensaje['created_at'].isoformat()
    return JsonResponse({
        'ok': True,
        'titulo': conversacion.titulo,
        'mensajes': mensajes,
    })


@login_required(login_url='login')
@require_POST
def ia_conversacion_abrir(request, pk):
    """Activa una conversación anterior para seguir escribiendo en ella."""
    conversacion = get_object_or_404(ConversacionIA, pk=pk, usuario=request.user)
    for clave in (
        'ia_contexto', 'ia_opciones', 'ia_pendiente',
        'ia_ultimo_producto',
    ):
        request.session.pop(clave, None)
    request.session['ia_conversacion_id'] = conversacion.pk
    request.session['ia_historial'] = []
    return JsonResponse({
        'ok': True,
        'id': conversacion.pk,
        'titulo': conversacion.titulo,
    })


@login_required(login_url='login')
@require_POST
def ia_conversacion_eliminar(request, pk):
    """Elimina una conversación del usuario y sus mensajes."""
    conversacion = get_object_or_404(ConversacionIA, pk=pk, usuario=request.user)
    activa = request.session.get('ia_conversacion_id') == conversacion.pk
    conversacion.delete()
    if activa:
        request.session.pop('ia_conversacion_id', None)
        request.session['ia_historial'] = []
    return JsonResponse({'ok': True, 'eliminada': pk})


@login_required(login_url='login')
def ia_estado(request):
    """Estado honesto del asistente: reglas locales y modelo Ollama."""
    config = ai_engine.obtener_config()
    modelo = getattr(config, 'modelo', '') or 'qwen2.5:3b'
    habilitado = bool(getattr(config, 'habilitado', True))

    if not habilitado:
        estado = 'reglas'
        etiqueta = 'Solo reglas locales'
    elif ollama_client.disponible(modelo, timeout=1.5):
        estado = 'listo'
        etiqueta = 'Modelo local listo'
    else:
        estado = 'sin_modelo'
        etiqueta = 'Solo reglas locales'

    return JsonResponse({
        'ok': True,
        'estado': estado,
        'etiqueta': etiqueta,
        'modelo': modelo,
        'habilitado': habilitado,
    })


@login_required(login_url='login')
@require_POST
def ia_limpiar(request):
    """Limpia el historial y el contexto, iniciando una conversación nueva."""
    for clave in (
        'ia_historial', 'ia_contexto', 'ia_opciones',
        'ia_pendiente', 'ia_ultimo_producto', 'ia_conversacion_id',
    ):
        request.session.pop(clave, None)

    return JsonResponse({'ok': True, 'respuesta': 'Chat limpiado.'})


@login_required(login_url='login')
def ia_alertas(request):
    """Alertas de inventario para el badge del widget."""
    return JsonResponse({'ok': True, **ai_engine.obtener_alertas()})


@login_required(login_url='login')
@require_POST
def ia_descripcion(request):
    """Genera una descripción comercial para el formulario de productos."""
    try:
        payload = json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = {}

    nombre = (payload.get('nombre') or '').strip()
    categoria = (payload.get('categoria') or '').strip()
    precio = payload.get('precio')
    stock = payload.get('stock')

    if not nombre:
        return JsonResponse(
            {'ok': False, 'error': 'Escribe primero el nombre del producto.'},
            status=400
        )

    try:
        precio = float(precio) if precio not in (None, '') else None
    except (TypeError, ValueError):
        precio = None

    try:
        stock = int(stock) if stock not in (None, '') else None
    except (TypeError, ValueError):
        stock = None

    descripcion = ai_engine.generar_descripcion(
        nombre,
        categoria,
        precio,
        stock,
    )

    return JsonResponse({'ok': True, 'descripcion': descripcion})


# ==========================================
# EXPORTACIÓN CSV
# ==========================================

def _csv_respuesta(nombre_archivo, encabezados, filas):
    """Construye una respuesta CSV compatible con Excel (UTF-8 con BOM)."""
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = (
        'attachment; filename="%s"' % nombre_archivo
    )
    respuesta.write('\ufeff')
    escritor = csv.writer(respuesta)
    escritor.writerow(encabezados)
    escritor.writerows(filas)
    return respuesta


def _pdf_respuesta(nombre_archivo, datos):
    """Devuelve los bytes de un PDF como descarga."""
    respuesta = HttpResponse(datos, content_type='application/pdf')
    respuesta['Content-Disposition'] = (
        'attachment; filename="%s"' % nombre_archivo
    )
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta


@login_required(login_url='login')
def exportar_productos(request):
    """Exporta productos; respeta los filtros activos del listado."""
    productos = _filtrar_productos(request)
    filas = [
        (
            p.id, p.nombre, p.categoria.nombre if p.categoria else '',
            p.precio, p.costo if p.costo is not None else '',
            p.stock, p.stock_minimo, p.valor_stock,
        )
        for p in productos
    ]
    return _csv_respuesta(
        'productos.csv',
        ['N.º', 'Producto', 'Categoría', 'Precio', 'Costo',
         'Existencias', 'Existencias mínimas', 'Valor en inventario'],
        filas,
    )


@login_required(login_url='login')
def exportar_clientes(request):
    """Exporta clientes; respeta los filtros activos del listado."""
    clientes = _filtrar_clientes(request)
    filas = [
        (c.id, c.nombre, c.email, c.telefono or '', c.direccion or '')
        for c in clientes
    ]
    return _csv_respuesta(
        'clientes.csv',
        ['N.º', 'Nombre', 'Correo', 'Teléfono', 'Dirección'],
        filas,
    )


@login_required(login_url='login')
def exportar_ventas(request):
    """Exporta ventas; respeta los filtros activos del listado."""
    ventas = _filtrar_ventas(request)
    filas = [
        (
            v.id, v.cliente.nombre if v.cliente else '',
            v.created_at.strftime('%d/%m/%Y %H:%M'),
            v.estado, v.total, v.descuento, v.metodo_pago,
        )
        for v in ventas
    ]
    return _csv_respuesta(
        'ventas.csv',
        ['N.º', 'Cliente', 'Fecha', 'Estado', 'Total',
         'Descuento', 'Método de pago'],
        filas,
    )


@login_required(login_url='login')
def exportar_compras(request):
    """Exporta compras; respeta los filtros activos del listado."""
    compras = _filtrar_compras(request)
    filas = [
        (
            c.id, c.proveedor or '', c.numero_factura or '',
            c.created_at.strftime('%d/%m/%Y %H:%M'), c.total,
        )
        for c in compras
    ]
    return _csv_respuesta(
        'compras.csv',
        ['N.º', 'Proveedor', 'Factura', 'Fecha', 'Total'],
        filas,
    )


# ==========================================
# EXPORTACIÓN EXCEL (.xlsx)
# ==========================================

@login_required(login_url='login')
def exportar_productos_excel(request):
    """Exporta productos a Excel con diseño; respeta los filtros."""
    return reportes_module.exportar_productos(_filtrar_productos(request))


@login_required(login_url='login')
def exportar_clientes_excel(request):
    """Exporta clientes a Excel con diseño; respeta los filtros."""
    return reportes_module.exportar_clientes(_filtrar_clientes(request))


@login_required(login_url='login')
def exportar_ventas_excel(request):
    """Exporta ventas a Excel con diseño; respeta los filtros."""
    return reportes_module.exportar_ventas(_filtrar_ventas(request))


@login_required(login_url='login')
def exportar_compras_excel(request):
    """Exporta compras a Excel con diseño; respeta los filtros."""
    return reportes_module.exportar_compras(_filtrar_compras(request))


# ==========================================
# REPORTES
# ==========================================

def _rango_fechas(request):
    """Devuelve (desde, hasta, etiqueta) a partir de los parámetros."""
    desde = request.GET.get('desde', '').strip()
    hasta = request.GET.get('hasta', '').strip()

    hoy = timezone.now().date()
    etiqueta = 'Personalizado'

    if not desde and not hasta:
        desde = hoy.replace(day=1).isoformat()
        hasta = hoy.isoformat()
        etiqueta = 'Mes en curso'

    return desde, hasta, etiqueta


def _datos_reporte_ventas(request):
    """Calcula el contexto del reporte de ventas (HTML y PDF)."""
    desde, hasta, etiqueta = _rango_fechas(request)

    ventas_rango = Venta.objects.all()
    if desde:
        ventas_rango = ventas_rango.filter(created_at__date__gte=desde)
    if hasta:
        ventas_rango = ventas_rango.filter(created_at__date__lte=hasta)

    compras_rango = Compra.objects.all()
    if desde:
        compras_rango = compras_rango.filter(created_at__date__gte=desde)
    if hasta:
        compras_rango = compras_rango.filter(created_at__date__lte=hasta)

    total_ventas = ventas_rango.aggregate(total=Sum('total'))['total'] or 0
    total_compras = compras_rango.aggregate(total=Sum('total'))['total'] or 0
    cantidad_ventas = ventas_rango.count()

    utilidad = total_ventas - total_compras
    ticket_promedio = (
        total_ventas / cantidad_ventas if cantidad_ventas else 0
    )

    # Ventas agrupadas por día para la gráfica.
    por_dia = list(
        ventas_rango
        .annotate(dia=TruncDate('created_at'))
        .values('dia')
        .annotate(total=Sum('total'), cantidad=Count('id'))
        .order_by('dia')
    )

    max_dia = max((float(fila['total'] or 0) for fila in por_dia), default=0)
    for fila in por_dia:
        valor = float(fila['total'] or 0)
        fila['porcentaje'] = round((valor / max_dia) * 100) if max_dia else 0
        fila['monto'] = valor

    # Top productos vendidos en el rango.
    top_productos = list(
        DetalleVenta.objects.filter(venta__in=ventas_rango)
        .values('producto__nombre')
        .annotate(
            unidades=Sum('cantidad'),
            ingreso=Sum('subtotal'),
        )
        .order_by('-ingreso')[:5]
    )

    max_producto = max(
        (float(f['ingreso'] or 0) for f in top_productos), default=0
    )
    for fila in top_productos:
        valor = float(fila['ingreso'] or 0)
        fila['ingreso_valor'] = valor
        fila['pct'] = round((valor / max_producto) * 100) if max_producto else 0

    # Top clientes por monto comprado.
    top_clientes = list(
        ventas_rango.exclude(cliente__isnull=True)
        .values('cliente__nombre')
        .annotate(total=Sum('total'), compras=Count('id'))
        .order_by('-total')[:5]
    )

    max_cliente = max(
        (float(f['total'] or 0) for f in top_clientes), default=0
    )
    for fila in top_clientes:
        valor = float(fila['total'] or 0)
        fila['total_valor'] = valor
        fila['pct'] = round((valor / max_cliente) * 100) if max_cliente else 0

    contexto = {
        'desde': desde,
        'hasta': hasta,
        'etiqueta': etiqueta,
        'total_ventas': total_ventas,
        'total_compras': total_compras,
        'utilidad': utilidad,
        'ticket_promedio': ticket_promedio,
        'cantidad_ventas': cantidad_ventas,
        'por_dia': por_dia,
        'top_productos': top_productos,
        'top_clientes': top_clientes,
        'productos_agotados': Producto.objects.filter(stock=0).count(),
        'productos_bajo_stock': Producto.objects.filter(
            stock__lte=F('stock_minimo')
        ).count(),
    }
    return contexto


@login_required(login_url='login')
def reportes_view(request):
    """Panel principal de reportes con los indicadores más importantes."""
    contexto = _datos_reporte_ventas(request)

    if request.GET.get('excel'):
        return reportes_module.exportar_reporte_ventas(contexto)

    return render(request, 'usuarios/reporte_ventas.html', contexto)


@login_required(login_url='login')
def reportes_pdf(request):
    """Descarga el reporte de ventas en PDF."""
    from .pdf_docs import reporte_ventas_pdf

    contexto = _datos_reporte_ventas(request)
    datos = reporte_ventas_pdf(contexto)
    return _pdf_respuesta('reporte_ventas.pdf', datos)


def _datos_reporte_inventario(request):
    """Calcula el contexto del reporte de inventario (HTML, CSV y PDF)."""
    q = request.GET.get('q', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    estado = request.GET.get('stock', '').strip()

    productos = Producto.objects.select_related('categoria').all()

    if q:
        productos = productos.filter(
            Q(nombre__icontains=q)
            | Q(categoria__nombre__icontains=q)
        )
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)
    if estado == 'agotado':
        productos = productos.filter(stock=0)
    elif estado == 'bajo':
        productos = productos.filter(stock__gt=0, stock__lte=F('stock_minimo'))
    elif estado == 'disponible':
        productos = productos.filter(stock__gt=F('stock_minimo'))

    productos = productos.order_by('stock', 'nombre')

    valor_total = sum(
        (p.precio or 0) * p.stock for p in productos
    )
    costo_total = sum(
        (p.costo or 0) * p.stock for p in productos
    )

    filas = []
    for p in productos:
        valor = (p.precio or 0) * p.stock
        if p.stock == 0:
            nivel = 'Agotado'
        elif p.stock <= p.stock_minimo:
            nivel = 'Bajo'
        else:
            nivel = 'Disponible'
        filas.append({
            'producto': p,
            'nivel': nivel,
            'valor': valor,
        })

    filtros = {
        'q': q,
        'categoria': categoria_id,
        'stock': estado,
    }

    return {
        'filas': filas,
        'filtros': filtros,
        'categorias': Categoria.objects.all().order_by('nombre'),
        'valor_total': valor_total,
        'costo_total': costo_total,
        'margen_total': valor_total - costo_total,
        'agotados': sum(1 for f in filas if f['nivel'] == 'Agotado'),
        'bajos': sum(1 for f in filas if f['nivel'] == 'Bajo'),
        'disponibles': sum(1 for f in filas if f['nivel'] == 'Disponible'),
    }


@login_required(login_url='login')
def reporte_inventario_view(request):
    """Reporte de inventario: valorización, rotación y alertas."""
    contexto = _datos_reporte_inventario(request)

    if request.GET.get('excel'):
        return reportes_module.exportar_inventario(contexto)

    if request.GET.get('csv'):
        datos = [
            (
                fila['producto'].id, fila['producto'].nombre,
                fila['producto'].categoria.nombre
                if fila['producto'].categoria else '',
                fila['producto'].stock, fila['producto'].stock_minimo,
                fila['producto'].precio,
                fila['producto'].costo if fila['producto'].costo else '',
                fila['valor'], fila['nivel'],
            )
            for fila in contexto['filas']
        ]
        return _csv_respuesta(
            'inventario.csv',
            ['N.º', 'Producto', 'Categoría', 'Existencias', 'Mínimo',
             'Precio', 'Costo', 'Valor', 'Nivel'],
            datos,
        )

    return render(request, 'usuarios/reporte_inventario.html', contexto)


@login_required(login_url='login')
def reporte_inventario_pdf(request):
    """Descarga el reporte de inventario en PDF."""
    from .pdf_docs import reporte_inventario_pdf as _pdf

    contexto = _datos_reporte_inventario(request)
    return _pdf_respuesta('reporte_inventario.pdf', _pdf(contexto))


def _datos_reporte_clientes(request):
    """Calcula el contexto del reporte de clientes (HTML, CSV y PDF)."""
    q = request.GET.get('q', '').strip()

    clientes = Cliente.objects.all()
    if q:
        clientes = clientes.filter(
            Q(nombre__icontains=q) | Q(email__icontains=q)
        )

    filas = []
    for cliente in clientes:
        ventas = Venta.objects.filter(cliente=cliente)
        total = ventas.aggregate(total=Sum('total'))['total'] or 0
        cantidad = ventas.count()
        ultima = ventas.order_by('-created_at').first()
        filas.append({
            'cliente': cliente,
            'compras': cantidad,
            'total': total,
            'ticket': (total / cantidad) if cantidad else 0,
            'ultima': ultima.created_at if ultima else None,
        })

    filas.sort(key=lambda f: f['total'], reverse=True)

    total_global = sum(f['total'] for f in filas)
    con_compras = sum(1 for f in filas if f['compras'] > 0)
    top = filas[:5]
    max_top = max((float(f['total']) for f in top), default=0)
    for fila in top:
        valor = float(fila['total'])
        fila['pct'] = round((valor / max_top) * 100) if max_top else 0

    return {
        'filas': filas,
        'q': q,
        'total_clientes': len(filas),
        'total_global': total_global,
        'con_compras': con_compras,
        'ticket_promedio': (total_global / con_compras) if con_compras else 0,
        'top': top,
    }


@login_required(login_url='login')
def reporte_clientes_view(request):
    """Reporte de clientes: frecuencia, valor y último contacto."""
    contexto = _datos_reporte_clientes(request)

    if request.GET.get('excel'):
        return reportes_module.exportar_reporte_clientes(contexto)

    if request.GET.get('csv'):
        datos = [
            (
                f['cliente'].id, f['cliente'].nombre, f['cliente'].email,
                f['cliente'].telefono or '', f['compras'], f['total'],
                round(float(f['ticket']), 2),
                f['ultima'].strftime('%d/%m/%Y') if f['ultima'] else '',
            )
            for f in contexto['filas']
        ]
        return _csv_respuesta(
            'clientes_reporte.csv',
            ['N.º', 'Cliente', 'Correo', 'Teléfono', 'Compras',
             'Total comprado', 'Compra promedio', 'Última compra'],
            datos,
        )

    return render(request, 'usuarios/reporte_clientes.html', contexto)


@login_required(login_url='login')
def reporte_clientes_pdf(request):
    """Descarga el reporte de clientes en PDF."""
    from .pdf_docs import reporte_clientes_pdf as _pdf

    contexto = _datos_reporte_clientes(request)
    return _pdf_respuesta('reporte_clientes.pdf', _pdf(contexto))
