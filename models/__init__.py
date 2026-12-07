"""Capa de modelos del proyecto (arquitectura por capas).

Los modelos del ORM de Django viven en ``usuarios.models``; este paquete los
re-exporta para que la estructura solicitada (``models``, ``services``,
``modules``) sea el punto de entrada de la aplicación.

Ejemplo::

    from models import Producto, Cliente, Venta
"""

from usuarios.models import (
    AccionIA,
    AIConfig,
    Categoria,
    Cliente,
    Compra,
    ConversacionIA,
    DetalleCompra,
    DetalleVenta,
    MensajeIA,
    PasswordResetToken,
    Producto,
    Rol,
    Usuario,
    Venta,
)

__all__ = [
    'AccionIA',
    'AIConfig',
    'Categoria',
    'Cliente',
    'Compra',
    'ConversacionIA',
    'DetalleCompra',
    'DetalleVenta',
    'MensajeIA',
    'PasswordResetToken',
    'Producto',
    'Rol',
    'Usuario',
    'Venta',
]
