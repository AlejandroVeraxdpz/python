"""Acceso a la configuración editable de Homero IA.

Si la tabla aún no existe (por ejemplo al cargar el proyecto por primera vez)
se usan valores por defecto en memoria para no romper el arranque.
"""

from types import SimpleNamespace

VALORES_POR_DEFECTO = SimpleNamespace(
    habilitado=True,
    usar_clasificador=True,
    pulir_respuestas=False,
    modelo='qwen2.5:3b',
    temperatura=0.1,
    max_tokens=250,
    timeout_segundos=60,
)


def obtener_config():
    try:
        from .models import AIConfig
        return AIConfig.cargar()
    except Exception:
        return VALORES_POR_DEFECTO
