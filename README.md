# Homero Pet Shop

Sistema de gestión para tienda de mascotas desarrollado con Django. Incluye
inventario, ventas, compras, clientes, reportes con PDF/Excel y un asistente de
IA local (Ollama) que nunca escribe directamente en la base de datos: Django
ejecuta y audita cada acción.

## Requisitos

```bash
pip install -r requirements.txt
```

- Python 3.12+
- MySQL (XAMPP) en el puerto `3307`, base de datos `homero_petshop_db`
- Opcional: [Ollama](https://ollama.com) con el modelo `qwen2.5:3b` para el asistente

## Ejecución

El punto de entrada del proyecto es `main.py`:

```bash
python main.py                   # servidor en http://127.0.0.1:8000
python main.py migrate           # aplica migraciones
python main.py createsuperuser   # crea un administrador
python main.py test              # ejecuta las pruebas
```

También funciona el clásico `python manage.py runserver`.

## Estructura

```
homero-pet-shop-main/
├── main.py                  # Punto de entrada (runserver y comandos Django)
├── manage.py                # Compatibilidad con el comando estándar de Django
├── config/                  # Configuración: settings, URLs y WSGI
├── usuarios/                # Aplicación Django (vistas, formularios, plantillas)
│   ├── templates/           # Interfaz (HTML) con la identidad de la marca
│   ├── static/              # CSS y JavaScript
│   ├── models.py            # Modelos del ORM
│   ├── views.py             # Vistas HTTP
│   ├── forms.py             # Formularios y validaciones
│   ├── ai_engine.py         # Motor híbrido de reglas + IA local
│   └── pdf_docs.py          # Documentos PDF (reportes y facturas)
├── models/                  # Capa de modelos (re-exporta el ORM)
├── services/                # Lógica de negocio reutilizable (sin HTTP)
│   └── excel_service.py     # Generación de archivos Excel con diseño
└── modules/                 # Casos de uso por dominio
    └── reportes.py          # Exportaciones de reportes (Excel)
```

### Capas

| Capa       | Responsabilidad                                                        |
|------------|------------------------------------------------------------------------|
| `models`   | Entidades y acceso a datos. Re-exporta los modelos de `usuarios.models`. |
| `services` | Lógica reutilizable sin dependencia de HTTP (por ejemplo, Excel).       |
| `modules`  | Casos de uso que orquestan servicios y modelos y devuelven respuestas.  |
| `main.py`  | Arranque de la aplicación y ejecución de comandos de Django.            |

Ejemplo de uso de la capa de servicios:

```python
from models import Producto
from services import excel_service
from modules import reportes

productos = Producto.objects.all()
datos_xlsx = excel_service.libro_productos(productos)   # bytes del archivo
respuesta = reportes.exportar_productos(productos)      # HttpResponse lista
```

## Reportes

- **HTML**: panel ejecutivo de ventas, inventario y clientes.
- **PDF**: descarga con la identidad visual de la marca.
- **Excel (.xlsx)**: encabezado naranja, formato de moneda COP, filtros,
  filas alternas, totales y notas al pie. El reporte de ventas incluye hojas de
  resumen, ventas por día, top productos y top clientes.
- **CSV**: se conserva como alternativa de compatibilidad.
