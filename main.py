#!/usr/bin/env python
"""Punto de entrada de Homero Pet Shop (Django).

Ejecuta el servidor de desarrollo o cualquier comando de Django.

Uso:
    python main.py                  # servidor en 127.0.0.1:8000
    python main.py migrate          # aplica migraciones
    python main.py createsuperuser  # crea un administrador
    python main.py test             # ejecuta las pruebas

La variable de entorno ``DJANGO_SETTINGS_MODULE`` permite usar otra
configuración (por ejemplo, una base de datos SQLite para pruebas).
"""

import os
import sys


def main():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

    try:
        import django  # noqa: F401
    except ImportError as exc:
        raise ImportError(
            'Django no está instalado. Ejecuta: '
            'pip install -r requirements.txt'
        ) from exc

    from django.core.management import execute_from_command_line

    argv = sys.argv[:]
    if len(argv) == 1:
        argv = [argv[0], 'runserver', '127.0.0.1:8000']

    execute_from_command_line(argv)


if __name__ == '__main__':
    main()
