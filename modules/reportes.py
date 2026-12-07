"""Casos de uso de reportes y exportaciones a Excel.

Los módulos reciben los datos ya filtrados desde las vistas y devuelven una
respuesta HTTP lista para descargar, apoyándose en ``services.excel_service``.
"""

from django.http import HttpResponse

from services import excel_service
from services.excel_service import MIME_XLSX


def _respuesta(nombre_archivo, datos):
    respuesta = HttpResponse(datos, content_type=MIME_XLSX)
    respuesta['Content-Disposition'] = (
        'attachment; filename="%s"' % nombre_archivo
    )
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta


def exportar_productos(productos):
    return _respuesta(
        'productos.xlsx', excel_service.libro_productos(productos),
    )


def exportar_clientes(clientes):
    return _respuesta(
        'clientes.xlsx', excel_service.libro_clientes(clientes),
    )


def exportar_ventas(ventas):
    return _respuesta('ventas.xlsx', excel_service.libro_ventas(ventas))


def exportar_compras(compras):
    return _respuesta('compras.xlsx', excel_service.libro_compras(compras))


def exportar_inventario(contexto):
    return _respuesta(
        'reporte_inventario.xlsx', excel_service.libro_inventario(contexto),
    )


def exportar_reporte_clientes(contexto):
    return _respuesta(
        'reporte_clientes.xlsx',
        excel_service.libro_reporte_clientes(contexto),
    )


def exportar_reporte_ventas(contexto):
    return _respuesta(
        'reporte_ventas.xlsx',
        excel_service.libro_reporte_ventas(contexto),
    )
