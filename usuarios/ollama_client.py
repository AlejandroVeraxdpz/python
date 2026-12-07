"""Cliente ligero para Ollama (sin dependencias extra).

Expone una única función principal: ``chat``. Si Ollama no está disponible,
responde ``None`` para que el motor de reglas siga funcionando.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

OLLAMA_HOST = 'http://127.0.0.1:11434'

# Circuit breaker muy simple: tras N fallos, se deja de intentar unos segundos.
_UMBRAL_FALLOS = 3
_PAUSA_SEGUNDOS = 20
_fallos = 0
_siguiente_intento = 0.0


def _pausa_activa():
    return time.monotonic() < _siguiente_intento


def _registrar_fallo():
    global _fallos, _siguiente_intento
    _fallos += 1
    if _fallos >= _UMBRAL_FALLOS:
        _siguiente_intento = time.monotonic() + _PAUSA_SEGUNDOS
        _fallos = 0


def _registrar_exito():
    global _fallos, _siguiente_intento
    _fallos = 0
    _siguiente_intento = 0.0


def modelos_instalados(timeout=2):
    """Devuelve la lista de nombres de modelos instalados, o [] si falla."""
    try:
        with urllib.request.urlopen(
            f'{OLLAMA_HOST}/api/tags', timeout=timeout
        ) as respuesta:
            datos = json.loads(respuesta.read().decode('utf-8'))
        return [m.get('name', '') for m in datos.get('models', [])]
    except Exception:
        return []


def disponible(modelo=None, timeout=2):
    modelos = modelos_instalados(timeout)
    if not modelos:
        return False
    if not modelo:
        return True
    return any(modelo == m or modelo.split(':')[0] == m.split(':')[0] for m in modelos)


def extraer_json(texto):
    """Extrae el primer objeto JSON de una respuesta que pueda tener texto around."""
    if not texto:
        return None
    limpio = texto.strip()
    limpio = re.sub(r'^```(?:json)?\s*', '', limpio)
    limpio = re.sub(r'\s*```$', '', limpio)

    try:
        return json.loads(limpio)
    except (ValueError, TypeError):
        pass

    inicio = limpio.find('{')
    fin = limpio.rfind('}')
    if inicio >= 0 and fin > inicio:
        try:
            return json.loads(limpio[inicio:fin + 1])
        except (ValueError, TypeError):
            return None
    return None


def chat(mensajes, modelo='qwen2.5:3b', temperatura=0.1, max_tokens=200,
         timeout=8, json_mode=True):
    """Llama a /api/chat. Devuelve el contenido del mensaje o None.

    ``mensajes`` es una lista de dictos {'role': 'system'|'user'|'assistant',
    'content': str}.
    """
    if _pausa_activa():
        return None

    cuerpo = {
        'model': modelo,
        'messages': mensajes,
        'stream': False,
        'keep_alive': '30m',
        'options': {
            'temperature': temperatura,
            'num_predict': max_tokens,
            'num_ctx': 2048,
        },
    }
    if json_mode:
        cuerpo['format'] = 'json'

    datos = json.dumps(cuerpo).encode('utf-8')
    peticion = urllib.request.Request(
        f'{OLLAMA_HOST}/api/chat',
        data=datos,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )

    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            resultado = json.loads(respuesta.read().decode('utf-8'))
        contenido = (resultado.get('message') or {}).get('content', '')
        _registrar_exito()
        return contenido or None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        _registrar_fallo()
        logger.warning('Ollama no respondió: %s', exc)
        return None
    except Exception:
        _registrar_fallo()
        logger.exception('Error inesperado al llamar a Ollama')
        return None
