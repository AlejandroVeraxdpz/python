
from django.contrib import admin
from django.urls import path
from usuarios import views

urlpatterns = [
    path('', views.login_view, name='home'),
    path('admin/', admin.site.urls),

    # Autenticación
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('dashboard/', views.dashboard_view, name='dashboard'),

    # Asistente IA local
    path('ia/chat/', views.ia_chat, name='ia_chat'),
    path('ia/historial/', views.ia_historial, name='ia_historial'),
    path('ia/limpiar/', views.ia_limpiar, name='ia_limpiar'),
    path('ia/feedback/', views.ia_feedback, name='ia_feedback'),
    path('ia/conversaciones/', views.ia_conversaciones, name='ia_conversaciones'),
    path('ia/conversaciones/<int:pk>/', views.ia_conversacion_detalle,
         name='ia_conversacion_detalle'),
    path('ia/conversaciones/<int:pk>/abrir/', views.ia_conversacion_abrir,
         name='ia_conversacion_abrir'),
    path('ia/conversaciones/<int:pk>/eliminar/', views.ia_conversacion_eliminar,
         name='ia_conversacion_eliminar'),
    path('ia/estado/', views.ia_estado, name='ia_estado'),
    path('ia/alertas/', views.ia_alertas, name='ia_alertas'),
    path('ia/descripcion/', views.ia_descripcion, name='ia_descripcion'),
    path('ia/facturar/', views.ia_facturar, name='ia_facturar'),

    # Categorías
    path('categorias/', views.categorias_view, name='categorias'),
    path('categorias/crear/', views.categoria_crear, name='categoria_crear'),
    path('categorias/editar/<int:pk>/', views.categoria_editar, name='categoria_editar'),
    path('categorias/eliminar/<int:pk>/', views.categoria_eliminar, name='categoria_eliminar'),

    # Productos
    path('productos/', views.productos_view, name='productos'),
    path('productos/crear/', views.producto_crear, name='producto_crear'),
    path('productos/editar/<int:pk>/', views.producto_editar, name='producto_editar'),
    path('productos/eliminar/<int:pk>/', views.producto_eliminar, name='producto_eliminar'),
    path('compras/<int:compra_id>/productos/crear/',views.producto_crear_desde_compra, name='producto_crear_desde_compra'),

    # Clientes
    path('clientes/', views.clientes_view, name='clientes'),
    path('clientes/crear/', views.cliente_crear, name='cliente_crear'),
    path('clientes/editar/<int:pk>/', views.cliente_editar, name='cliente_editar'),
    path('clientes/eliminar/<int:pk>/', views.cliente_eliminar, name='cliente_eliminar'),

    # Roles
    path('roles/', views.roles_view, name='roles'),
    path('roles/crear/', views.rol_crear, name='rol_crear'),
    path('roles/editar/<int:pk>/', views.rol_editar, name='rol_editar'),
    path('roles/eliminar/<int:pk>/', views.rol_eliminar, name='rol_eliminar'),

    # Usuarios
    path('usuarios/', views.usuarios_view, name='usuarios'),
    path('usuarios/crear/', views.usuario_crear, name='usuario_crear'),
    path('usuarios/editar/<int:pk>/', views.usuario_editar, name='usuario_editar'),
    path('usuarios/eliminar/<int:pk>/', views.usuario_eliminar, name='usuario_eliminar'),

    # Ventas
    path('ventas/', views.ventas_view, name='ventas'),
    path('ventas/crear/', views.venta_crear, name='venta_crear'),
    path('ventas/editar/<int:pk>/', views.venta_editar, name='venta_editar'),
    path('ventas/eliminar/<int:pk>/', views.venta_eliminar, name='venta_eliminar'),

    # Detalles de venta
    path('ventas/<int:pk>/detalles/', views.venta_detalles, name='venta_detalles'),
    path('ventas/<int:venta_id>/detalles/agregar/', views.detalle_crear, name='detalle_crear'),
    path('detalles/editar/<int:pk>/', views.detalle_editar, name='detalle_editar'),
    path('detalles/eliminar/<int:pk>/', views.detalle_eliminar, name='detalle_eliminar'),
    
    # ==========================================
    # COMPRAS
    # ==========================================

    path('compras/', views.compras_view, name='compras'),
    path('compras/crear/', views.compra_crear, name='compra_crear'),
    path('compras/<int:pk>/detalles/', views.compra_detalles, name='compra_detalles'),
    path('compras/<int:compra_id>/detalles/agregar/', views.detalle_compra_crear, name='detalle_compra_crear'),
    path('compras/eliminar/<int:pk>/', views.compra_eliminar, name='compra_eliminar'),

    # ==========================================
    # REPORTES Y EXPORTACIÓN
    # ==========================================

    path('reportes/', views.reportes_view, name='reportes'),
    path('reportes/inventario/', views.reporte_inventario_view,
         name='reporte_inventario'),
    path('reportes/clientes/', views.reporte_clientes_view,
         name='reporte_clientes'),

    # Descarga en PDF
    path('reportes/ventas.pdf', views.reportes_pdf,
         name='reportes_pdf'),
    path('reportes/inventario.pdf', views.reporte_inventario_pdf,
         name='reporte_inventario_pdf'),
    path('reportes/clientes.pdf', views.reporte_clientes_pdf,
         name='reporte_clientes_pdf'),
    path('ventas/<int:pk>/factura.pdf', views.factura_pdf,
         name='factura_pdf'),
    path('ventas/<int:pk>/factura/enviar/', views.factura_enviar,
         name='factura_enviar'),

    path('exportar/productos.csv', views.exportar_productos,
         name='exportar_productos'),
    path('exportar/clientes.csv', views.exportar_clientes,
         name='exportar_clientes'),
    path('exportar/ventas.csv', views.exportar_ventas,
         name='exportar_ventas'),
    path('exportar/compras.csv', views.exportar_compras,
         name='exportar_compras'),

    # Exportación Excel (.xlsx) con diseño
    path('exportar/productos.xlsx', views.exportar_productos_excel,
         name='exportar_productos_excel'),
    path('exportar/clientes.xlsx', views.exportar_clientes_excel,
         name='exportar_clientes_excel'),
    path('exportar/ventas.xlsx', views.exportar_ventas_excel,
         name='exportar_ventas_excel'),
    path('exportar/compras.xlsx', views.exportar_compras_excel,
         name='exportar_compras_excel'),
]
