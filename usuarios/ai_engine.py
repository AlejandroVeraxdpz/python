"""
Motor de IA para Homero Pet Shop.
Modo por defecto: LOCAL - usa solo datos de la base de datos Django.
Modo extendido: PUEDE usar conocimiento experto de mascotas desde fuentes
 estructuradas (simuladas/locales) mientras mantiene los datos reales de la BD.

NOTA: El usuario dueño ha autorizado la inclusion de conocimiento de cuidado
de mascotas desde bases de conocimiento estructuradas, manteniendo el
principio de datos reales del sistema como base principal.

Funciones principales:
    - responder(mensaje, usuario, session): procesa un mensaje del chat.
    - generar_descripcion(...): genera descripciones comerciales.
    - obtener_insights(): analisis automatico para el dashboard.
    - usar_conocimiento_externo(): activa/modula conocimiento externo.
"""

from __future__ import annotations

import ast
import logging
import math
import re
import time
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from . import ai_classifier, ollama_client
from .ai_config import obtener_config
from .models import (
    AccionIA,
    AIConfig,
    ConversacionIA,
    Categoria,
    Cliente,
    Compra,
    DetalleCompra,
    DetalleVenta,
    MensajeIA,
    Producto,
    Rol,
    Usuario,
    Venta,
)

# ==========================================
# BASE DE CONOCIMIENTO EXPERTO MASCOTAS (Estructurada/local)
# ==========================================
# Esta sección contiene conocimiento experto sobre cuidado de mascotas
# que complementa los datos reales de la base de datos Django.
# El sistema sigue priorizando los datos de la BD, pero este conocimiento
# brinda recomendaciones generales expertas cuando el usuario lo solicita
# o cuando el contexto lo requiere.

_KNOWLEDGE_BASE_LEGACY = {
    'alimentacion': {
        'perros': {
            'porcentaje_diario': '2-3% del peso corporal ideal',
            'frecuencia': '2-3 veces diario para adultos',
            'transicion': 'Cambio gradual de dieta en 7-10 días',
            'alimentos_prohibidos': [
                'chocolate', 'cafeína', 'uvas', 'pasas',
                'cebolla', 'ajo', 'xilitol', 'macadamias'
            ],
            'señales_bienestar': 'Glossy coat, good energy, consistent stool',
        },
        'gatos': {
            'obligacion_carnica': 'Sistema digestivo optimizado para proteínas animales',
            'requisitos_nutricionales': 'Taurina, araquidónico, vitamina A activa',
            'hidratacion_critica': 'Bajo umbral de sed, comida húmeda esencial',
            'alimentos_prohibidos': ['cebolla', 'ojo', 'pescado crudo excesivo'],
            'obesidad_riesgo': 'Propensos a obesidad, controlar porciones',
        },
        'general': {
            'porciones': 'Basado en peso ideal, condición corporal, edad, actividad',
            'agua_siempre': 'Acceso ilimitado a agua fresca',
            'consulta_veterinaria': 'Siempre que haya dudas sobre dieta',
        }
    },

    'salud': {
        'signos_alerta': {
            'gastrointestinales': 'Vómitos/diarréa > 24h, sangre en heces/vómitos',
            'neurologicos': 'Convulsiones, desorientación, coma',
            'respiratorios': 'Dificultad para respirar, cianosis',
            'de urgencias': 'Trauma severo, hemorragias incontrolables',
        },
        'prevencion': {
            'vacunas': 'Calendario según edad y estilo de vida',
            'desparasitacion': 'Cada 3 meses interna/externa',
            'revisiones': 'Semestrales para adultos, anuales para senior',
        },
        'primeros_socorros': 'Mantener calma, transportar al vet, NO dar medicamentos humanos',
    },

    'cuidado_general': {
        'higiene': {
            'cepillado': 'Frecuencia según raza: deweekly a diario',
            'baño': 'Según estilo de vida, raza y edad',
            'limpieza_orejas': 'Solución específica, no hisopos profundos',
        },
        'ejercicio': {
            'perros': '30 min a 2h diario, según raza/edad',
            'gatos': 'Juego interactivo 15-20 min diario',
            'enriquecimiento': 'Juguetes, rascadores, ventanas con vista',
        },
        'entorno': 'Temperatura adecuada, zona segura, identificar peligros domésticos',
    }
}


def _cargar_knowledge_base():
    """Carga el conocimiento experto desde JSON editable; usa el legado si falla."""
    import json
    from pathlib import Path

    ruta = Path(__file__).with_name('ai_knowledge.json')
    try:
        with ruta.open('r', encoding='utf-8') as archivo:
            datos = json.load(archivo)
        if isinstance(datos, dict) and datos:
            return datos
    except Exception:
        logging.getLogger(__name__).exception(
            'No se pudo cargar ai_knowledge.json; se usa la base embebida'
        )
    return _KNOWLEDGE_BASE_LEGACY


KNOWLEDGE_BASE = _cargar_knowledge_base()


def obtener_conocimiento(tema, sub_tema=None, punto=None):
    """
    Obtiene conocimiento experto de la base de datos estructurada.
    
    Args:
        tema: Categoría principal ('alimentacion', 'salud', 'cuidado_general')
        sub_tema: Subcategoría ('perros', 'gatos', 'general', etc.)
        punto: Punto específico dentro de la subestructura
    
    Returns:
        Dict o str con el conocimiento solicitado, o None si no existe
    """
    tema_data = KNOWLEDGE_BASE.get(tema)
    if not tema_data:
        return None
    
    if sub_tema:
        sub_data = tema_data.get(sub_tema)
        if not sub_data:
            return None
        
        if punto is not None:
            return sub_data.get(punto)
        return sub_data
    
    return tema_data


def enriquecer_respuesta_producto(producto, consulta_usuario=""):
    """
    Enriquece la información de un producto con conocimiento experto de mascotas.
    
    Args:
        producto: Objeto Producto de la BD Django
        consulta_usuario: El mensaje original del usuario
    
    Returns:
        List de diccionarios con información enriquecida para mostrar al usuario
    """
    nombre_lower = producto.nombre.lower()
    categoria_nombre = (producto.categoria.nombre.lower() if producto.categoria else '')
    
    enlaces_enriquecimiento = []
    
    # 1. Si es producto de alimentación
    if any(k in nombre_lower or k in categoria_nombre 
           for k in ['alimento', 'comida', 'racion', 'complemento', 'vitamin', 'suplement']):
        
        # Determinar tipo de mascota desde el nombre
        es_perro = any(p in nombre_lower for p in ['perro', 'canino', 'dog'])
        es_gato = any(p in nombre_lower for p in ['gato', 'felino', 'cat'])
        
        if es_perro:
            # Conocimiento para perros
            info = obtener_conocimiento('alimentacion', 'perros')
            if info:
                # Agregar recomendación sobre porciones
                porc = info.get('porcentaje_diario', '2-3% peso corporal')
                alimentos_proh = info.get('alimentos_prohibidos', [])
                
                enlaces_enriquecimiento.append({
                    'tipo': 'nutricion',
                    'titulo': f'🐕 Recomendación nutricional: {producto.nombre}',
                    'contenido': (
                        f'• Porción diaria recomendada: {porc}\n'
                        f'• Consejo: Transición gradual si cambia de alimento\n'
                        f'• Alimentos prohibidos: {", ".join(alimentos_proh[:4])}...'
                    ),
                    'accion': 'Ver porciones ideales según peso'
                })
                
                # Agregar alerta de alimentos prohibidos si el producto los contiene
                # (simulación - en realidad revisaría ingredientes)
                if any(p in producto.descripcion.lower() or False for p in alimentos_proh[:2]):
                    enlaces_enriquecimiento.append({
                        'tipo': 'alerta',
                        'titulo': '⚠️ Revisar ingredientes',
                        'contenido': 'Verificar que el alimento no contiene sustancias prohibidas para perros',
                        'accion': 'Consultar lista completa de ingredientes'
                    })
        
        elif es_gato:
            info = obtener_conocimiento('alimentacion', 'gatos')
            if info:
                requisitos = info.get('requisitos_nutricionales', 'taurina y proteína animal')
                hidratacion = info.get('hidratacion_critica', 'esencial')
                
                enlaces_enriquecimiento.append({
                    'tipo': 'nutricion',
                    'titulo': f'🐱 Recomendación nutricional: {producto.nombre}',
                    'contenido': (
                        f'• Este alimento cubre: {requisitos}\n'
                        f'• ¡Importante! {hidratacion} para gatos\n'
                        f'• Control de porciones estricto para evitar obesidad'
                    ),
                    'accion': 'Ver necesidades nutricionales felinas'
                })
        
        # Consejos generales de alimentación
        enlaces_enriquecimiento.append({
            'tipo': 'consejo_general',
            'titulo': '💡 Consejos de alimentación',
            'contenido': (
                f'• Agua fresca siempre disponible\n'
                f'• Transiciones dietéticas graduales (7-10 días)\n'
                f'• Consultar veterinario para dieta específica\n'
                f'• Monitorear peso y condición corporal'
            ),
            'accion': 'Guía de alimentación saludable'
        })
    
    # 2. Si es producto de salud/suplementos
    if any(k in nombre_lower for k in ['vitamina', 'suplemento', 'salud', 'despar', 'desparas']):
        enlaces_enriquecimiento.append({
            'tipo': 'salud',
            'titulo': f'💊 Información de salud: {producto.nombre}',
            'contenido': (
                f'• Consulte siempre con veterinario antes de administrar\n'
                f'• Dosificación según peso y condición del paciente\n'
                f'• Monitorear reacciones adversas\n'
                f'• No automedique a su mascota'
            ),
            'accion': 'Consultar profesional veterinario'
        })
    
    # 3. Si es producto de higiene/cuidado
    if any(k in nombre_lower for k in ['shampoo', 'arena', 'higiene', 'cepillo', 'accesorio', 'juguete']):
        # Determinar tipo
        if 'shampoo' in nombre_lower or 'jabón' in nombre_lower:
            enlaces_enriquecimiento.append({
                'tipo': 'higiene',
                'titulo': f'🛁 Cuidado con {producto.nombre}',
                'contenido': (
                    f'• Usar productos específicos para mascotas\n'
                    f'• No usar productos humanos (pH diferente)\n'
                    f'• Enjuagar bien después del uso\n'
                    f'• Observar reacciones alérgicas'
                ),
                'accion': 'Técnicas de higiene segura'
            })
        elif 'arena' in nombre_lower:
            enlaces_enriquecimiento.append({
                'tipo': 'higiene',
                'titulo': f'🏠 Caja de arena: {producto.nombre}',
                'contenido': (
                    f'• Mantener limpia diariamente\n'
                    f'• Cambiar completamente cada 2-3 semanas\n'
                    f'• Observar cambios en hábitos de uso\n'
                    f'• Tipo de arena según preferencia del gato'
                ),
                'accion': 'Mantenimiento de caja de arena'
            })
        elif 'juguete' in nombre_lower or 'mordedor' in nombre_lower:
            enlaces_enriquecimiento.append({
                'tipo': 'seguridad',
                'titulo': f'🎾 Seguridad: {producto.nombre}',
                'contenido': (
                    f'• Verificar que no tenga piezas pequeñas desprendibles\n'
                    f'• Supervisar el juego inicialmente\n'
                    f'• Reemplazar cuando esté dañado\n'
                    f'• Apto para tamaño de mascota'
                ),
                'accion': 'Revisar seguridad del juguete'
            })
        else:
            # Cuidado general
            info = obtener_conocimiento('cuidado_general')
            if info:
                consejos = info.get('higiene', {})
                if consejos:
                    lista_consejos = '; '.join([
                        f"{k}: {v}" for k, v in list(consejos.items())[:2]
                    ])
                    enlaces_enriquecimiento.append({
                        'tipo': 'consejo_general',
                        'titulo': '💡 Cuidado general',
                        'contenido': f'Higiene: {lista_consejos}',
                        'accion': 'Guía de cuidados'
                    })
    
    # 4. Si el usuario hizo una consulta general sobre mascotas
    if consulta_usuario:
        # Detectar intención de aprendizaje/cuidado
        consulta_lower = consulta_usuario.lower()
        
        if any(p in consulta_lower for p in ['cuidado', 'higiene', 'baño', 'cepillar']):
            info = obtener_conocimiento('cuidado_general')
            if info:
                consejos = info.get('higiene', {})
                if consejos:
                    enlaces_enriquecimiento.append({
                        'tipo': 'consejo_general',
                        'titulo': '💡 Consejos de cuidado',
                        'contenido': ' | '.join([f"{k}: {v}" for k, v in consejos.items()]),
                        'accion': 'Guía completa de higiene'
                    })
        
        if any(p in consulta_lower for p in ['alimentar', 'comer', 'dieta', 'comida']):
            # Ya se manejó arriba, pero agregar recordatorio
            if not any(e['tipo'] == 'nutricion' for e in enlaces_enriquecimiento):
                enlaces_enriquecimiento.append({
                    'tipo': 'nutricion',
                    'titulo': '📋 Consejos de alimentación',
                    'contenido': (
                        '• Portiones según peso y actividad\n'
                        '• Alimentos prohibidos para mascotas\n'
                        '• Agua siempre disponible\n'
                        '• Transiciones graduales'
                    ),
                    'accion': 'Guía de nutrición balanceada'
                })
    
    return enlaces_enriquecimiento


def usar_conocimiento_externo(activar=True):
    """
    Activa o desactiva el uso de conocimiento externo en las respuestas.
    
    Args:
        activar: True para incluir conocimiento experto, False para modo solo BD
    
    Returns:
        Bool indicando el estado actual
    """
    global _USAR_CONOCIMIENTO_EXT
    _USAR_CONOCIMIENTO_EXT = activar
    return activar


# Estado global
_USAR_CONOCIMIENTO_EXT = True  # Activado por defecto (dueño lo autorizó)


def obtener_estadisticas_conocimiento():
    """
    Retorna estadísticas sobre el uso del conocimiento externo.
    Útil para reporte y monitoreo.
    """
    total_categorias = len(KNOWLEDGE_BASE)
    total_temas = sum(len(v) for v in KNOWLEDGE_BASE.values())
    puntos_totales = 0
    for v in KNOWLEDGE_BASE.values():
        for k2 in v.values():
            if isinstance(k2, dict):
                puntos_totales += len([k for k in k2.keys() if not k.startswith('_')])
    
    return {
        'total_categorias': total_categorias,
        'total_temas_estructurados': total_temas,
        'puntos_conocimiento': puntos_totales,
        'conocimiento_activado': _USAR_CONOCIMIENTO_EXT,
        'fuente': 'Base estructurada local (sin internet)'
    }


def obtener_precio_producto(nombre_producto):
    """
    Obtiene el precio exacto de un producto desde la base de datos.
    
    Esta función SIEMPRE usa la base de datos Django, independientemente de
    la configuración de fuentes de datos (internet/BBDD combinada).
    
    Args:
        nombre_producto: Nombre o parte del nombre del producto a buscar
    
    Returns:
        Dict con el precio y detalles del producto, o None si no se encuentra
    """
    from django.db.models import Q
    
    # Buscar productos que coincidan con el nombre (búsqueda parcial, case-insensitive)
    productos = Producto.objects.filter(
        Q(nombre__icontains=nombre_producto) | Q(descripcion__icontains=nombre_producto)
    )[:5]  # Limitamos a 5 resultados máximo
    
    if not productos:
        return None
    
    # Si hay un solo resultado exacto, retornarlo
    if len(productos) == 1:
        p = productos[0]
        return {
            'exito': True,
            'producto': p.nombre,
            'precio': str(p.precio),
            'costo': str(p.costo) if p.costo is not None else 'No registrado',
            'stock': p.stock,
            'categoria': p.categoria.nombre if p.categoria else 'Sin categoría',
            'descripcion': p.descripcion or 'Sin descripción',
        }
    
    # Si hay múltiples resultados, retornarlos todos
    resultados = []
    for p in productos:
        resultados.append({
            'exito': True,
            'producto': p.nombre,
            'precio': str(p.precio),
            'stock': p.stock,
            'categoria': p.categoria.nombre if p.categoria else 'Sin categoría',
        })
    
    return {
        'exito': True,
        'resultados': resultados,
        'mensaje': f'Se encontraron {len(resultados)} productos similares a "{nombre_producto}"'
    }


logger = logging.getLogger(__name__)

UMBRAL_STOCK_BAJO = 5

# ==========================================
# PERMISOS POR ROL
# ==========================================

PERMISOS_POR_ROL = {
    'admin': {'*'},
    'administrador': {'*'},
    'vendedor': {
        'consultar', 'vender', 'crear_cliente', 'descripcion', 'deshacer',
    },
    'empleado': {
        'consultar', 'descripcion', 'producto', 'categoria',
        'crear_cliente', 'vender', 'compra', 'deshacer',
    },
}

PERMISOS_BASE = {'consultar', 'descripcion'}

MENSAJES_PERMISO = {
    'producto': 'modificar el inventario',
    'precio': 'cambiar precios',
    'eliminar': 'eliminar registros',
    'usuario': 'crear usuarios',
    'cliente': 'crear clientes',
    'compra': 'registrar compras',
    'venta': 'registrar ventas',
    'categoria': 'crear categorías',
    'deshacer': 'deshacer acciones',
}

MENSAJE_SIN_EDICION = (
    'Por seguridad, la IA no puede editar ni eliminar registros. '
    'Puedes hacerlo manualmente desde el módulo correspondiente. '
    'Sí puedo ayudarte a consultar, crear, vender o registrar compras.'
)


def _respuesta_sin_edicion():
    return _r(MENSAJE_SIN_EDICION, [
        'Ver productos', 'Resumen de la tienda', 'Ayuda',
    ])

# Palabras que no aportan al momento de identificar un producto o cliente.
STOPWORDS = {
    'a', 'al', 'algo', 'algun', 'alguna', 'algunas', 'algunos', 'ano', 'anos',
    'aqui', 'asi', 'ayer', 'baja', 'bajas', 'bajo', 'bajos', 'bien', 'buena',
    'buenas', 'bueno', 'buenos', 'busca', 'buscar', 'cambia', 'cambiar',
    'categoria', 'categorias', 'cliente', 'clientes', 'como', 'compra',
    'comprar', 'compras', 'con', 'cual', 'cuales', 'cuanta', 'cuantas',
    'cuanto', 'cuantos', 'cuenta', 'dame', 'de', 'debo', 'del', 'dias',
    'dime', 'disponible', 'disponibles', 'el', 'elimina', 'eliminar', 'en',
    'entonces', 'es', 'esa', 'ese', 'eso', 'esta', 'estan', 'este', 'esto',
    'estos', 'favor', 'fue', 'genera', 'generar', 'gracias', 'ha', 'hacer',
    'han', 'hay', 'haz', 'hoy', 'ia', 'info', 'informacion', 'inventario',
    'la', 'las', 'le', 'les', 'lista', 'listar', 'lo', 'los', 'mas', 'me',
    'mejor', 'mejores', 'menos', 'mi', 'mis', 'modifica', 'modificar',
    'muestra', 'muestrame', 'muchas', 'mucho', 'muchos', 'necesito', 'negocio',
    'no', 'nueva', 'nuevo', 'o', 'ok', 'opciones', 'para', 'pero', 'poco',
    'pocos', 'podrias', 'pon', 'poner', 'por', 'precio', 'precios', 'producto',
    'productos', 'puedes', 'que', 'quien', 'quiero', 'recomienda',
    'recomendaciones', 'redacta', 'redactar', 'resumen', 'se', 'ser', 'si',
    'sin', 'sistema', 'sobre', 'son', 'su', 'sus', 'tal', 'te', 'tiene',
    'tienen', 'tienda', 'todo', 'todos', 'top', 'tu', 'tus', 'ultima',
    'ultimas', 'ultimo', 'ultimos', 'un', 'una', 'unas', 'uno', 'unos',
    'vale', 'vende', 'vender', 'venta', 'ventas', 'ver', 'y', 'ya',
}

# Palabras que suelen acompanar al producto y no son nombres de clientes.
PALABRAS_NO_CLIENTE = {
    'perro', 'perros', 'gato', 'gatos', 'mascota', 'mascotas', 'cachorro',
    'cachorros', 'animal', 'animales', 'consumidor', 'final', 'mostrador',
    'general', 'cliente', 'senor', 'senora',
}

PALABRAS_NUMERO = {
    'un': 1, 'una': 1, 'uno': 1, 'dos': 2, 'tres': 3, 'cuatro': 4,
    'cinco': 5, 'seis': 6, 'siete': 7, 'ocho': 8, 'nueve': 9, 'diez': 10,
    'once': 11, 'doce': 12, 'trece': 13, 'catorce': 14, 'quince': 15,
    'dieciseis': 16, 'diecisiete': 17, 'dieciocho': 18, 'diecinueve': 19,
    'veinte': 20, 'veintiuno': 21, 'veintidos': 22, 'veintitres': 23,
    'veinticuatro': 24, 'veinticinco': 25, 'treinta': 30, 'cuarenta': 40,
    'cincuenta': 50, 'cien': 100, 'ciento': 100,
}


# ==========================================
# UTILIDADES DE TEXTO Y FORMATO
# ==========================================

def normalizar(texto):
    """Minusculas, sin tildes y con espacios simples."""
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    texto = texto.lower()
    texto = re.sub(r'[^a-z0-9@._+\-\s]', ' ', texto)
    return re.sub(r'\s+', ' ', texto).strip()


def _tokenizar(texto):
    return re.findall(r'[a-z0-9]+', normalizar(texto))


def _limpiar(valor):
    return re.sub(r'\s+', ' ', str(valor or '')).strip(' .,;:"\'')


def _parse_numero(valor):
    """Convierte '1.500,50', '1,500.50', '25000' o '$ 25.000' a Decimal."""
    if valor is None:
        return None

    limpio = str(valor).strip().replace('$', '').replace(' ', '')
    if not limpio:
        return None

    if ',' in limpio and '.' in limpio:
        if limpio.rfind(',') > limpio.rfind('.'):
            limpio = limpio.replace('.', '').replace(',', '.')
        else:
            limpio = limpio.replace(',', '')
    elif ',' in limpio:
        partes = limpio.split(',')
        if len(partes) == 2 and len(partes[1]) == 3 and len(partes[0]) <= 3:
            limpio = limpio.replace(',', '')
        else:
            limpio = limpio.replace(',', '.')
    elif '.' in limpio:
        # En formato colombiano "20.000" significa veinte mil.
        if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', limpio):
            limpio = limpio.replace('.', '')
        elif limpio.count('.') > 1:
            limpio = limpio.replace('.', '')

    try:
        return Decimal(limpio)
    except (InvalidOperation, ValueError):
        return None


def _cantidad(texto_norm):
    """Extrae una cantidad entera (digitos o palabras) de un texto.

    Cuando hay varios numeros se toma el ultimo, porque en frases como
    "10 Alimento a 20000 y 5 Juguete" la cantidad del segundo producto
    es la que aparece inmediatamente antes de su nombre.
    """
    numeros = re.findall(r'\b(\d+)\b', texto_norm)
    if numeros:
        return int(numeros[-1])

    patron = r'\b(' + '|'.join(
        sorted(PALABRAS_NUMERO, key=len, reverse=True)
    ) + r')\b'
    coincidencias = re.findall(patron, texto_norm)
    if coincidencias:
        return PALABRAS_NUMERO[coincidencias[-1]]

    return None


def _formatear_moneda(valor):
    """Formato monetario colombiano: $17.290.100,00."""
    try:
        valor = Decimal(valor)
    except (InvalidOperation, TypeError, ValueError):
        valor = Decimal('0')
    negativo = valor < 0
    absoluto = abs(valor)
    miles, _, dec = f'{absoluto:,.2f}'.partition('.')
    miles = miles.replace(',', '.')
    return f'{"-" if negativo else ""}${miles},{dec}'


def _fecha_corta(fecha):
    if not fecha:
        return 'sin fecha'
    return timezone.localtime(fecha).strftime('%d/%m/%Y %H:%M')


def _r(respuesta, sugerencias=None, tipo='texto', tabla=None, grafica=None):
    resultado = {
        'respuesta': respuesta,
        'sugerencias': sugerencias or [],
        'tipo': tipo,
    }
    if tabla:
        resultado['tabla'] = tabla
    if grafica:
        resultado['grafica'] = grafica
    return resultado


def _coincide(texto, patron):
    return re.search(patron, texto, re.IGNORECASE) is not None


# ==========================================
# PERMISOS POR ROL
# ==========================================

def _permisos_usuario(usuario):
    """Devuelve el conjunto de permisos del usuario segun su rol."""
    if usuario is None:
        return set()

    try:
        if usuario.es_administrador():
            return {'*'}
    except Exception:
        logger.debug('No se pudo evaluar es_administrador', exc_info=True)

    rol = getattr(usuario, 'rol', None)
    nombre_rol = (getattr(rol, 'name', '') or '').strip().lower()
    return set(PERMISOS_POR_ROL.get(nombre_rol, PERMISOS_BASE))


def _puede(usuario, permiso):
    permisos = _permisos_usuario(usuario)
    return '*' in permisos or permiso in permisos


def _respuesta_permiso(permiso):
    accion = MENSAJES_PERMISO.get(permiso, 'realizar esta acción')
    return _r(
        f'🔒 Tu rol no tiene permiso para {accion}.\n'
        'Pídele a un administrador que habilite el permiso o usa una consulta.',
        ['Ayuda', 'Resumen de la tienda', '¿Qué productos tienen bajo stock?'],
    )


# ==========================================
# MONTOS EN LENGUAJE NATURAL
# ==========================================

MULTIPLICADORES_MONTO = {
    'mil': Decimal('1000'),
    'k': Decimal('1000'),
    'm': Decimal('1000000'),
    'mm': Decimal('1000000'),
    'millon': Decimal('1000000'),
    'millones': Decimal('1000000'),
    'mll': Decimal('1000000'),
}


def _numero_en_palabras(texto_norm):
    """Convierte expresiones simples como 'treinta y cinco' en 35."""
    total = 0
    encontrado = False

    for token in _tokenizar(texto_norm):
        if token == 'y':
            continue
        if token in PALABRAS_NUMERO:
            total += PALABRAS_NUMERO[token]
            encontrado = True
        elif encontrado:
            break

    return total if encontrado else None


def _monto(texto):
    """Extrae un monto soportando '25 mil', '25k', '1.5M' y '$25.000'."""
    if texto is None:
        return None

    texto_norm = normalizar(texto)

    coincidencia = re.search(
        r'(?<![\w.])(\d+(?:[.,]\d+)?)\s*'
        r'(mil|k|mm|millones|millon|mll|m)\b',
        texto_norm,
    )
    if coincidencia:
        base = _parse_numero(coincidencia.group(1))
        if base is not None:
            return base * MULTIPLICADORES_MONTO[coincidencia.group(2)]

    coincidencia = re.search(
        r'\b([a-z]+(?:\s+y\s+[a-z]+)?)\s+mil\b',
        texto_norm,
    )
    if coincidencia:
        base = _numero_en_palabras(coincidencia.group(1))
        if base:
            return Decimal(base) * Decimal('1000')

    coincidencia = re.search(
        r'(?<![\w.])(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|'
        r'\d+(?:[.,]\d+)?)(?!\w)',
        texto_norm,
    )
    if coincidencia:
        return _parse_numero(coincidencia.group(1))

    base = _numero_en_palabras(texto_norm)
    return Decimal(base) if base else None


def _monto_tras(texto, palabras=('precio', 'costo', 'a', 'por')):
    """Busca un monto despues de palabras clave (precio, costo, a, por)."""
    patron = (
        r'\b(?:' + '|'.join(palabras) + r')\s*(?:de|:)?\s*'
        r'(\$?\s*(?:\d+(?:[.,]\d+)?\s*(?:mil|k|m|mm|millon(?:es)?|mll)\b|'
        r'\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?))'
    )
    coincidencia = re.search(patron, normalizar(texto))
    if not coincidencia:
        return None
    return _monto(coincidencia.group(1))


METODOS_PAGO = ('efectivo', 'tarjeta', 'transferencia', 'nequi', 'daviplata')


def _metodo_pago(texto_norm):
    for metodo in METODOS_PAGO:
        if re.search(r'\b' + metodo + r'\b', texto_norm):
            return metodo
    return 'efectivo'


def _descuento_solicitado(texto_norm, subtotal):
    """Calcula un descuento por valor fijo o porcentaje."""
    porcentaje = re.search(
        r'\bdescuento\s*(?:de|:)?\s*(\d+(?:[.,]\d+)?)\s*%',
        texto_norm,
    )
    if porcentaje:
        valor = _parse_numero(porcentaje.group(1)) or Decimal('0')
        return (Decimal(subtotal) * valor / Decimal('100')).quantize(
            Decimal('0.01')
        )

    fijo = _monto_tras(texto_norm, ('descuento',))
    if fijo is None:
        return Decimal('0')
    return min(Decimal(fijo), Decimal(subtotal))


def _quitar_spans(texto, spans):
    """Elimina del texto las posiciones ocupadas por nombres de productos."""
    if not spans:
        return texto

    partes = []
    cursor = 0
    for inicio, fin in sorted(spans):
        if inicio < cursor:
            continue
        partes.append(texto[cursor:inicio])
        partes.append(' ')
        cursor = fin
    partes.append(texto[cursor:])
    return re.sub(r'\s+', ' ', ''.join(partes)).strip()



# ==========================================
# AUDITORIA Y DESHACER
# ==========================================

def _datos_producto(producto):
    return {
        'id': producto.pk,
        'nombre': producto.nombre,
        'descripcion': producto.descripcion,
        'precio': str(producto.precio),
        'costo': str(producto.costo) if producto.costo is not None else None,
        'stock': producto.stock,
        'stock_minimo': producto.stock_minimo,
        'lead_time_dias': producto.lead_time_dias,
        'imagen_url': producto.imagen_url,
        'categoria_id': producto.categoria_id,
    }


def _datos_cliente(cliente):
    return {
        'id': cliente.pk,
        'nombre': cliente.nombre,
        'email': cliente.email,
        'telefono': cliente.telefono,
        'direccion': cliente.direccion,
    }


def _registrar_accion(
    usuario,
    tipo,
    resumen,
    entidad='',
    entidad_id=None,
    antes=None,
    despues=None,
    reversible=True,
):
    """Guarda una accion de la IA para auditoria y posible deshacer."""
    try:
        return AccionIA.objects.create(
            usuario=usuario,
            tipo=tipo,
            resumen=resumen[:255],
            entidad=entidad,
            entidad_id=entidad_id,
            datos_antes=antes,
            datos_despues=despues,
            reversible=reversible,
        )
    except Exception:
        logger.exception('No se pudo registrar la accion de Homero IA')
        return None


def _deshacer_ultima_accion(usuario):
    if not _puede(usuario, 'deshacer'):
        return _respuesta_permiso('deshacer')

    acciones = AccionIA.objects.filter(reversible=True, deshecha=False)
    if not _puede(usuario, 'eliminar'):
        # Los roles limitados solo deshacen sus propias acciones.
        acciones = acciones.filter(usuario=usuario)

    accion = acciones.first()
    if not accion:
        return _r(
            'No hay acciones recientes que pueda deshacer.',
            ['Resumen de la tienda', 'Ayuda'],
        )

    try:
        with transaction.atomic():
            _revertir_accion(accion)
            accion.deshecha = True
            accion.save(update_fields=['deshecha'])
    except Exception as exc:
        logger.exception('No se pudo deshacer la accion IA %s', accion.pk)
        return _r(
            f'❌ No pude deshacer **{accion.resumen}**: {exc}',
            ['Resumen de la tienda'],
        )

    return _r(
        f'↩️ **Acción deshecha:** {accion.resumen}\n'
        'Los datos volvieron al estado anterior.',
        ['Resumen de la tienda', 'Ver productos'],
    )


def _revertir_accion(accion):
    datos = accion.datos_antes or {}
    despues = accion.datos_despues or {}
    tipo = accion.tipo

    if tipo == 'producto_creado':
        Producto.objects.filter(pk=accion.entidad_id).delete()
        return

    if tipo == 'producto_actualizado':
        producto = Producto.objects.filter(pk=accion.entidad_id).first()
        if not producto:
            raise ValueError('el producto ya no existe')
        for campo in (
            'nombre', 'descripcion', 'precio', 'costo', 'stock',
            'stock_minimo', 'lead_time_dias', 'imagen_url',
        ):
            if campo in datos:
                setattr(producto, campo, datos[campo])
        producto.save()
        return

    if tipo == 'producto_eliminado':
        categoria = Categoria.objects.filter(
            pk=datos.get('categoria_id')
        ).first()
        if not categoria:
            raise ValueError('la categoría del producto ya no existe')
        Producto.objects.create(
            pk=datos.get('id'),
            nombre=datos.get('nombre'),
            descripcion=datos.get('descripcion'),
            precio=datos.get('precio'),
            costo=datos.get('costo'),
            stock=datos.get('stock') or 0,
            stock_minimo=datos.get('stock_minimo') or 5,
            lead_time_dias=datos.get('lead_time_dias') or 7,
            imagen_url=datos.get('imagen_url'),
            categoria=categoria,
        )
        return

    if tipo == 'stock_movido':
        producto = Producto.objects.filter(pk=accion.entidad_id).first()
        if not producto:
            raise ValueError('el producto ya no existe')
        producto.stock = datos.get('stock', producto.stock)
        producto.save(update_fields=['stock'])
        return

    if tipo == 'cliente_creado':
        Cliente.objects.filter(pk=accion.entidad_id).delete()
        return

    if tipo == 'cliente_eliminado':
        Cliente.objects.create(
            pk=datos.get('id'),
            nombre=datos.get('nombre'),
            email=datos.get('email'),
            telefono=datos.get('telefono'),
            direccion=datos.get('direccion'),
        )
        return

    if tipo == 'categoria_creada':
        Categoria.objects.filter(pk=accion.entidad_id).delete()
        return

    if tipo == 'venta_creada':
        venta = Venta.objects.filter(pk=accion.entidad_id).first()
        if venta:
            for item in despues.get('items', []):
                Producto.objects.filter(pk=item['producto_id']).update(
                    stock=F('stock') + item['cantidad']
                )
            venta.delete()
        return

    if tipo == 'compra_creada':
        compra = Compra.objects.filter(pk=accion.entidad_id).first()
        if compra:
            for item in despues.get('items', []):
                Producto.objects.filter(pk=item['producto_id']).update(
                    stock=F('stock') - item['cantidad']
                )
            for producto_id, costo in (datos.get('costos') or {}).items():
                Producto.objects.filter(pk=producto_id).update(costo=costo)
            compra.delete()
        return

    raise ValueError('esta acción no se puede deshacer automáticamente')


# ==========================================
# BUSQUEDAS INTELIGENTES
# ==========================================

def _ranking_productos(texto_norm):
    """Puntua los productos segun coincidencias exactas y aproximadas."""
    tokens_texto = set(_tokenizar(texto_norm)) - STOPWORDS
    if not tokens_texto:
        return []

    ranking = []

    for producto in Producto.objects.select_related('categoria').all():
        nombre_norm = normalizar(producto.nombre)
        tokens_producto = [
            t for t in _tokenizar(producto.nombre)
            if len(t) >= 2 and t not in STOPWORDS
        ]
        if not tokens_producto:
            continue

        aciertos = 0.0
        for token in tokens_producto:
            if token in tokens_texto:
                aciertos += 1
                continue
            if len(token) >= 4 and any(
                len(candidato) >= 4
                and SequenceMatcher(None, token, candidato).ratio() >= 0.82
                for candidato in tokens_texto
            ):
                aciertos += 0.75

        if not aciertos:
            continue

        puntaje = aciertos / len(tokens_producto)
        if nombre_norm and nombre_norm in texto_norm:
            puntaje += 2

        ranking.append((puntaje, len(tokens_producto), producto))

    ranking.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return ranking


def _sugerencia_producto(texto_norm):
    """Devuelve el producto mas parecido aunque el usuario escriba con errores."""
    tokens = [
        t for t in _tokenizar(texto_norm)
        if len(t) >= 4 and t not in STOPWORDS
    ]
    if not tokens:
        return None

    mejor = None
    mejor_puntaje = 0.0

    for producto in Producto.objects.all():
        tokens_producto = [
            t for t in _tokenizar(producto.nombre) if len(t) >= 4
        ]
        if not tokens_producto:
            continue

        puntaje = 0.0
        for token in tokens:
            for token_producto in tokens_producto:
                puntaje = max(
                    puntaje,
                    SequenceMatcher(None, token, token_producto).ratio(),
                )

        if puntaje > mejor_puntaje:
            mejor, mejor_puntaje = producto, puntaje

    return mejor if mejor_puntaje >= 0.78 else None


def _extraer_items(texto_norm):
    """Encuentra todos los productos mencionados con su cantidad.

    Devuelve (items, posiciones). Cada item incluye producto, cantidad,
    inicio y fin dentro de texto_norm.
    """
    productos = sorted(
        Producto.objects.select_related('categoria').all(),
        key=lambda p: len(normalizar(p.nombre)),
        reverse=True,
    )

    items = []
    usados = []
    vistos = set()

    for producto in productos:
        nombre_norm = normalizar(producto.nombre)
        if not nombre_norm or producto.pk in vistos:
            continue

        patron = r'(?<!\w)' + re.escape(nombre_norm) + r'(?!\w)'
        coincidencia = re.search(patron, texto_norm)
        if not coincidencia:
            continue

        inicio, fin = coincidencia.span()
        if any(not (fin <= a or inicio >= b) for a, b in usados):
            continue

        usados.append((inicio, fin))
        vistos.add(producto.pk)

        ventana = texto_norm[max(0, inicio - 25):inicio]
        cantidad = _cantidad(ventana) or 1

        items.append({
            'producto': producto,
            'cantidad': cantidad,
            'inicio': inicio,
            'fin': fin,
        })

    items.sort(key=lambda item: item['inicio'])
    return items, usados



def _buscar_producto(texto_norm):
    """Devuelve (producto, candidatos). Si hay ambiguedad, producto es None."""
    ranking = _ranking_productos(texto_norm)
    if not ranking:
        return None, []

    mejor = ranking[0][0]

    if len(ranking) == 1:
        return ranking[0][2], []

    segundo = ranking[1][0]

    # Nombres completos contenidos en el mensaje: coincidencia segura.
    if mejor >= 1:
        empatados = [p for puntaje, _, p in ranking if puntaje == mejor]
        if len(empatados) == 1:
            return empatados[0], []
        return None, empatados[:6]

    # Coincidencia clara frente al resto.
    if mejor >= 0.5 and (mejor - segundo) >= 0.25:
        return ranking[0][2], []

    # Coincidencia parcial unica.
    if len(ranking) == 1:
        return ranking[0][2], []

    candidatos = [p for _, _, p in ranking[:6]]
    return None, candidatos


def _ranking_clientes(texto_norm):
    tokens_texto = set(_tokenizar(texto_norm)) - STOPWORDS
    if not tokens_texto:
        return []

    ranking = []

    for cliente in Cliente.objects.all():
        nombre_norm = normalizar(cliente.nombre)
        email_norm = normalizar(cliente.email)
        tokens_cliente = [
            t for t in _tokenizar(cliente.nombre)
            if len(t) >= 2 and t not in STOPWORDS
        ]

        puntaje = 0
        if nombre_norm and nombre_norm in texto_norm:
            puntaje += 2
        if email_norm and email_norm in texto_norm:
            puntaje += 2

        if tokens_cliente:
            aciertos = 0.0
            for token in tokens_cliente:
                if token in tokens_texto:
                    aciertos += 1
                elif len(token) >= 4 and any(
                    len(candidato) >= 4
                    and SequenceMatcher(None, token, candidato).ratio() >= 0.84
                    for candidato in tokens_texto
                ):
                    aciertos += 0.75
            puntaje += aciertos / len(tokens_cliente)

        if puntaje > 0:
            ranking.append((puntaje, cliente))

    ranking.sort(key=lambda item: item[0], reverse=True)
    return ranking


def _buscar_cliente(texto_norm):
    ranking = _ranking_clientes(texto_norm)
    if not ranking:
        return None, []

    mejor = ranking[0][0]
    candidatos = [c for puntaje, c in ranking if puntaje == mejor]

    if len(candidatos) == 1 and mejor >= 0.5:
        return candidatos[0], []

    return None, [c for _, c in ranking[:6]]


def _buscar_categoria(texto_norm):
    for categoria in Categoria.objects.all():
        if normalizar(categoria.nombre) in texto_norm:
            return categoria
    return None


def _email_temporal(nombre):
    base = re.sub(r'[^a-z0-9]+', '.', normalizar(nombre)).strip('.')
    base = base or 'cliente'
    email = f'{base}@homero.local'
    contador = 1
    while Cliente.objects.filter(email=email).exists():
        contador += 1
        email = f'{base}{contador}@homero.local'
    return email


def _cliente_mostrador():
    cliente, _ = Cliente.objects.get_or_create(
        email='mostrador@homero.local',
        defaults={'nombre': 'Cliente General'}
    )
    return cliente


# ==========================================
# PERIODOS
# ==========================================

def _periodo(texto_norm):
    hoy = timezone.localdate()

    if _coincide(texto_norm, r'\bayer\b'):
        ayer = hoy - timedelta(days=1)
        return 'ayer', ayer, ayer

    if _coincide(texto_norm, r'\bhoy\b'):
        return 'hoy', hoy, hoy

    if _coincide(texto_norm, r'\bsemana\b'):
        return 'esta semana', hoy - timedelta(days=6), hoy

    if _coincide(texto_norm, r'\bmes\b'):
        return 'este mes', hoy.replace(day=1), hoy

    if _coincide(texto_norm, r'\bano\b'):
        return 'este ano', hoy.replace(month=1, day=1), hoy

    return 'en total', None, None


def _filtrar_por_periodo(queryset, campo, inicio, fin):
    if inicio and fin:
        return queryset.filter(**{
            f'{campo}__date__gte': inicio,
            f'{campo}__date__lte': fin,
        })
    return queryset


def _productos_bajo_stock():
    """Productos cuyo stock ya esta en o por debajo de su minimo configurado."""
    return (
        Producto.objects.select_related('categoria')
        .filter(stock__lte=F('stock_minimo'))
        .order_by('stock', 'nombre')
    )



# ==========================================
# RESPUESTAS DE CONSULTA
# ==========================================

def _respuesta_ayuda():
    return _r(
        'Soy **Homero IA**, el asistente local del sistema. Puedo ayudarte con:\n\n'
        '📊 **Consultas**\n'
        '• "¿Qué productos tienen bajo stock?"\n'
        '• "¿Cuánto vendí hoy / este mes?"\n'
        '• "Producto más vendido"\n'
        '• "Busca el producto Alimento Premium"\n'
        '• "Lista de clientes"\n'
        '• "Resumen de la tienda"\n'
        '• "¿Qué me recomiendas comprar?"\n\n'
        '⚙️ **Acciones**\n'
        '• "Crear producto Alimento Premium precio 25000 stock 10 categoría Alimentos"\n'
        '• "Cambiar precio de Alimento Premium a 28000"\n'
        '• "Agregar 5 al stock de Alimento Premium"\n'
        '• "Crear cliente Juan Pérez email juan@correo.com teléfono 3001234567"\n'
        '• "Vender 2 Alimento Premium a Juan Pérez"\n'
        '• "Registrar compra de 10 Alimento Premium a 20000 proveedor Distribuidora XYZ"\n'
        '• "Eliminar producto Alimento Premium"\n\n'
        '✍️ **Descripciones**\n'
        '• "Genera una descripción para Alimento Premium categoría Alimentos"\n\n'
        '💬 **Preguntas generales**\n'
        '• "¿Cuál es la capital de Chipre?"\n'
        '• "Explícame la fotosíntesis"\n'
        '• "¿Quién descubrió América?"\n\n'
        'Todo funciona sin internet y con los datos reales del sistema.',
        [
            '¿Qué productos tienen bajo stock?',
            'Resumen de la tienda',
            '¿Qué me recomiendas comprar?',
            'Producto más vendido',
        ]
    )


def _respuesta_stock_bajo():
    productos = list(_productos_bajo_stock())

    if not productos:
        return _r(
            '✅ Ningún producto tiene stock bajo. Cada producto está por encima '
            'de su mínimo configurado.',
            ['Ver productos', 'Resumen de la tienda']
        )

    lineas = [
        f'• **{p.nombre}** — {p.stock} und. (mínimo {p.stock_minimo}) · '
        f'{p.categoria.nombre}'
        for p in productos[:15]
    ]

    extra = ''
    if len(productos) > 15:
        extra = f'\n… y {len(productos) - 15} producto(s) más.'

    return _r(
        f'⚠️ Hay **{len(productos)} producto(s)** en o bajo su stock mínimo:\n\n'
        + '\n'.join(lineas) + extra,
        ['¿Qué me recomiendas comprar?', 'Ver productos', 'Resumen de la tienda']
    )


def _respuesta_detalle_producto(producto):
    if producto.stock <= 0:
        estado = '❌ Agotado'
    elif producto.stock <= producto.stock_minimo:
        estado = f'⚠️ Stock bajo ({producto.stock} und., mínimo {producto.stock_minimo})'
    else:
        estado = f'✅ Disponible ({producto.stock} und.)'

    descripcion = producto.descripcion or 'Sin descripción registrada.'
    costo = (
        _formatear_moneda(producto.costo)
        if producto.costo is not None else 'No registrado'
    )
    margen = ''
    if producto.costo is not None and producto.precio:
        margen = (
            f' ({(producto.precio - producto.costo) / producto.precio * 100:.1f}%)'
        )

    return _r(
        f'🐾 **{producto.nombre}**\n'
        f'• Categoría: {producto.categoria.nombre}\n'
        f'• Precio: **{_formatear_moneda(producto.precio)}**\n'
        f'• Costo: {costo}{margen}\n'
        f'• Inventario: {estado}\n'
        f'• Stock mínimo: {producto.stock_minimo} · '
        f'reposición: {producto.lead_time_dias} días\n'
        f'• Descripción: {descripcion}',
        [
            f'Agregar 5 al stock de {producto.nombre}',
            f'Cambiar precio de {producto.nombre} a ',
            f'Vender 1 {producto.nombre}',
        ]
    )



def _respuesta_conteo_productos():
    total = Producto.objects.count()
    stock_total = Producto.objects.aggregate(
        total=Sum('stock')
    )['total'] or 0
    bajo_stock = _productos_bajo_stock().count()
    agotados = Producto.objects.filter(stock__lte=0).count()

    if not total:
        return _r(
            'Aún no hay productos registrados en el sistema.\n\n'
            'Cuando agregues el primer producto podré consultar inventario, '
            'precios y stock.',
            ['Crear producto', 'Ayuda'],
        )

    return _r(
        f'📦 **Inventario actual**\n'
        f'• Productos registrados: {total}\n'
        f'• Categorías: {Categoria.objects.count()}\n'
        f'• Unidades en stock: {stock_total}\n'
        f'• Productos con stock bajo: {bajo_stock}\n'
        f'• Productos agotados: {agotados}',
        [
            '¿Qué productos tienen bajo stock?',
            'Ver productos',
            'Resumen de la tienda',
        ]
    )


def _respuesta_lista_productos(texto_norm):
    categoria = _buscar_categoria(texto_norm)
    queryset = Producto.objects.select_related('categoria').order_by('nombre')

    if categoria:
        queryset = queryset.filter(categoria=categoria)

    productos = list(queryset[:30])
    total = queryset.count()

    if not total:
        mensaje = (
            f'Aún no hay productos registrados en la categoría '
            f'**{categoria.nombre}**.'
            if categoria
            else 'Aún no hay productos registrados en el sistema.'
        )
        return _r(
            f'{mensaje}\n\nCuando agregues productos podré mostrarte precios '
            'y existencias.',
            ['Crear producto', 'Ayuda']
        )

    if not productos:
        return _r(
            'No encontré productos con ese criterio.',
            ['Ver todos los productos', 'Crear producto']
        )

    titulo = f'📦 Productos de **{categoria.nombre}**' if categoria else '📦 Productos registrados'
    lineas = [
        f'• #{p.id} **{p.nombre}** — {_formatear_moneda(p.precio)} · '
        f'stock: {p.stock}'
        for p in productos
    ]
    extra = ''
    if total > len(productos):
        extra = f'\n\nMostrando {len(productos)} de {total}.'

    return _r(
        f'{titulo} ({total}):\n\n' + '\n'.join(lineas) + extra,
        ['¿Qué productos tienen bajo stock?', 'Producto más vendido']
    )


def _respuesta_ventas(texto_norm):
    etiqueta, inicio, fin = _periodo(texto_norm)
    queryset = _filtrar_por_periodo(Venta.objects.all(), 'created_at', inicio, fin)
    datos = queryset.aggregate(total=Sum('total'), cantidad=Count('id'))

    cantidad = datos['cantidad'] or 0
    total = datos['total'] or Decimal('0')
    promedio = (total / cantidad) if cantidad else Decimal('0')

    respuesta = (
        f'📊 **Ventas {etiqueta}**\n'
        f'• Transacciones: {cantidad}\n'
        f'• Total vendido: **{_formatear_moneda(total)}**\n'
        f'• Promedio por venta: {_formatear_moneda(promedio)}'
    )

    if _coincide(texto_norm, r'\b(ultimas|ultimos|lista|listar|detalle|muestra|mostrar)\b'):
        ultimas = list(
            queryset.select_related('cliente').order_by('-created_at')[:10]
        )
        if ultimas:
            respuesta += '\n\n**Últimas ventas:**\n' + '\n'.join(
                f'• Venta #{v.id} — {v.cliente.nombre} · '
                f'{_formatear_moneda(v.total)} · {_fecha_corta(v.created_at)}'
                for v in ultimas
            )
        else:
            respuesta += '\n\nNo hay ventas registradas en ese período.'

    return _r(
        respuesta,
        ['¿Cuánto vendí este mes?', 'Producto más vendido', 'Resumen de la tienda']
    )


def _respuesta_compras(texto_norm):
    etiqueta, inicio, fin = _periodo(texto_norm)
    queryset = _filtrar_por_periodo(Compra.objects.all(), 'created_at', inicio, fin)
    datos = queryset.aggregate(total=Sum('total'), cantidad=Count('id'))

    cantidad = datos['cantidad'] or 0
    total = datos['total'] or Decimal('0')

    respuesta = (
        f'🚚 **Compras {etiqueta}**\n'
        f'• Compras registradas: {cantidad}\n'
        f'• Total comprado: **{_formatear_moneda(total)}**'
    )

    if _coincide(texto_norm, r'\b(ultimas|ultimos|lista|listar|detalle|muestra|mostrar)\b'):
        ultimas = list(queryset.order_by('-created_at')[:10])
        if ultimas:
            respuesta += '\n\n**Últimas compras:**\n' + '\n'.join(
                f'• Compra #{c.id} — {c.proveedor or "Sin proveedor"} · '
                f'{_formatear_moneda(c.total)} · {_fecha_corta(c.created_at)}'
                for c in ultimas
            )

    return _r(
        respuesta,
        ['¿Cuánto vendí este mes?', '¿Qué me recomiendas comprar?']
    )


def _respuesta_clientes(texto_norm):
    total = Cliente.objects.count()

    if _coincide(texto_norm, r'\b(cuantos|cuantas|total|numero)\b'):
        return _r(
            f'👥 Hay **{total} cliente(s)** registrados en el sistema.',
            ['Lista de clientes', 'Resumen de la tienda']
        )

    cliente, candidatos = _buscar_cliente(texto_norm)

    if cliente:
        ventas = cliente.ventas.count()
        total_gastado = cliente.ventas.aggregate(
            total=Sum('total')
        )['total'] or Decimal('0')
        return _r(
            f'👤 **{cliente.nombre}**\n'
            f'• Email: {cliente.email}\n'
            f'• Teléfono: {cliente.telefono or "No registrado"}\n'
            f'• Dirección: {cliente.direccion or "No registrada"}\n'
            f'• Compras: {ventas}\n'
            f'• Total comprado: {_formatear_moneda(total_gastado)}',
            ['Lista de clientes', 'Resumen de la tienda']
        )

    if candidatos:
        return _r(
            'Encontré varios clientes parecidos. ¿A cuál te refieres?\n\n'
            + '\n'.join(f'• {c.nombre} ({c.email})' for c in candidatos),
            ['Lista de clientes']
        )

    clientes = list(Cliente.objects.order_by('nombre')[:20])
    if not clientes:
        return _r(
            'Todavía no hay clientes registrados.',
            ['Crear cliente Juan Pérez email juan@correo.com']
        )

    return _r(
        f'👥 **Clientes registrados ({total}):**\n\n'
        + '\n'.join(
            f'• {c.nombre} — {c.email} · {c.telefono or "sin teléfono"}'
            for c in clientes
        ),
        ['¿Cuántos clientes hay?', 'Resumen de la tienda']
    )


def _respuesta_categorias():
    categorias = list(
        Categoria.objects.annotate(total_productos=Count('productos'))
        .order_by('nombre')
    )

    if not categorias:
        return _r(
            'No hay categorías registradas.',
            ['Crear categoría Alimentos']
        )

    return _r(
        f'🏷️ **Categorías ({len(categorias)}):**\n\n'
        + '\n'.join(
            f'• **{c.nombre}** — {c.total_productos} producto(s)'
            + (f' · {c.descripcion}' if c.descripcion else '')
            for c in categorias
        ),
        ['Ver productos', 'Crear categoría Alimentos']
    )


def _respuesta_top_productos(texto_norm):
    etiqueta, inicio, fin = _periodo(texto_norm)
    detalles = DetalleVenta.objects.all()

    if inicio and fin:
        detalles = detalles.filter(
            venta__created_at__date__gte=inicio,
            venta__created_at__date__lte=fin,
        )

    ranking = list(
        detalles.values('producto__nombre')
        .annotate(unidades=Sum('cantidad'), ingresos=Sum('subtotal'))
        .order_by('-unidades')[:5]
    )

    if not ranking:
        return _r(
            f'Aún no hay ventas registradas {etiqueta}.',
            ['Resumen de la tienda', '¿Qué productos tienen bajo stock?']
        )

    lineas = [
        f'{indice}. **{fila["producto__nombre"]}** — '
        f'{fila["unidades"]} und. · {_formatear_moneda(fila["ingresos"] or 0)}'
        for indice, fila in enumerate(ranking, start=1)
    ]

    return _r(
        f'🏆 **Productos más vendidos {etiqueta}:**\n\n' + '\n'.join(lineas),
        ['¿Cuánto vendí este mes?', '¿Qué me recomiendas comprar?']
    )


def _respuesta_resumen():
    hoy = timezone.localdate()
    inicio_mes = hoy.replace(day=1)

    ventas_mes = Venta.objects.filter(created_at__date__gte=inicio_mes)
    datos_mes = ventas_mes.aggregate(total=Sum('total'), cantidad=Count('id'))
    total_mes = datos_mes['total'] or Decimal('0')

    ventas_totales = Venta.objects.aggregate(total=Sum('total'))
    total_ventas = ventas_totales['total'] or Decimal('0')

    compras_totales = Compra.objects.aggregate(total=Sum('total'))
    total_compras = compras_totales['total'] or Decimal('0')

    bajo_stock = _productos_bajo_stock().count()

    detalles_mes = DetalleVenta.objects.filter(
        venta__created_at__date__gte=inicio_mes
    ).values('cantidad', 'subtotal', 'producto__costo')
    utilidad_mes = sum(
        (fila['subtotal'] or Decimal('0'))
        - (Decimal(fila['cantidad']) * (fila['producto__costo'] or Decimal('0')))
        for fila in detalles_mes
    )

    top = (
        DetalleVenta.objects.values('producto__nombre')
        .annotate(unidades=Sum('cantidad'))
        .order_by('-unidades')
        .first()
    )

    respuesta = (
        '📈 **Resumen de Homero Pet Shop**\n\n'
        f'• Productos: {Producto.objects.count()}\n'
        f'• Categorías: {Categoria.objects.count()}\n'
        f'• Clientes: {Cliente.objects.count()}\n'
        f'• Ventas registradas: {Venta.objects.count()}\n'
        f'• Ingresos históricos: {_formatear_moneda(total_ventas)}\n'
        f'• Ingresos de este mes: **{_formatear_moneda(total_mes)}** '
        f'({datos_mes["cantidad"] or 0} ventas)\n'
        f'• Utilidad estimada del mes: {_formatear_moneda(utilidad_mes)}\n'
        f'• Compras históricas: {_formatear_moneda(total_compras)}\n'
        f'• Productos con stock bajo: {bajo_stock}'
    )

    if top:
        respuesta += (
            f'\n• Producto más vendido: **{top["producto__nombre"]}** '
            f'({top["unidades"]} und.)'
        )

    if bajo_stock:
        respuesta += '\n\n⚠️ Revisa el inventario: hay productos que necesitan reposición.'
    else:
        respuesta += '\n\n✅ El inventario se mantiene en niveles saludables.'

    return _r(
        respuesta,
        [
            '¿Qué me recomiendas comprar?',
            '¿Cuánto vendí este mes?',
            '¿Qué productos tienen bajo stock?',
        ]
    )


def _respuesta_recomendaciones():
    hace_30_dias = timezone.now() - timedelta(days=30)

    ventas_recientes = (
        DetalleVenta.objects.filter(venta__created_at__gte=hace_30_dias)
        .values('producto')
        .annotate(unidades=Sum('cantidad'))
    )
    unidades_por_producto = {
        fila['producto']: fila['unidades'] or 0
        for fila in ventas_recientes
    }

    recomendaciones = []
    baja_rotacion = []

    for producto in Producto.objects.select_related('categoria').all():
        unidades = unidades_por_producto.get(producto.id, 0)
        promedio_diario = unidades / 30
        dias_cobertura = producto.lead_time_dias + 7
        proyeccion = math.ceil(promedio_diario * dias_cobertura)

        if (
            producto.stock <= producto.stock_minimo
            or (promedio_diario > 0 and producto.stock < promedio_diario * 7)
        ):
            sugerido = max(
                proyeccion - producto.stock,
                max(producto.stock_minimo, proyeccion),
            )
            prioridad = 0 if producto.stock <= 0 else 1
            recomendaciones.append(
                (prioridad, producto, unidades, sugerido)
            )
        elif unidades == 0 and producto.stock > 10:
            baja_rotacion.append(producto)

    if not recomendaciones and not baja_rotacion:
        return _r(
            '✅ No veo necesidades urgentes de reposición. '
            'El inventario y la rotación están equilibrados.',
            ['Resumen de la tienda', '¿Qué productos tienen bajo stock?']
        )

    recomendaciones.sort(key=lambda item: (item[0], item[1].stock))

    lineas = []
    for _, producto, unidades, sugerido in recomendaciones[:8]:
        motivo = (
            'agotado' if producto.stock <= 0
            else f'stock actual {producto.stock}'
        )
        lineas.append(
            f'• **{producto.nombre}** — {motivo}, vendió {unidades} und. '
            f'en 30 días. Sugerido comprar: **{sugerido} und.**'
        )

    respuesta = ''
    if lineas:
        respuesta += '🛒 **Reposición sugerida (últimos 30 días):**\n\n'
        respuesta += '\n'.join(lineas)

    if baja_rotacion:
        if respuesta:
            respuesta += '\n\n'
        respuesta += (
            '💡 **Productos con baja rotación:** '
            + ', '.join(p.nombre for p in baja_rotacion[:6])
            + '. Considera promociones o revisar su precio.'
        )

    return _r(
        respuesta,
        [
            '¿Qué productos tienen bajo stock?',
            'Producto más vendido',
            'Resumen de la tienda',
        ]
    )


# ==========================================
# ANALITICA AVANZADA
# ==========================================

def _variacion_porcentual(actual, anterior):
    actual = Decimal(actual or 0)
    anterior = Decimal(anterior or 0)
    if anterior == 0:
        return None
    return (actual - anterior) / anterior * 100


def _respuesta_comparativa():
    hoy = timezone.localdate()
    inicio_actual = hoy.replace(day=1)
    inicio_anterior = (inicio_actual - timedelta(days=1)).replace(day=1)
    fin_anterior = inicio_actual - timedelta(days=1)

    actual = Venta.objects.filter(
        created_at__date__gte=inicio_actual
    ).aggregate(total=Sum('total'), cantidad=Count('id'))
    anterior = Venta.objects.filter(
        created_at__date__gte=inicio_anterior,
        created_at__date__lte=fin_anterior,
    ).aggregate(total=Sum('total'), cantidad=Count('id'))

    total_actual = actual['total'] or Decimal('0')
    total_anterior = anterior['total'] or Decimal('0')
    variacion = _variacion_porcentual(total_actual, total_anterior)

    if variacion is None:
        tendencia = 'sin base de comparación (el mes anterior no tuvo ventas)'
    elif variacion > 0:
        tendencia = f'📈 creció **{variacion:.1f}%**'
    elif variacion < 0:
        tendencia = f'📉 bajó **{abs(variacion):.1f}%**'
    else:
        tendencia = 'se mantuvo igual'

    return _r(
        '📊 **Comparativa mes actual vs mes anterior**\n'
        f'• Mes actual: **{_formatear_moneda(total_actual)}** '
        f'({actual["cantidad"] or 0} ventas)\n'
        f'• Mes anterior: {_formatear_moneda(total_anterior)} '
        f'({anterior["cantidad"] or 0} ventas)\n'
        f'• Resultado: {tendencia}',
        [
            '¿Cuál es mi utilidad este mes?',
            'Ticket promedio',
            'Mejor cliente',
            'Ventas por categoría',
        ]
    )


def _respuesta_utilidad(texto_norm):
    etiqueta, inicio, fin = _periodo(texto_norm)
    detalles = DetalleVenta.objects.all()

    if inicio and fin:
        detalles = detalles.filter(
            venta__created_at__date__gte=inicio,
            venta__created_at__date__lte=fin,
        )

    ingresos = Decimal('0')
    costo = Decimal('0')
    unidades = 0
    sin_costo = set()

    for fila in detalles.values(
        'cantidad', 'subtotal', 'producto_id', 'producto__nombre',
        'producto__costo',
    ):
        ingresos += fila['subtotal'] or Decimal('0')
        unidades += fila['cantidad'] or 0
        if fila['producto__costo'] is None:
            sin_costo.add(fila['producto__nombre'])
        else:
            costo += Decimal(fila['cantidad']) * fila['producto__costo']

    utilidad = ingresos - costo
    margen = (utilidad / ingresos * 100) if ingresos else Decimal('0')

    respuesta = (
        f'💰 **Utilidad {etiqueta}**\n'
        f'• Ingresos: {_formatear_moneda(ingresos)}\n'
        f'• Costo de lo vendido: {_formatear_moneda(costo)}\n'
        f'• Utilidad bruta: **{_formatear_moneda(utilidad)}**\n'
        f'• Margen: **{margen:.1f}%**\n'
        f'• Unidades vendidas: {unidades}'
    )

    if sin_costo:
        respuesta += (
            '\n\n⚠️ Hay productos sin costo registrado; su utilidad se calculó '
            'con costo 0: ' + ', '.join(sorted(sin_costo)[:5]) + '.'
        )

    return _r(
        respuesta,
        ['Comparativa mes actual vs anterior', 'Ticket promedio',
         'Ventas por categoría'],
    )


def _respuesta_mejor_cliente():
    ranking = list(
        Venta.objects.values('cliente__nombre', 'cliente__email')
        .annotate(total=Sum('total'), compras=Count('id'))
        .order_by('-total')[:5]
    )

    if not ranking:
        return _r(
            'Todavía no hay ventas registradas, así que no puedo calcular '
            'el mejor cliente.',
            ['Resumen de la tienda', 'Ver ventas'],
        )

    lineas = [
        f'{indice}. **{fila["cliente__nombre"]}** — '
        f'{_formatear_moneda(fila["total"] or 0)} en '
        f'{fila["compras"]} compra(s)'
        for indice, fila in enumerate(ranking, start=1)
    ]

    return _r(
        '🏅 **Mejores clientes por valor comprado:**\n\n' + '\n'.join(lineas),
        ['Ticket promedio', 'Ventas por categoría', 'Resumen de la tienda'],
    )


def _respuesta_ticket_promedio(texto_norm):
    etiqueta, inicio, fin = _periodo(texto_norm)
    datos = _filtrar_por_periodo(
        Venta.objects.all(), 'created_at', inicio, fin
    ).aggregate(total=Sum('total'), cantidad=Count('id'))

    cantidad = datos['cantidad'] or 0
    total = datos['total'] or Decimal('0')

    if not cantidad:
        return _r(
            f'No hay ventas {etiqueta} para calcular el ticket promedio.',
            ['¿Cuánto vendí este mes?', 'Mejor cliente'],
        )

    return _r(
        f'🧾 **Ticket promedio {etiqueta}**\n'
        f'• Ventas: {cantidad}\n'
        f'• Total: {_formatear_moneda(total)}\n'
        f'• Promedio por venta: **{_formatear_moneda(total / cantidad)}**',
        ['Comparativa mes actual vs anterior', 'Mejor cliente'],
    )


def _respuesta_ventas_categoria(texto_norm):
    etiqueta, inicio, fin = _periodo(texto_norm)
    detalles = DetalleVenta.objects.all()

    if inicio and fin:
        detalles = detalles.filter(
            venta__created_at__date__gte=inicio,
            venta__created_at__date__lte=fin,
        )

    ranking = list(
        detalles.values('producto__categoria__nombre')
        .annotate(unidades=Sum('cantidad'), ingresos=Sum('subtotal'))
        .order_by('-ingresos')
    )

    if not ranking:
        return _r(
            f'No hay ventas {etiqueta} para agrupar por categoría.',
            ['Resumen de la tienda', '¿Cuánto vendí este mes?'],
        )

    total = sum((fila['ingresos'] or Decimal('0')) for fila in ranking)
    lineas = []
    for fila in ranking:
        ingresos = fila['ingresos'] or Decimal('0')
        participacion = (ingresos / total * 100) if total else Decimal('0')
        lineas.append(
            f'• **{fila["producto__categoria__nombre"]}** — '
            f'{_formatear_moneda(ingresos)} ({participacion:.1f}%) · '
            f'{fila["unidades"]} und.'
        )

    return _r(
        f'🏷️ **Ventas por categoría {etiqueta}:**\n\n' + '\n'.join(lineas),
        ['Producto más vendido', 'Utilidad del mes', 'Resumen de la tienda'],
    )


def _respuesta_sin_rotacion(dias=30):
    desde = timezone.now() - timedelta(days=dias)
    vendidos = (
        DetalleVenta.objects.filter(venta__created_at__gte=desde)
        .values_list('producto_id', flat=True)
        .distinct()
    )

    productos = list(
        Producto.objects.select_related('categoria')
        .filter(stock__gt=0)
        .exclude(pk__in=vendidos)
        .order_by('-stock')
    )

    if not productos:
        return _r(
            f'✅ Todos los productos con stock se vendieron al menos una vez '
            f'en los últimos {dias} días.',
            ['Resumen de la tienda', 'Producto más vendido'],
        )

    valor = sum(
        Decimal(p.stock) * (p.costo if p.costo is not None else p.precio)
        for p in productos
    )

    lineas = [
        f'• **{p.nombre}** — {p.stock} und. en stock · '
        f'valor {_formatear_moneda(Decimal(p.stock) * (p.costo or p.precio))}'
        for p in productos[:10]
    ]
    extra = (
        f'\n… y {len(productos) - 10} producto(s) más.'
        if len(productos) > 10 else ''
    )

    return _r(
        f'🐌 **Productos sin rotación en {dias} días ({len(productos)}):**\n\n'
        + '\n'.join(lineas) + extra
        + f'\n\n💤 Capital inmovilizado estimado: **{_formatear_moneda(valor)}**.',
        ['¿Qué me recomiendas comprar?', 'Resumen de la tienda'],
    )


def _respuesta_alertas():
    bajo = list(_productos_bajo_stock()[:8])
    agotados = Producto.objects.filter(stock__lte=0).count()

    if not bajo:
        return _r(
            '✅ No hay alertas de inventario. Todo está por encima del mínimo.',
            ['Resumen de la tienda', '¿Cuánto vendí este mes?'],
        )

    lineas = [
        f'• **{p.nombre}** — stock {p.stock} / mínimo {p.stock_minimo}'
        + (' · ❌ agotado' if p.stock <= 0 else '')
        for p in bajo
    ]

    return _r(
        f'🔔 **Alertas de inventario ({len(bajo)} mostradas, '
        f'{agotados} agotado(s)):**\n\n' + '\n'.join(lineas),
        ['¿Qué me recomiendas comprar?', 'Productos sin rotación'],
    )


# ==========================================
# GENERADOR DE DESCRIPCIONES
# ==========================================

def generar_descripcion(nombre, categoria='', precio=None, stock=None):
    """Genera una descripcion comercial sin usar servicios externos."""
    nombre = _limpiar(nombre) or 'Este producto'
    categoria = _limpiar(categoria)

    if not re.search(r'[a-zA-Z0-9]', categoria):
        categoria = ''

    categoria_norm = normalizar(categoria)
    nombre_norm = normalizar(nombre)

    contexto = f'{categoria_norm} {nombre_norm}'

    if any(p in contexto for p in ('alimento', 'comida', 'concentrado', 'snack', 'premio')):
        beneficio = (
            'Su fórmula está elaborada con ingredientes de calidad que aportan '
            'los nutrientes necesarios para una alimentación completa y balanceada.'
        )
    elif any(p in contexto for p in ('juguete', 'pelota', 'mordedor', 'rascador')):
        beneficio = (
            'Está diseñado para estimular el juego, reducir el estrés y mantener '
            'a tu mascota activa y entretenida durante el día.'
        )
    elif any(p in contexto for p in ('higiene', 'aseo', 'bano', 'shampoo', 'cepillo', 'arena')):
        beneficio = (
            'Su uso facilita la limpieza diaria y ayuda a mantener el pelaje, '
            'la piel y el entorno de tu mascota en óptimas condiciones.'
        )
    elif any(p in contexto for p in ('salud', 'medicina', 'veterinario', 'vitamina', 'suplemento')):
        beneficio = (
            'Contribuye al cuidado preventivo y al bienestar general de tu mascota, '
            'con componentes seleccionados para su salud.'
        )
    elif any(p in contexto for p in ('accesorio', 'cama', 'collar', 'ropa', 'comedero', 'bebedero', 'transportadora')):
        beneficio = (
            'Combina comodidad, resistencia y un diseño práctico que se adapta '
            'fácilmente a la rutina de tu mascota.'
        )
    else:
        beneficio = (
            'Está pensado para ofrecer calidad, comodidad y un excelente '
            'rendimiento en el cuidado diario de tu mascota.'
        )

    partes = [
        f'{nombre} es un producto de la categoría {categoria or "mascotas"} '
        f'pensado para el cuidado y bienestar de tu compañero.',
        beneficio,
        'Ideal para consentir a tu mascota y facilitar su rutina diaria.',
    ]

    if precio is not None:
        partes.append(
            f'Disponible en Homero Pet Shop por {_formatear_moneda(precio)}.'
        )

    if stock is not None:
        if stock > 0:
            partes.append('¡Pídelo ya y consiéntelo como se merece!')
        else:
            partes.append('Consulta disponibilidad en Homero Pet Shop.')

    return ' '.join(partes)


def _respuesta_descripcion(texto, texto_norm):
    producto, candidatos = _buscar_producto(texto_norm)

    if producto:
        descripcion = generar_descripcion(
            producto.nombre,
            producto.categoria.nombre,
            producto.precio,
            producto.stock,
        )
        return _r(
            f'✍️ **Descripción sugerida para {producto.nombre}:**\n\n{descripcion}',
            [f'Cambiar precio de {producto.nombre} a ', f'Ver {producto.nombre}']
        )

    if candidatos:
        return _r(
            'Encontré varios productos parecidos. ¿Para cuál genero la descripción?\n\n'
            + '\n'.join(f'• {p.nombre}' for p in candidatos),
            ['Generar descripción para ' + candidatos[0].nombre]
        )

    coincidencia = re.search(
        r'(?:descripcion|descripción)\s+(?:para|de)\s+(.+)$',
        texto,
        re.IGNORECASE,
    )
    nombre = _limpiar(coincidencia.group(1)) if coincidencia else ''

    categoria = ''
    coincidencia_categoria = re.search(
        r'categor[ií]a\s+(?:de\s+|:)?([^,;]+)',
        texto,
        re.IGNORECASE,
    )
    if coincidencia_categoria:
        categoria = _limpiar(coincidencia_categoria.group(1))

    if not nombre:
        return _r(
            'Indica el producto para el que quieres la descripción. '
            'Ejemplo: "Genera una descripción para Alimento Premium categoría Alimentos".',
            ['Generar descripción para Alimento Premium categoría Alimentos']
        )

    descripcion = generar_descripcion(nombre, categoria)
    return _r(
        f'✍️ **Descripción sugerida para {nombre}:**\n\n{descripcion}',
        ['Crear producto ' + nombre + ' precio 25000 categoría ' + (categoria or 'General')]
    )


# ==========================================
# ACCIONES: PRODUCTOS
# ==========================================

def _handle_crear_producto(texto, texto_norm, usuario=None):
    if not _puede(usuario, 'producto'):
        return _respuesta_permiso('producto')

    coincidencia_nombre = re.search(
        r'\bproducto\s+(?:llamado\s+|denominado\s+)?(.+?)'
        r'(?=\s+(?:con\s+)?precio\b|\s+precio\b|\s+costo\b|\s+stock\b|'
        r'\s+existencias\b|\s+categor[ií]a\b|\s+descripci[oó]n\b|$)',
        texto,
        re.IGNORECASE,
    )
    nombre = _limpiar(coincidencia_nombre.group(1)) if coincidencia_nombre else ''
    nombre = re.sub(r'^(un|una|el|la)\s+', '', nombre, flags=re.IGNORECASE)

    if not nombre or normalizar(nombre) in STOPWORDS:
        return _r(
            'Indica el nombre del producto. Ejemplo: '
            '"Crear producto Alimento Premium precio 25000 stock 10 categoría Alimentos".',
            ['Crear producto Alimento Premium precio 25000 stock 10 categoría Alimentos']
        )

    precio = _monto_tras(texto, ('precio',))

    if precio is None:
        return _r(
            f'Falta el precio de **{nombre}**. Ejemplo: '
            f'"Crear producto {nombre} precio 25000 stock 10 categoría General".',
            [f'Crear producto {nombre} precio 25000 stock 10 categoría General']
        )

    if precio <= 0:
        return _r('El precio debe ser mayor que cero.')

    coincidencia_stock = re.search(
        r'\b(?:stock|existencias|cantidad)\s*(?:de|:)?\s*(\d+)',
        texto,
        re.IGNORECASE,
    )
    stock = int(coincidencia_stock.group(1)) if coincidencia_stock else 0

    costo = _monto_tras(texto, ('costo',))

    coincidencia_minimo = re.search(
        r'\b(?:stock\s+m[ií]nimo|m[ií]nimo)\s*(?:de|:)?\s*(\d+)',
        texto,
        re.IGNORECASE,
    )
    stock_minimo = (
        int(coincidencia_minimo.group(1)) if coincidencia_minimo else 5
    )

    coincidencia_lead = re.search(
        r'\b(?:lead\s*time|reposici[oó]n|entrega)\s*(?:de|:)?\s*(\d+)',
        texto,
        re.IGNORECASE,
    )
    lead_time = int(coincidencia_lead.group(1)) if coincidencia_lead else 7

    coincidencia_categoria = re.search(
        r'\bcategor[ií]a\s*(?:de|:)?\s*(.+?)'
        r'(?=\s+(?:precio|costo|stock|existencias|descripci[oó]n)\b|$)',
        texto,
        re.IGNORECASE,
    )
    nombre_categoria = (
        _limpiar(coincidencia_categoria.group(1))
        if coincidencia_categoria else 'General'
    )
    nombre_categoria = re.sub(
        r'^(la|el|una|un)\s+', '', nombre_categoria, flags=re.IGNORECASE
    )

    if Producto.objects.filter(nombre__iexact=nombre).exists():
        return _r(
            f'Ya existe un producto llamado **{nombre}**. '
            'Si quieres modificarlo, dime "Cambiar precio de ..." o '
            '"Agregar ... al stock de ...".',
            [
                f'Cambiar precio de {nombre} a ',
                f'Agregar 5 al stock de {nombre}',
            ]
        )

    coincidencia_descripcion = re.search(
        r'\bdescripci[oó]n\s*(?:de|:)?\s*(.+)$',
        texto,
        re.IGNORECASE,
    )
    descripcion = (
        _limpiar(coincidencia_descripcion.group(1))
        if coincidencia_descripcion else ''
    )

    categoria, creada = Categoria.objects.get_or_create(
        nombre__iexact=nombre_categoria,
        defaults={'nombre': nombre_categoria},
    )

    if not descripcion:
        descripcion = generar_descripcion(
            nombre, categoria.nombre, precio, stock
        )

    producto = Producto.objects.create(
        nombre=nombre,
        descripcion=descripcion,
        precio=precio,
        costo=costo,
        stock=stock,
        stock_minimo=stock_minimo,
        lead_time_dias=lead_time,
        categoria=categoria,
    )

    _registrar_accion(
        usuario,
        'producto_creado',
        f'Producto creado: {producto.nombre}',
        entidad='producto',
        entidad_id=producto.pk,
        despues=_datos_producto(producto),
    )

    aviso_categoria = ' (categoría creada automáticamente)' if creada else ''
    aviso_costo = (
        f'\n• Costo: {_formatear_moneda(producto.costo)}'
        if producto.costo is not None else ''
    )

    return _r(
        f'✅ **Producto creado correctamente**\n'
        f'• Nombre: {producto.nombre}\n'
        f'• Precio: {_formatear_moneda(producto.precio)}{aviso_costo}\n'
        f'• Stock inicial: {producto.stock} (mínimo {producto.stock_minimo})\n'
        f'• Categoría: {producto.categoria.nombre}{aviso_categoria}\n'
        f'• Descripción: {producto.descripcion}',
        [
            f'Agregar 5 al stock de {producto.nombre}',
            f'Vender 1 {producto.nombre}',
            'Ver productos',
        ]
    )


def _handle_actualizar_precio(texto, texto_norm, usuario=None, session=None):
    if not _puede(usuario, 'precio'):
        return _respuesta_permiso('precio')

    producto, candidatos = _buscar_producto(texto_norm)

    if candidatos:
        if session is not None:
            session['ia_opciones'] = {
                'accion': 'precio',
                'ids': [p.pk for p in candidatos],
            }
        return _r(
            'Encontré varios productos parecidos. ¿A cuál le cambio el precio?\n\n'
            + '\n'.join(
                f'{indice}. {p.nombre} — {_formatear_moneda(p.precio)}'
                for indice, p in enumerate(candidatos, start=1)
            )
            + '\n\nResponde con el número o el nombre completo.',
            [f'Cambiar precio de {candidatos[0].nombre} a ']
        )

    if not producto:
        sugerencia = _sugerencia_producto(texto_norm)
        if sugerencia:
            return _r(
                f'No encontré ese producto. ¿Quisiste decir '
                f'**{sugerencia.nombre}**?\n\n'
                f'Escribe: "Cambiar precio de {sugerencia.nombre} a 28000".',
                [f'Cambiar precio de {sugerencia.nombre} a ']
            )
        return _r(
            'No encontré el producto. Indica el nombre exacto. Ejemplo: '
            '"Cambiar precio de Alimento Premium a 28000".',
            ['Ver productos']
        )

    texto_sin_producto = texto_norm.replace(
        normalizar(producto.nombre), ' '
    )
    nuevo_precio = _monto_tras(texto_sin_producto, ('a', 'en', 'precio', 'por'))

    if nuevo_precio is None or nuevo_precio <= 0:
        if session is not None:
            session['ia_contexto'] = {
                'accion': 'precio',
                'producto_id': producto.pk,
                'paso': 'monto',
            }
            session['ia_ultimo_producto'] = producto.pk
        return _r(
            f'¿A cuánto quieres cambiar el precio de **{producto.nombre}**?\n'
            f'Precio actual: {_formatear_moneda(producto.precio)}.\n\n'
            'Respóndeme solo el valor, por ejemplo: **25 mil** o **28000**.'
        )

    return _aplicar_precio(producto, nuevo_precio, usuario)


def _aplicar_precio(producto, nuevo_precio, usuario=None):
    datos_antes = _datos_producto(producto)
    precio_anterior = producto.precio
    producto.precio = nuevo_precio
    producto.save(update_fields=['precio'])

    _registrar_accion(
        usuario,
        'producto_actualizado',
        f'Precio de {producto.nombre}: '
        f'{_formatear_moneda(precio_anterior)} → '
        f'{_formatear_moneda(nuevo_precio)}',
        entidad='producto',
        entidad_id=producto.pk,
        antes=datos_antes,
        despues=_datos_producto(producto),
    )

    return _r(
        f'✅ Precio actualizado\n'
        f'• Producto: {producto.nombre}\n'
        f'• Antes: {_formatear_moneda(precio_anterior)}\n'
        f'• Ahora: **{_formatear_moneda(nuevo_precio)}**',
        [f'Ver {producto.nombre}', 'Deshacer última acción', 'Ver productos']
    )


def _handle_stock(texto, texto_norm, usuario=None, session=None):
    if not _puede(usuario, 'producto'):
        return _respuesta_permiso('producto')

    producto, candidatos = _buscar_producto(texto_norm)

    if candidatos:
        if session is not None:
            session['ia_opciones'] = {
                'accion': 'stock',
                'ids': [p.pk for p in candidatos],
            }
        return _r(
            'Encontré varios productos parecidos. ¿A cuál le actualizo el stock?\n\n'
            + '\n'.join(
                f'{indice}. {p.nombre} (stock: {p.stock})'
                for indice, p in enumerate(candidatos, start=1)
            )
            + '\n\nResponde con el número o el nombre completo.',
            [f'Agregar 5 al stock de {candidatos[0].nombre}']
        )

    if not producto:
        sugerencia = _sugerencia_producto(texto_norm)
        if sugerencia:
            return _r(
                f'No encontré ese producto. ¿Quisiste decir '
                f'**{sugerencia.nombre}**?',
                [f'Agregar 5 al stock de {sugerencia.nombre}']
            )
        return _r(
            'No encontré el producto. Ejemplo: '
            '"Agregar 5 al stock de Alimento Premium" o '
            '"Actualizar stock de Alimento Premium a 20".',
            ['Ver productos']
        )

    texto_sin_producto = texto_norm.replace(
        normalizar(producto.nombre), ' '
    )
    cantidad = _cantidad(texto_sin_producto)

    if cantidad is None:
        if session is not None:
            session['ia_contexto'] = {
                'accion': 'stock',
                'producto_id': producto.pk,
                'paso': 'cantidad',
                'fijar': _coincide(
                    texto_sin_producto,
                    r'\b(actualizar|actualiza|poner|pon|fijar|fija|dejar|deja)\b',
                ),
            }
            session['ia_ultimo_producto'] = producto.pk
        return _r(
            f'¿Cuántas unidades quieres para **{producto.nombre}**?\n'
            f'Stock actual: {producto.stock}.\n\n'
            'Respóndeme solo el número, por ejemplo: **5**.'
        )

    if cantidad < 0:
        return _r('La cantidad no puede ser negativa.')

    es_fijar = _coincide(
        texto_sin_producto,
        r'\b(actualizar|actualiza|poner|pon|fijar|fija|dejar|deja)\b.*'
        r'\b(a|en)\b'
    )

    return _aplicar_stock(producto, cantidad, es_fijar, usuario)


def _aplicar_stock(producto, cantidad, es_fijar, usuario=None):
    datos_antes = _datos_producto(producto)
    stock_anterior = producto.stock

    if es_fijar:
        producto.stock = cantidad
        accion = 'fijado'
    else:
        producto.stock += cantidad
        accion = 'incrementado'

    producto.save(update_fields=['stock'])

    _registrar_accion(
        usuario,
        'stock_movido',
        f'Stock de {producto.nombre}: {stock_anterior} → {producto.stock}',
        entidad='producto',
        entidad_id=producto.pk,
        antes=datos_antes,
        despues=_datos_producto(producto),
    )

    return _r(
        f'✅ Stock {accion} correctamente\n'
        f'• Producto: {producto.nombre}\n'
        f'• Antes: {stock_anterior}\n'
        f'• Ahora: **{producto.stock}** unidades',
        [
            f'Ver {producto.nombre}',
            'Deshacer última acción',
            '¿Qué productos tienen bajo stock?',
        ]
    )


def _handle_eliminar_producto(texto_norm, session, usuario=None):
    if not _puede(usuario, 'eliminar'):
        return _respuesta_permiso('eliminar')

    producto, candidatos = _buscar_producto(texto_norm)

    if candidatos:
        return _r(
            'Encontré varios productos parecidos. ¿Cuál quieres eliminar?\n\n'
            + '\n'.join(f'• {p.nombre}' for p in candidatos),
            [f'Eliminar producto {candidatos[0].nombre}']
        )

    if not producto:
        return _r(
            'No encontré el producto que quieres eliminar.',
            ['Ver productos']
        )

    if session is not None:
        session['ia_pendiente'] = {
            'tipo': 'eliminar_producto',
            'id': producto.id,
            'nombre': producto.nombre,
            'usuario_id': getattr(usuario, 'pk', None),
        }

    return _r(
        f'⚠️ **Confirmación requerida**\n'
        f'¿Seguro que quieres eliminar **{producto.nombre}**? '
        f'Podrás deshacerlo con "deshacer última acción".\n\n'
        f'Responde **"sí"** para confirmar o **"no"** para cancelar.',
        ['sí', 'no']
    )


def _handle_eliminar_cliente(texto_norm, session, usuario=None):
    if not _puede(usuario, 'eliminar'):
        return _respuesta_permiso('eliminar')

    cliente, candidatos = _buscar_cliente(texto_norm)

    if candidatos:
        return _r(
            'Encontré varios clientes parecidos. ¿Cuál quieres eliminar?\n\n'
            + '\n'.join(f'• {c.nombre} ({c.email})' for c in candidatos),
            [f'Eliminar cliente {candidatos[0].nombre}']
        )

    if not cliente:
        return _r('No encontré el cliente que quieres eliminar.', ['Lista de clientes'])

    if session is not None:
        session['ia_pendiente'] = {
            'tipo': 'eliminar_cliente',
            'id': cliente.id,
            'nombre': cliente.nombre,
            'usuario_id': getattr(usuario, 'pk', None),
        }

    return _r(
        f'⚠️ **Confirmación requerida**\n'
        f'¿Seguro que quieres eliminar al cliente **{cliente.nombre}**? '
        f'Podrás deshacerlo con "deshacer última acción".\n\n'
        f'Responde **"sí"** para confirmar o **"no"** para cancelar.',
        ['sí', 'no']
    )


# ==========================================
# ACCIONES: CLIENTES, CATEGORIAS Y USUARIOS
# ==========================================

def _handle_crear_cliente(texto, texto_norm, usuario=None):
    if not _puede(usuario, 'crear_cliente'):
        return _respuesta_permiso('cliente')

    coincidencia_nombre = re.search(
        r'\bcliente\s+(?:llamado\s+|denominado\s+)?(.+?)'
        r'(?=\s+email\b|\s+correo\b|\s+tel[eé]fono\b|\s+direcci[oó]n\b|$)',
        texto,
        re.IGNORECASE,
    )
    nombre = _limpiar(coincidencia_nombre.group(1)) if coincidencia_nombre else ''
    nombre = re.sub(r'^(un|una|el|la)\s+', '', nombre, flags=re.IGNORECASE)

    if not nombre:
        return _r(
            'Indica el nombre del cliente. Ejemplo: '
            '"Crear cliente Juan Pérez email juan@correo.com teléfono 3001234567".',
            ['Crear cliente Juan Pérez email juan@correo.com']
        )

    coincidencia_email = re.search(
        r'[\w.+-]+@[\w.-]+\.\w+',
        texto,
        re.IGNORECASE,
    )
    email = coincidencia_email.group(0).lower() if coincidencia_email else ''
    email_generado = False

    if not email:
        email = _email_temporal(nombre)
        email_generado = True

    if Cliente.objects.filter(email__iexact=email).exists():
        return _r(
            f'Ya existe un cliente con el email **{email}**.',
            ['Lista de clientes']
        )

    coincidencia_telefono = re.search(
        r'\btel[eé]fono\s*(?:de|:)?\s*([\d+\s()-]{7,})',
        texto,
        re.IGNORECASE,
    )
    telefono = (
        _limpiar(coincidencia_telefono.group(1))
        if coincidencia_telefono else ''
    )

    if telefono:
        telefono = re.sub(r'\D', '', telefono)
        if len(telefono) != 10:
            return _r(
                'El teléfono debe tener 10 dígitos (formato colombiano). '
                'Ejemplo: 3001234567.'
            )

    coincidencia_direccion = re.search(
        r'\bdirecci[oó]n\s*(?:de|:)?\s*(.+)$',
        texto,
        re.IGNORECASE,
    )
    direccion = (
        _limpiar(coincidencia_direccion.group(1))
        if coincidencia_direccion else ''
    )

    cliente = Cliente.objects.create(
        nombre=nombre,
        email=email,
        telefono=telefono or None,
        direccion=direccion or None,
    )

    _registrar_accion(
        usuario,
        'cliente_creado',
        f'Cliente creado: {cliente.nombre} ({cliente.email})',
        entidad='cliente',
        entidad_id=cliente.pk,
        despues=_datos_cliente(cliente),
    )

    aviso = ''
    if email_generado:
        aviso = (
            '\n• Email: no se indicó, se generó uno temporal '
            f'({cliente.email}). Puedes editarlo luego.'
        )

    return _r(
        f'✅ **Cliente creado correctamente**\n'
        f'• Nombre: {cliente.nombre}\n'
        f'• Email: {cliente.email}\n'
        f'• Teléfono: {cliente.telefono or "No registrado"}\n'
        f'• Dirección: {cliente.direccion or "No registrada"}{aviso}',
        ['Lista de clientes', 'Vender 1 ']
    )


def _handle_crear_categoria(texto, texto_norm, usuario=None):
    if not _puede(usuario, 'categoria'):
        return _respuesta_permiso('categoria')

    coincidencia_nombre = re.search(
        r'\bcategor[ií]a\s+(?:llamada\s+)?(.+?)'
        r'(?=\s+descripci[oó]n\b|$)',
        texto,
        re.IGNORECASE,
    )
    nombre = _limpiar(coincidencia_nombre.group(1)) if coincidencia_nombre else ''
    nombre = re.sub(r'^(de|del|la|el|una|un)\s+', '', nombre, flags=re.IGNORECASE)

    if not nombre:
        return _r(
            'Indica el nombre de la categoría. Ejemplo: '
            '"Crear categoría Alimentos".',
            ['Crear categoría Alimentos']
        )

    if Categoria.objects.filter(nombre__iexact=nombre).exists():
        return _r(
            f'La categoría **{nombre}** ya existe.',
            ['Ver categorías']
        )

    coincidencia_descripcion = re.search(
        r'\bdescripci[oó]n\s*(?:de|:)?\s*(.+)$',
        texto,
        re.IGNORECASE,
    )
    descripcion = (
        _limpiar(coincidencia_descripcion.group(1))
        if coincidencia_descripcion else ''
    )

    categoria = Categoria.objects.create(
        nombre=nombre,
        descripcion=descripcion or None,
    )

    _registrar_accion(
        usuario,
        'categoria_creada',
        f'Categoría creada: {categoria.nombre}',
        entidad='categoria',
        entidad_id=categoria.pk,
        despues={'id': categoria.pk, 'nombre': categoria.nombre},
    )

    return _r(
        f'✅ **Categoría creada correctamente**\n'
        f'• Nombre: {categoria.nombre}\n'
        f'• Descripción: {categoria.descripcion or "Sin descripción"}',
        ['Ver categorías', f'Crear producto Producto de {categoria.nombre} precio 10000']
    )


def _handle_crear_usuario(texto, texto_norm, usuario_actual):
    if not _puede(usuario_actual, 'usuario'):
        return _respuesta_permiso('usuario')

    coincidencia_nombre = re.search(
        r'\busuario\s+(?:llamado\s+)?(.+?)'
        r'(?=\s+email\b|\s+correo\b|\s+password\b|\s+contrase[nñ]a\b|'
        r'\s+clave\b|\s+rol\b|$)',
        texto,
        re.IGNORECASE,
    )
    nombre = _limpiar(coincidencia_nombre.group(1)) if coincidencia_nombre else ''

    coincidencia_email = re.search(r'[\w.+-]+@[\w.-]+\.\w+', texto)
    email = coincidencia_email.group(0).lower() if coincidencia_email else ''

    coincidencia_password = re.search(
        r'\b(?:password|contrase[nñ]a|clave)\s*(?:de|:)?\s*(\S+)',
        texto,
        re.IGNORECASE,
    )
    password = coincidencia_password.group(1) if coincidencia_password else ''

    if password and len(password) < 8:
        return _r(
            'La contraseña debe tener al menos 8 caracteres. '
            'Ejemplo: "Crear usuario Ana Gómez email ana@correo.com '
            'contraseña Clave1234 rol vendedor".'
        )

    coincidencia_rol = re.search(
        r'\brol\s*(?:de|:)?\s*([a-záéíóúñ]+)',
        texto,
        re.IGNORECASE,
    )
    nombre_rol = coincidencia_rol.group(1) if coincidencia_rol else ''

    if not nombre or not email or not password or not nombre_rol:
        return _r(
            'Para crear un usuario necesito: nombre, email, contraseña y rol. '
            'Ejemplo: "Crear usuario Ana Gómez email ana@correo.com '
            'contraseña Clave123 rol vendedor".'
        )

    if Usuario.objects.filter(email__iexact=email).exists():
        return _r(f'Ya existe un usuario con el email **{email}**.')

    rol = Rol.objects.filter(name__iexact=nombre_rol).first()
    if not rol:
        return _r(
            f'No existe el rol **{nombre_rol}**. Roles disponibles: '
            + ', '.join(Rol.objects.values_list('name', flat=True))
        )

    usuario = Usuario.objects.create(
        name=nombre,
        email=email,
        password=make_password(password),
        rol=rol,
    )

    return _r(
        f'✅ **Usuario creado correctamente**\n'
        f'• Nombre: {usuario.name}\n'
        f'• Email: {usuario.email}\n'
        f'• Rol: {usuario.rol.nombre_capitalizado()}',
        ['Ver usuarios']
    )


# ==========================================
# ACCIONES: VENTAS
# ==========================================

def _handle_venta(texto, texto_norm, usuario=None, session=None):
    if not _puede(usuario, 'vender'):
        return _respuesta_permiso('venta')

    items, spans = _extraer_items(texto_norm)

    if not items:
        producto, candidatos = _buscar_producto(texto_norm)

        if candidatos:
            if session is not None:
                session['ia_opciones'] = {
                    'accion': 'venta',
                    'ids': [p.pk for p in candidatos],
                }
            return _r(
                'Encontré varios productos parecidos. ¿Cuál quieres vender?\n\n'
                + '\n'.join(
                    f'{indice}. {p.nombre} (stock: {p.stock})'
                    for indice, p in enumerate(candidatos, start=1)
                )
                + '\n\nResponde con el número o el nombre completo.',
                [f'Vender 1 {candidatos[0].nombre}']
            )

        sugerencia = _sugerencia_producto(texto_norm)
        if sugerencia:
            return _r(
                f'No encontré ese producto. ¿Quisiste decir '
                f'**{sugerencia.nombre}** (stock: {sugerencia.stock})?\n\n'
                f'Escribe: "Vender 1 {sugerencia.nombre} a Cliente".',
                [f'Vender 1 {sugerencia.nombre}']
            )

        return _r(
            'No encontré el producto de la venta. Ejemplo: '
            '"Vender 2 Alimento Premium y 1 Juguete a Juan Pérez".',
            ['Ver productos']
        )

    for item in items:
        producto = item['producto']
        if item['cantidad'] <= 0:
            return _r('Las cantidades de la venta deben ser mayores que cero.')
        if producto.stock < item['cantidad']:
            return _r(
                f'❌ No hay suficiente inventario de **{producto.nombre}**.\n'
                f'• Stock disponible: {producto.stock}\n'
                f'• Cantidad solicitada: {item["cantidad"]}\n\n'
                f'Puedes reponer con: '
                f'"Agregar {item["cantidad"]} al stock de {producto.nombre}".',
                [f'Agregar {item["cantidad"]} al stock de {producto.nombre}']
            )

    texto_sin_productos = _quitar_spans(texto_norm, spans)
    cliente, candidatos_cliente = _buscar_cliente(texto_sin_productos)

    if candidatos_cliente:
        if session is not None:
            session['ia_opciones'] = {
                'accion': 'venta_cliente',
                'ids': [c.pk for c in candidatos_cliente],
            }
            session['ia_contexto'] = {
                'accion': 'venta',
                'productos': [
                    {'producto_id': item['producto'].pk,
                     'cantidad': item['cantidad']}
                    for item in items
                ],
                'paso': 'cliente',
            }
        return _r(
            'Encontré varios clientes parecidos. ¿A cuál le registro la venta?\n\n'
            + '\n'.join(
                f'{indice}. {c.nombre} ({c.email})'
                for indice, c in enumerate(candidatos_cliente, start=1)
            )
            + '\n\nResponde con el número o el nombre completo.',
            [f'Vender 1 {items[0]["producto"].nombre} a '
             f'{candidatos_cliente[0].nombre}']
        )

    aviso_cliente = ''
    if not cliente:
        resto = re.sub(r'\b\d[\d.,]*\b', ' ', texto_sin_productos)
        resto = re.sub(
            r'\b(descuento|metodo|método|pago|efectivo|tarjeta|'
            r'transferencia|nequi|daviplata)\b.*$',
            ' ',
            resto,
        )
        coincidencia = re.search(
            r'\b(?:a|para)\s+(?:el\s+|la\s+)?(.+)$',
            resto,
            re.IGNORECASE,
        )
        nombre_cliente = (
            _limpiar(coincidencia.group(1)) if coincidencia else ''
        )

        tokens_candidato = set(_tokenizar(nombre_cliente)) - STOPWORDS
        es_nombre_valido = (
            bool(tokens_candidato)
            and not tokens_candidato.issubset(PALABRAS_NO_CLIENTE)
        )

        if nombre_cliente and es_nombre_valido:
            nombre_cliente = nombre_cliente.title()
            cliente = Cliente.objects.create(
                nombre=nombre_cliente,
                email=_email_temporal(nombre_cliente),
            )
            _registrar_accion(
                usuario,
                'cliente_creado',
                f'Cliente creado automáticamente: {cliente.nombre}',
                entidad='cliente',
                entidad_id=cliente.pk,
                despues=_datos_cliente(cliente),
            )
            aviso_cliente = (
                f' (cliente creado automáticamente con email {cliente.email})'
            )
        else:
            cliente = _cliente_mostrador()
            aviso_cliente = ' (venta registrada a Cliente General)'

    subtotal = sum(
        (item['producto'].precio * item['cantidad'] for item in items),
        Decimal('0'),
    )
    descuento = _descuento_solicitado(texto_norm, subtotal)
    total = max(subtotal - descuento, Decimal('0'))
    metodo_pago = _metodo_pago(texto_norm)

    with transaction.atomic():
        bloqueados = {}
        for item in items:
            producto_bloqueado = Producto.objects.select_for_update().get(
                pk=item['producto'].pk
            )
            if producto_bloqueado.stock < item['cantidad']:
                return _r(
                    f'❌ El stock de **{producto_bloqueado.nombre}** cambió '
                    f'mientras procesaba la venta. '
                    f'Disponible ahora: {producto_bloqueado.stock}.'
                )
            bloqueados[producto_bloqueado.pk] = producto_bloqueado

        venta = Venta.objects.create(
            cliente=cliente,
            total=total,
            descuento=descuento,
            metodo_pago=metodo_pago,
            estado='pagada',
        )

        filas = []
        for item in items:
            producto_bloqueado = bloqueados[item['producto'].pk]
            cantidad = item['cantidad']
            subtotal_item = producto_bloqueado.precio * cantidad

            DetalleVenta.objects.create(
                venta=venta,
                producto=producto_bloqueado,
                cantidad=cantidad,
                precio_unitario=producto_bloqueado.precio,
                subtotal=subtotal_item,
            )

            producto_bloqueado.stock -= cantidad
            producto_bloqueado.save(update_fields=['stock'])

            filas.append([
                producto_bloqueado.nombre,
                str(cantidad),
                _formatear_moneda(producto_bloqueado.precio),
                _formatear_moneda(subtotal_item),
            ])

    _registrar_accion(
        usuario,
        'venta_creada',
        f'Venta #{venta.id} a {cliente.nombre} por {_formatear_moneda(total)}',
        entidad='venta',
        entidad_id=venta.id,
        despues={
            'items': [
                {'producto_id': item['producto'].pk,
                 'cantidad': item['cantidad']}
                for item in items
            ],
        },
    )

    if session is not None:
        session['ia_ultimo_producto'] = items[-1]['producto'].pk

    detalle = '\n'.join(
        f'• {item["cantidad"]} × {item["producto"].nombre} — '
        f'{_formatear_moneda(item["producto"].precio * item["cantidad"])}'
        for item in items
    )
    descuento_texto = (
        f'\n• Descuento: {_formatear_moneda(descuento)}'
        if descuento else ''
    )

    estado_stock = ', '.join(
        f'{item["producto"].nombre}: {bloqueados[item["producto"].pk].stock}'
        for item in items
    )

    return _r(
        f'✅ **Venta registrada correctamente**\n'
        f'• Venta: #{venta.id}\n'
        f'• Cliente: {cliente.nombre}{aviso_cliente}\n'
        f'• Productos:\n{detalle}\n'
        f'• Subtotal: {_formatear_moneda(subtotal)}{descuento_texto}\n'
        f'• Método de pago: {metodo_pago}\n'
        f'• Total: **{_formatear_moneda(total)}**\n'
        f'• Stock restante: {estado_stock}',
        ['¿Cuánto vendí hoy?', 'Deshacer última acción', 'Ver ventas'],
        tabla={
            'titulo': f'Venta #{venta.id}',
            'columnas': ['Producto', 'Cant.', 'Precio', 'Subtotal'],
            'filas': filas,
            'total': _formatear_moneda(total),
        },
    )


def _handle_compra(texto, texto_norm, usuario=None, session=None):
    """Registra una compra de inventario (uno o varios productos)."""
    if not _puede(usuario, 'compra'):
        return _respuesta_permiso('compra')

    items, spans = _extraer_items(texto_norm)

    if not items:
        producto, candidatos = _buscar_producto(texto_norm)

        if candidatos:
            if session is not None:
                session['ia_opciones'] = {
                    'accion': 'compra',
                    'ids': [p.pk for p in candidatos],
                }
            return _r(
                'Encontré varios productos parecidos. ¿De cuál quieres '
                'registrar la compra?\n\n'
                + '\n'.join(
                    f'{indice}. {p.nombre} (stock: {p.stock})'
                    for indice, p in enumerate(candidatos, start=1)
                )
                + '\n\nResponde con el número o el nombre completo.',
                [f'Registrar compra de 5 {candidatos[0].nombre} a 10000']
            )

        sugerencia = _sugerencia_producto(texto_norm)
        if sugerencia:
            return _r(
                f'No encontré ese producto. ¿Quisiste decir '
                f'**{sugerencia.nombre}**?\n\n'
                f'Escribe: "Registrar compra de 5 {sugerencia.nombre} a 10000".',
                [f'Registrar compra de 5 {sugerencia.nombre} a 10000']
            )

        return _r(
            'No encontré el producto de la compra. Ejemplo: '
            '"Registrar compra de 10 Alimento Premium a 20000 proveedor '
            'Distribuidora XYZ".',
            ['Ver productos']
        )

    for item in items:
        if item['cantidad'] <= 0:
            return _r('Las cantidades de la compra deben ser mayores que cero.')

    # Precio de compra por producto: se busca en el tramo posterior a su nombre.
    for indice, item in enumerate(items):
        siguiente = (
            items[indice + 1]['inicio'] if indice + 1 < len(items)
            else len(texto_norm)
        )
        segmento = texto_norm[item['fin']:siguiente]
        precio = _monto_tras(segmento, ('a', 'por', 'precio', 'costo'))

        if precio is None and item['producto'].costo is not None:
            precio = item['producto'].costo

        if precio is None or precio <= 0:
            return _r(
                f'Indica el costo de compra de **{item["producto"].nombre}**. '
                f'Ejemplo: "Registrar compra de {item["cantidad"]} '
                f'{item["producto"].nombre} a 20000".'
            )
        item['precio_compra'] = precio

    coincidencia_proveedor = re.search(
        r'\bproveedor\s*(?:de|:)?\s*(.+?)'
        r'(?=\s+(?:precio|costo|numero|factura)\b|$)',
        texto,
        re.IGNORECASE,
    )
    proveedor = (
        _limpiar(coincidencia_proveedor.group(1))
        if coincidencia_proveedor else 'Sin proveedor'
    )

    coincidencia_factura = re.search(
        r'\b(?:factura|numero)\s*(?:de|:)?\s*([\w-]+)',
        texto,
        re.IGNORECASE,
    )
    numero_factura = (
        _limpiar(coincidencia_factura.group(1))
        if coincidencia_factura else ''
    )

    total = sum(
        (item['precio_compra'] * item['cantidad'] for item in items),
        Decimal('0'),
    )

    with transaction.atomic():
        bloqueados = {}
        costos_antes = {}
        for item in items:
            producto_bloqueado = Producto.objects.select_for_update().get(
                pk=item['producto'].pk
            )
            bloqueados[producto_bloqueado.pk] = producto_bloqueado
            costos_antes[producto_bloqueado.pk] = (
                str(producto_bloqueado.costo)
                if producto_bloqueado.costo is not None else None
            )

        compra = Compra.objects.create(
            proveedor=proveedor,
            numero_factura=numero_factura or None,
            total=total,
        )

        filas = []
        for item in items:
            producto_bloqueado = bloqueados[item['producto'].pk]
            cantidad = item['cantidad']
            subtotal_item = item['precio_compra'] * cantidad

            DetalleCompra.objects.create(
                compra=compra,
                producto=producto_bloqueado,
                cantidad=cantidad,
                precio_compra=item['precio_compra'],
                subtotal=subtotal_item,
            )

            producto_bloqueado.stock += cantidad
            producto_bloqueado.costo = item['precio_compra']
            producto_bloqueado.save(update_fields=['stock', 'costo'])

            filas.append([
                producto_bloqueado.nombre,
                str(cantidad),
                _formatear_moneda(item['precio_compra']),
                _formatear_moneda(subtotal_item),
            ])

    _registrar_accion(
        usuario,
        'compra_creada',
        f'Compra #{compra.id} a {compra.proveedor} por '
        f'{_formatear_moneda(total)}',
        entidad='compra',
        entidad_id=compra.id,
        antes={'costos': costos_antes},
        despues={
            'items': [
                {'producto_id': item['producto'].pk,
                 'cantidad': item['cantidad']}
                for item in items
            ],
        },
    )

    detalle = '\n'.join(
        f'• {item["cantidad"]} × {item["producto"].nombre} — '
        f'{_formatear_moneda(item["precio_compra"])} c/u'
        for item in items
    )

    return _r(
        f'✅ **Compra registrada correctamente**\n'
        f'• Compra: #{compra.id}\n'
        f'• Proveedor: {compra.proveedor}\n'
        f'• Productos:\n{detalle}\n'
        f'• Total: **{_formatear_moneda(total)}**\n'
        f'• Stock actualizado: '
        + ', '.join(
            f'{item["producto"].nombre}: '
            f'{bloqueados[item["producto"].pk].stock}'
            for item in items
        ),
        ['¿Qué productos tienen bajo stock?', '¿Cuánto he comprado este mes?'],
        tabla={
            'titulo': f'Compra #{compra.id}',
            'columnas': ['Producto', 'Cant.', 'Costo', 'Subtotal'],
            'filas': filas,
            'total': _formatear_moneda(total),
        },
    )


# ==========================================
# CONFIRMACIONES
# ==========================================

def _es_afirmacion(texto_norm):
    return texto_norm in {
        'si', 'sí', 'confirmo', 'confirmar', 'dale', 'hazlo', 'ok', 'vale',
        'claro', 'correcto', 'adelante', 'si confirmo', 'confirmado',
        'si hazlo', 'sí hazlo', 'de acuerdo', 'por supuesto',
    } or texto_norm.startswith('si ') or texto_norm.startswith('sí ')


def _es_negacion(texto_norm):
    return texto_norm in {
        'no', 'cancelar', 'cancela', 'mejor no', 'no gracias', 'olvidalo',
        'no confirmo', 'negativo',
    } or texto_norm.startswith('no ')


def _ejecutar_pendiente(pendiente, usuario=None):
    tipo = pendiente.get('tipo')
    id_registro = pendiente.get('id')
    nombre = pendiente.get('nombre', '')

    if tipo in ('eliminar_producto', 'eliminar_cliente'):
        return _respuesta_sin_edicion()

    if tipo == 'eliminar_producto':
        producto = Producto.objects.filter(pk=id_registro).first()
        if not producto:
            return _r('El producto ya no existe.')

        datos_antes = _datos_producto(producto)

        try:
            producto.delete()
        except ProtectedError:
            return _r(
                f'❌ No se puede eliminar **{nombre}** porque aparece en ventas '
                'o compras registradas. Elimina primero esos registros.'
            )

        _registrar_accion(
            usuario,
            'producto_eliminado',
            f'Producto eliminado: {nombre}',
            entidad='producto',
            entidad_id=id_registro,
            antes=datos_antes,
        )

        return _r(
            f'✅ Producto **{nombre}** eliminado correctamente. '
            'Puedes recuperarlo con "deshacer última acción".',
            ['Deshacer última acción', 'Ver productos', 'Resumen de la tienda']
        )

    if tipo == 'eliminar_cliente':
        cliente = Cliente.objects.filter(pk=id_registro).first()
        if not cliente:
            return _r('El cliente ya no existe.')

        datos_antes = _datos_cliente(cliente)

        try:
            cliente.delete()
        except ProtectedError:
            return _r(
                f'❌ No se puede eliminar a **{nombre}** porque tiene ventas '
                'registradas.'
            )

        _registrar_accion(
            usuario,
            'cliente_eliminado',
            f'Cliente eliminado: {nombre}',
            entidad='cliente',
            entidad_id=id_registro,
            antes=datos_antes,
        )

        return _r(
            f'✅ Cliente **{nombre}** eliminado correctamente. '
            'Puedes recuperarlo con "deshacer última acción".',
            ['Deshacer última acción', 'Lista de clientes']
        )

    return _r('No había ninguna acción pendiente.')


# ==========================================
# PUNTO DE ENTRADA DEL CHAT
# ==========================================

def _respuesta_historial(session):
    historial = (session or {}).get('ia_historial', [])
    if not historial:
        return _r(
            'Todavía no hay mensajes en esta conversación.',
            ['Ayuda', 'Resumen de la tienda'],
        )

    lineas = []
    for entrada in historial[-10:]:
        rol = 'Tú' if entrada.get('rol') == 'usuario' else 'Homero IA'
        texto = (entrada.get('texto') or '').replace('\n', ' ')
        lineas.append(f'• **{rol}:** {texto[:140]}')

    return _r(
        '🗂️ **Últimos mensajes de esta conversación:**\n\n'
        + '\n'.join(lineas),
        ['Limpiar chat', 'Ayuda'],
    )


def _continuar_contexto(texto, texto_norm, usuario, session):
    """Resuelve respuestas cortas a preguntas previas del asistente."""
    contexto = session.get('ia_contexto') if session is not None else None
    if not contexto:
        return None

    accion = contexto.get('accion')
    paso = contexto.get('paso')

    if accion in ('precio', 'stock'):
        session.pop('ia_contexto', None)
        return _respuesta_sin_edicion()

    producto = Producto.objects.filter(
        pk=contexto.get('producto_id')
    ).first()

    if accion == 'precio' and paso == 'monto':
        monto = _monto(texto_norm)
        if producto and monto is not None and monto > 0:
            session.pop('ia_contexto', None)
            return _aplicar_precio(producto, monto, usuario)
        session.pop('ia_contexto', None)
        return None

    if accion == 'stock' and paso == 'cantidad':
        cantidad = _cantidad(texto_norm)
        if producto and cantidad is not None and cantidad >= 0:
            session.pop('ia_contexto', None)
            return _aplicar_stock(
                producto, cantidad, contexto.get('fijar', False), usuario
            )
        session.pop('ia_contexto', None)
        return None

    if accion == 'venta' and paso == 'cantidad':
        cantidad = _cantidad(texto_norm)
        if producto and cantidad and cantidad > 0:
            session.pop('ia_contexto', None)
            resultado, _, _ = _responder(
                f'vender {cantidad} {producto.nombre}', usuario, session
            )
            return resultado
        session.pop('ia_contexto', None)
        return None

    if accion == 'compra' and paso == 'detalle':
        cantidad = _cantidad(texto_norm)
        precio = _monto_tras(texto_norm, ('a', 'por', 'costo', 'precio'))
        if precio is None:
            numeros = re.findall(r'\d[\d.,]*', texto_norm)
            if len(numeros) >= 2:
                precio = _monto(numeros[1])
        if producto and cantidad and cantidad > 0 and precio and precio > 0:
            session.pop('ia_contexto', None)
            resultado, _, _ = _responder(
                f'registrar compra de {cantidad} {producto.nombre} a {precio}',
                usuario,
                session,
            )
            return resultado
        session.pop('ia_contexto', None)
        return None

    if accion == 'venta' and paso == 'cliente':
        items = contexto.get('productos') or []
        cliente, _ = _buscar_cliente(texto_norm)

        if not cliente:
            tokens = set(_tokenizar(texto_norm)) - STOPWORDS
            valido = (
                tokens
                and not tokens.issubset(PALABRAS_NO_CLIENTE)
                and not re.fullmatch(r'[\d\s.,]+', texto_norm)
            )
            if valido:
                nombre = texto.strip().title()
                cliente = Cliente.objects.create(
                    nombre=nombre,
                    email=_email_temporal(nombre),
                )
                _registrar_accion(
                    usuario,
                    'cliente_creado',
                    f'Cliente creado automáticamente: {cliente.nombre}',
                    entidad='cliente',
                    entidad_id=cliente.pk,
                    despues=_datos_cliente(cliente),
                )

        if cliente and items:
            partes = []
            for item in items:
                prod = Producto.objects.filter(
                    pk=item.get('producto_id')
                ).first()
                if prod:
                    partes.append(f'{item.get("cantidad", 1)} {prod.nombre}')
            if partes:
                session.pop('ia_contexto', None)
                session.pop('ia_opciones', None)
                resultado, _, _ = _responder(
                    'vender ' + ' y '.join(partes) + f' a {cliente.nombre}',
                    usuario,
                    session,
                )
                return resultado

        session.pop('ia_contexto', None)
        return None

    session.pop('ia_contexto', None)
    return None


def _seleccionar_opcion(texto_norm, session, usuario):
    """Resuelve respuestas como '2' o 'el segundo' sobre una lista mostrada."""
    opciones = session.get('ia_opciones') if session is not None else None
    if not opciones:
        return None

    ids = opciones.get('ids') or []
    indice = None

    coincidencia = re.fullmatch(
        r'(?:la\s+|el\s+)?(\d{1,2})(?:[.)])?', texto_norm
    )
    if coincidencia:
        indice = int(coincidencia.group(1)) - 1
    else:
        ordinales = {
            'primero': 0, 'primera': 0, 'segundo': 1, 'segunda': 1,
            'tercero': 2, 'tercera': 2, 'cuarto': 3, 'cuarta': 3,
            'quinto': 4, 'quinta': 4,
        }
        for palabra, posicion in ordinales.items():
            if re.search(r'\b' + palabra + r'\b', texto_norm):
                indice = posicion
                break

    if indice is None or not (0 <= indice < len(ids)):
        return None

    accion = opciones.get('accion')
    session.pop('ia_opciones', None)

    if accion == 'venta_cliente':
        cliente = Cliente.objects.filter(pk=ids[indice]).first()
        contexto = session.get('ia_contexto') or {}
        items = contexto.get('productos') or []
        if cliente and items:
            partes = []
            for item in items:
                prod = Producto.objects.filter(
                    pk=item.get('producto_id')
                ).first()
                if prod:
                    partes.append(f'{item.get("cantidad", 1)} {prod.nombre}')
            if partes:
                session.pop('ia_contexto', None)
                resultado, _, _ = _responder(
                    'vender ' + ' y '.join(partes) + f' a {cliente.nombre}',
                    usuario,
                    session,
                )
                return resultado
        return _r('Ese cliente ya no existe.')

    producto = Producto.objects.filter(pk=ids[indice]).first()
    if not producto:
        return _r('Ese producto ya no existe.')

    if accion == 'precio':
        return _respuesta_sin_edicion()

    if accion == 'stock':
        return _respuesta_sin_edicion()

    if accion == 'venta':
        session['ia_contexto'] = {
            'accion': 'venta',
            'producto_id': producto.pk,
            'paso': 'cantidad',
        }
        return _r(
            f'¿Cuántas unidades de **{producto.nombre}** quieres vender?\n'
            f'Stock actual: {producto.stock}.'
        )

    if accion == 'compra':
        session['ia_contexto'] = {
            'accion': 'compra',
            'producto_id': producto.pk,
            'paso': 'detalle',
        }
        return _r(
            f'Indica cantidad y costo de **{producto.nombre}**.\n'
            'Ejemplo: "5 a 10000".'
        )

    if accion == 'ver':
        if session is not None:
            session['ia_ultimo_producto'] = producto.pk
        return _respuesta_detalle_producto(producto)

    return None


def _responder(texto, usuario=None, session=None):
    texto_norm = normalizar(texto)

    # 1. Confirmaciones pendientes (eliminaciones)
    if session is not None:
        pendiente = session.get('ia_pendiente')
        if pendiente:
            if _es_afirmacion(texto_norm):
                session.pop('ia_pendiente', None)
                return _ejecutar_pendiente(pendiente, usuario), 'confirmacion', True
            if _es_negacion(texto_norm):
                session.pop('ia_pendiente', None)
                return _r('Acción cancelada. No se modificó ningún registro.'), 'cancelacion', True
            session.pop('ia_pendiente', None)

    # 2. Seleccion por numero u ordinal de una lista mostrada
    if session is not None:
        seleccion = _seleccionar_opcion(texto_norm, session, usuario)
        if seleccion is not None:
            return seleccion, 'seleccion', True

    # 3. Respuesta a una pregunta previa (multi-turno)
    if session is not None:
        continuacion = _continuar_contexto(texto, texto_norm, usuario, session)
        if continuacion is not None:
            return continuacion, 'seguimiento', True

    # 4. "y sumale 5" usando el ultimo producto de la conversacion
    if session is not None and _coincide(
        texto_norm,
        r'\b(sumale|suma|agregale|agrega|anade|anadele|incrementa)\b',
    ):
        cantidad = _cantidad(texto_norm)
        producto, _ = _buscar_producto(texto_norm)
        if cantidad and not producto:
            ultimo = session.get('ia_ultimo_producto')
            producto = Producto.objects.filter(pk=ultimo).first()
            if producto:
                return (
                    _aplicar_stock(producto, cantidad, False, usuario),
                    'stock',
                    True,
                )

    # 5. Ayuda y saludos
    if _coincide(
        texto_norm,
        r'\b(ayuda|que puedes hacer|que sabes hacer|comandos|opciones|'
        r'capacidades|como funcionas)\b'
    ):
        return _respuesta_ayuda(), 'ayuda', True

    if re.fullmatch(
        r'(hola|holi|buenas|buenos dias|buenas tardes|buenas noches|hey|'
        r'saludos|que tal)[!.\s]*',
        texto_norm
    ):
        nombre = getattr(usuario, 'name', '') or ''
        saludo = f'¡Hola, {nombre}!' if nombre else '¡Hola!'
        return _r(
            f'{saludo} 👋 Soy **Homero IA**, tu asistente local. '
            'Puedo consultar inventario, ventas, clientes y también ejecutar '
            'acciones como crear productos o registrar ventas.\n\n'
            '¿Qué necesitas?',
            [
                '¿Qué productos tienen bajo stock?',
                'Resumen de la tienda',
                '¿Qué me recomiendas comprar?',
                'Ayuda',
            ]
        ), 'saludo', True

    if re.fullmatch(
        r'(gracias|muchas gracias|gracias totales|muy amable)[!.\s]*',
        texto_norm
    ):
        return _r(
            '¡Con gusto! 🐾 Estoy aquí para ayudarte con la tienda.',
            ['Resumen de la tienda', '¿Qué productos tienen bajo stock?']
        ), 'agradecimiento', True

    # 6. Deshacer ultima accion
    if _coincide(
        texto_norm,
        r'\b(deshacer|deshaz|revertir|reviert|anular|anula)\b',
    ):
        return _deshacer_ultima_accion(usuario), 'deshacer', True

    # 7. Historial de la conversacion
    if _coincide(
        texto_norm,
        r'\b(historial|conversacion|mensajes anteriores|que te pregunte)\b',
    ):
        return _respuesta_historial(session), 'historial', True

    # 8. Generar descripciones
    if (
        _coincide(
            texto_norm,
            r'\b(generar|genera|redactar|redacta|escribir|escribe|crear|crea)\b'
        )
        and _coincide(texto_norm, r'\bdescripcion\b')
    ) or _coincide(texto_norm, r'\bdescripcion\b.*\b(para|de)\b'):
        return _respuesta_descripcion(texto, texto_norm), 'descripcion', True

    # 9. Eliminaciones (la IA no elimina registros)
    if (
        _coincide(texto_norm, r'\b(eliminar|elimina|borrar|borra|quitar|quita)\b')
        and _coincide(texto_norm, r'\b(productos?|clientes?)\b')
    ):
        return _respuesta_sin_edicion(), 'eliminar', True

    # 9b. Cambios de stock (la IA no edita inventario)
    if (
        _coincide(texto_norm, r'\b(stock|existencias|inventario|unidades)\b')
        and _coincide(
            texto_norm,
            r'\b(agregar|agrega|sumar|suma|anadir|anade|ingresar|ingresa|'
            r'incrementar|incrementa|actualizar|actualiza|poner|pon|fijar|fija)\b'
        )
        and not _coincide(texto_norm, r'\bprecio\b')
    ):
        return _respuesta_sin_edicion(), 'stock', True

    # 10. Crear productos
    if (
        _coincide(texto_norm, r'\b(crear|crea|agregar|agrega|registrar|registra|nuevo|nueva)\b')
        and _coincide(texto_norm, r'\bproductos?\b')
    ):
        return _handle_crear_producto(texto, texto_norm, usuario), 'crear_producto', True

    # 11. Crear categorias
    if (
        _coincide(texto_norm, r'\b(crear|crea|agregar|agrega|registrar|registra|nueva?)\b')
        and _coincide(texto_norm, r'\bcategorias?\b')
    ):
        return _handle_crear_categoria(texto, texto_norm, usuario), 'crear_categoria', True

    # 12. Crear clientes
    if (
        _coincide(texto_norm, r'\b(crear|crea|agregar|agrega|registrar|registra|nuevo|nueva)\b')
        and _coincide(texto_norm, r'\bclientes?\b')
    ):
        return _handle_crear_cliente(texto, texto_norm, usuario), 'crear_cliente', True

    # 13. Crear usuarios (solo administradores)
    if (
        _coincide(texto_norm, r'\b(crear|crea|agregar|agrega|registrar|registra|nuevo|nueva)\b')
        and _coincide(texto_norm, r'\busuarios?\b')
    ):
        return _handle_crear_usuario(texto, texto_norm, usuario), 'crear_usuario', True

    # 14. Registrar ventas (uno o varios productos)
    if (
        _coincide(texto_norm, r'\b(vender|vende|registrar venta|registra venta|'
                              r'nueva venta|crear venta|facturar)\b')
        and not _coincide(
            texto_norm,
            r'\b(cuanto|cuantos|total|resumen|listar|lista|mostrar|muestra|'
            r'ultimas|ultimos|top|mejor)\b'
        )
    ):
        return _handle_venta(
            texto, texto_norm, usuario, session
        ), 'venta', True

    # 15. Actualizar precio
    if (
        _coincide(texto_norm, r'\bprecios?\b')
        and _coincide(
            texto_norm,
            r'\b(cambiar|cambia|actualizar|actualiza|modificar|modifica|'
            r'poner|pon|fijar|fija|subir|sube|bajar|baja)\b'
        )
    ):
        return _respuesta_sin_edicion(), 'precio', True

    # 16. Actualizar stock
    if (
        _coincide(texto_norm, r'\b(stock|existencias|inventario|unidades)\b')
        and _coincide(
            texto_norm,
            r'\b(agregar|agrega|sumar|suma|anadir|anade|ingresar|ingresa|'
            r'incrementar|incrementa|actualizar|actualiza|poner|pon|fijar|fija)\b'
        )
    ):
        return _respuesta_sin_edicion(), 'stock', True

    # 17. Consultas de stock bajo
    if _coincide(
        texto_norm,
        r'\b(stock bajo|bajo stock|bajos de stock|poco stock|sin stock|'
        r'agotad|agotados|faltan|reponer|reabastecer|inventario bajo|'
        r'bajo inventario|stock critico|alerta de stock)\b'
    ) or (
        _coincide(texto_norm, r'\bstock\b')
        and _coincide(
            texto_norm,
            r'\b(bajo|baja|bajos|bajas|critico|critica|minimo|minima|alerta|alertas)\b'
        )
    ):
        return _respuesta_stock_bajo(), 'stock_bajo', True

    # 18. Analitica avanzada
    if _coincide(
        texto_norm,
        r'\b(utilidad|utilidades|ganancia|ganancias|gane|margen|rentabilidad)\b',
    ):
        return _respuesta_utilidad(texto_norm), 'utilidad', True

    if _coincide(
        texto_norm,
        r'\b(comparativa|comparar|comparacion|crecimiento|crecio|'
        r'mes anterior|vs|versus)\b',
    ):
        return _respuesta_comparativa(), 'comparativa', True

    if _coincide(
        texto_norm,
        r'\b(mejor(?:es)? cliente|cliente que mas|clientes que mas|'
        r'ranking de clientes|top clientes)\b',
    ):
        return _respuesta_mejor_cliente(), 'mejor_cliente', True

    if _coincide(
        texto_norm,
        r'\b(ticket promedio|promedio por venta|venta promedio|ticket medio)\b',
    ):
        return _respuesta_ticket_promedio(texto_norm), 'ticket_promedio', True

    if _coincide(
        texto_norm,
        r'\b(ventas? por categoria|categoria que mas|que categoria vende|'
        r'categorias? mas vendidas?)\b',
    ):
        return _respuesta_ventas_categoria(texto_norm), 'ventas_categoria', True

    if _coincide(
        texto_norm,
        r'\b(sin rotacion|no se venden|no se ha vendido|baja rotacion|'
        r'productos quietos|inmovilizado|capital inmovilizado)\b',
    ):
        return _respuesta_sin_rotacion(), 'sin_rotacion', True

    if _coincide(
        texto_norm,
        r'\b(alertas?|novedades|que debo revisar|pendientes)\b',
    ):
        return _respuesta_alertas(), 'alertas', True

    # 19. Recomendaciones
    if _coincide(
        texto_norm,
        r'\b(recomienda|recomiendas|recomiendame|recomiendan|recomendar|'
        r'recomendacion|recomendaciones|sugiere|sugiereme|sugerencia|'
        r'sugerencias|que comprar|que compro|debo comprar|reponer|'
        r'reabastecer|pedido sugerido)\b'
    ):
        return _respuesta_recomendaciones(), 'recomendaciones', True

    # 20. Registrar compras de inventario
    if (
        (
            _coincide(
                texto_norm,
                r'\b(registrar|registra|crear|crea|nueva|nuevo|ingresar|ingresa)\b'
            )
            and _coincide(texto_norm, r'\bcompras?\b')
        )
        or (
            _coincide(texto_norm, r'\bcomprar\b')
            and re.search(r'\d', texto_norm)
        )
    ):
        return _handle_compra(
            texto, texto_norm, usuario, session
        ), 'compra', True

    # 21. Resumen / analisis
    if _coincide(
        texto_norm,
        r'\b(resumen|analisis|analiza|como va|estado de la tienda|'
        r'estado del negocio|panorama|informe|reporte|dashboard)\b'
    ):
        return _respuesta_resumen(), 'resumen', True

    # 22. Productos mas vendidos
    if _coincide(
        texto_norm,
        r'\b(mas vendido|mas vendidos|top|mejores vendidos|producto estrella|'
        r'mayor rotacion|se vende mas|ranking)\b'
    ):
        return _respuesta_top_productos(texto_norm), 'top_productos', True

    # 23. Ventas
    if (
        _coincide(
            texto_norm,
            r'\b(ventas?|vendi|vendido|vendio|vendieron|facturacion|facturado|'
            r'facture|ingresos|recaudado)\b'
        )
        and _coincide(
            texto_norm,
            r'\b(cuanto|cuantos|total|hoy|ayer|semana|mes|ano|ultimas|'
            r'ultimos|lista|listar|muestra|mostrar|resumen|detalle)\b'
        )
    ):
        return _respuesta_ventas(texto_norm), 'ventas', True

    # 24. Compras
    if (
        _coincide(
            texto_norm,
            r'\b(compras?|comprado|compre|compraron|gastos?|gastado|gaste)\b'
        )
        and _coincide(
            texto_norm,
            r'\b(cuanto|cuantos|total|hoy|ayer|semana|mes|ano|ultimas|'
            r'ultimos|lista|listar|muestra|mostrar|resumen|detalle)\b'
        )
    ):
        return _respuesta_compras(texto_norm), 'compras', True

    # 25. Clientes
    if _coincide(texto_norm, r'\bclientes?\b'):
        return _respuesta_clientes(texto_norm), 'clientes', True

    # 26. Categorias
    if _coincide(texto_norm, r'\bcategorias?\b'):
        return _respuesta_categorias(), 'categorias', True

    # 27. Detalle de un producto
    producto, candidatos = _buscar_producto(texto_norm)

    # Si hay un verbo de acción y una cantidad, no es una consulta de ficha:
    # se deja que el clasificador (Ollama) reconstruya la orden segura.
    accion_con_cantidad = (
        _cantidad(texto_norm) is not None
        and _coincide(
            texto_norm,
            r'\b(aumentar|aumenta|subir|sube|agregar|agrega|sumar|suma|'
            r'incrementar|incrementa|poner|pon|bajar|baja|quitar|quita|'
            r'vender|vende|comprar|compra|cambiar|cambia|fijar|fija)\b',
        )
    )

    if producto and not accion_con_cantidad:
        if session is not None:
            session['ia_ultimo_producto'] = producto.pk
        return _respuesta_detalle_producto(producto), 'detalle_producto', True

    if candidatos and not accion_con_cantidad and _coincide(
        texto_norm, r'\b(precio|stock|cuanto|producto|busca|buscar|ver)\b'
    ):
        if session is not None:
            session['ia_opciones'] = {
                'accion': 'ver',
                'ids': [p.pk for p in candidatos],
            }
        return _r(
            'Encontré varios productos parecidos. ¿A cuál te refieres?\n\n'
            + '\n'.join(
                f'{indice}. {p.nombre} — {_formatear_moneda(p.precio)} '
                f'(stock: {p.stock})'
                for indice, p in enumerate(candidatos, start=1)
            )
            + '\n\nResponde con el número o el nombre completo.',
            [f'Ver {candidatos[0].nombre}']
        ), 'producto_ambiguo', True

    # 27b. Precio o stock de un producto que no existe: no se consulta al
    # modelo, porque el sistema ya sabe que no está en el catálogo.
    if not accion_con_cantidad and _coincide(
        texto_norm,
        r'\b(cuanto|cuanta|precio|precios|cuesta|cuestan|vale|valen|'
        r'stock|existencias|disponible|disponibles)\b',
    ) and _coincide(
        texto_norm,
        r'\b(producto|productos|alimento|alimentos|comida|juguete|'
        r'collar|arena|shampoo|medicamento|antipulgas|desparasitante)\b',
    ):
        return _r(
            'No encontré ese producto en el catálogo.\n\n'
            'Revisa el nombre o consulta la lista completa de productos.',
            ['Ver productos', '¿Qué productos tienen bajo stock?', 'Ayuda'],
        ), 'producto_no_encontrado', True

    # 28. Lista o conteo de productos
    if _coincide(
        texto_norm,
        r'\b(productos?|inventario|catalogo|precios?|existencias)\b'
    ):
        if _coincide(texto_norm, r'\b(cuantos|cuantas|total|numero)\b'):
            return _respuesta_conteo_productos(), 'conteo_productos', True
        return _respuesta_lista_productos(texto_norm), 'lista_productos', True

    # 29. Fallback con sugerencia difusa
    sugerencia = _sugerencia_producto(texto_norm)
    if sugerencia:
        return _r(
            f'No entendí del todo, pero creo que te refieres a '
            f'**{sugerencia.nombre}**. ¿Quieres ver su ficha?\n\n'
            f'Escribe: "Ver {sugerencia.nombre}".',
            [f'Ver {sugerencia.nombre}', 'Ayuda'],
        ), 'sugerencia', False

    return _r(
        'No entendí del todo esa solicitud. Puedo ayudarte con inventario, '
        'ventas, compras, clientes, recomendaciones y acciones como crear '
        'productos o registrar ventas.\n\n'
        'Escribe **"ayuda"** para ver ejemplos.',
        [
            'Ayuda',
            '¿Qué productos tienen bajo stock?',
            'Resumen de la tienda',
            '¿Qué me recomiendas comprar?',
        ]
    ), 'no_entendido', False


# ==========================================
# CAPA HÍBRIDA: OLLAMA + REGLAS
# ==========================================

# Intenciones de solo lectura: se puede usar la reformulación del modelo.
_INTENCIONES_SOLO_LECTURA = {
    'ayuda', 'saludo', 'historial', 'descripcion', 'stock_bajo', 'utilidad',
    'comparativa', 'mejor_cliente', 'ticket_promedio', 'ventas_categoria',
    'sin_rotacion', 'alertas', 'recomendaciones', 'resumen', 'top_productos',
    'ventas', 'compras', 'clientes', 'categorias', 'detalle_producto',
    'lista_productos', 'pregunta_mascota',
}

# Acciones que escriben en BD: se reconstruye un comando con datos validados.
_INTENCIONES_ACCION = {
    'crear_producto', 'crear_categoria', 'crear_cliente', 'crear_usuario',
    'venta', 'compra', 'precio', 'stock', 'eliminar_producto',
    'eliminar_cliente', 'deshacer',
}


_CUIDADO_MASCOTA = (
    r'\b(aliment|alimentar|comer|come|comida|dieta|racion|porcion|dar|'
    r'prohibid|toxic|veneno|intoxic|comestible|salud|veterin|vacuna|'
    r'vacun|desparasit|parasit|enferm|urgencia|sintom|dolor|cuidado|'
    r'higiene|bano|banar|cepill|ejercicio|paseo|rascador|juguete|vomit|'
    r'diarrea|fiebre|pulga|garrapata|esteril|castra|celo|embaraz|ansiedad|'
    r'ladra|maulla|llora|dormir|duerme|recomiend|recomendacion|sugiere|'
    r'sugerencia|consejo|aconseja|sobrepeso|obesidad|gordo|gorda|adelgazar|'
    r'nutricion|pelaje|piel|oreja|diente|dental)\w*\b'
)

# Si el mensaje es una operación del negocio, nunca es una consulta de cuidado.
_NEGOCIO_MASCOTA = (
    r'\b(vender|vende|vendi|vendido|facturar|factura|facturacion|cobrar|'
    r'crear|crea|registrar|registra|agregar|agrega|anadir|eliminar|'
    r'elimina|borrar|borra|comprar|compra|precio|precios|cuesta|cuestan|'
    r'vale|valen|stock|inventario|producto|productos|catalogo|reporte|'
    r'resumen|utilidad|margen|cliente|clientes|proveedor|pedido)\b'
)


def _es_pregunta_mascota(texto_norm):
    """Detecta consultas de cuidado sin confundirlas con operaciones."""
    if not _coincide(
        texto_norm,
        r'\b(perro|perros|gato|gatos|cachorro|felin|canin|mascota|mascotas)\b',
    ):
        return False
    if _coincide(texto_norm, _NEGOCIO_MASCOTA):
        return False
    return _coincide(texto_norm, _CUIDADO_MASCOTA)


_ETIQUETAS_CONOCIMIENTO = {
    'signos_alerta': 'Signos de alerta',
    'prevencion': 'Prevención',
    'primeros_socorros': 'Primeros auxilios',
    'alimentos_prohibidos': 'Alimentos prohibidos',
    'desparasitacion': 'Desparasitación',
    'obesidad_riesgo': 'Riesgo de obesidad',
    'hidratacion_critica': 'Hidratación',
    'obligacion_carnica': 'Alimentación carnívora',
    'requisitos_nutricionales': 'Requisitos nutricionales',
    'porcentaje_diario': 'Porcentaje diario',
    'señales_bienestar': 'Señales de bienestar',
    'limpieza_orejas': 'Limpieza de orejas',
    'consulta_veterinaria': 'Consulta veterinaria',
    'agua_siempre': 'Agua siempre disponible',
    'neurologicos': 'Neurológicos',
    'de_urgencias': 'De urgencias',
}


def _respuesta_pregunta_mascota(texto_norm):
    """Responde preguntas de cuidado usando la base de conocimiento editable."""
    tema = None
    sub = None
    es_prohibicion = _coincide(
        texto_norm,
        r'\b(no|nunca|evitar|prohibid|toxic|veneno|intoxic|peligros)\w*\b',
    )
    if _coincide(
        texto_norm,
        r'\b(aliment|comer|come|comida|dieta|racion|porcion|dar|prohibid|'
        r'toxic|veneno|intoxic|comestible|sobrepeso|obesidad|gordo|gorda|'
        r'adelgazar|nutricion)\w*\b',
    ):
        tema = 'alimentacion'
        sub = 'gatos' if _coincide(texto_norm, r'\b(gato|gatos|felin)\b') else (
            'perros' if _coincide(texto_norm, r'\b(perro|perros|canin|cachorro)\b')
            else 'general'
        )
    elif _coincide(
        texto_norm,
        r'\b(salud|veterin|vacuna|desparasit|enferm|urgencia|sintom|dolor|'
        r'vomit|diarrea|fiebre|pulga|garrapata|esteril|castra)\w*\b',
    ):
        tema = 'salud'
    elif _coincide(
        texto_norm,
        r'\b(cuidado|higiene|bano|banar|cepill|ejercicio|paseo|rascador|'
        r'juguete)\w*\b',
    ):
        tema = 'cuidado_general'

    if not tema:
        return _r(
            'Puedo ayudarte con alimentación, salud y cuidado general. '
            'Por ejemplo: "¿Qué no le puedo dar a mi perro?" o '
            '"¿Cada cuánto debo cepillar a mi gato?".',
            ['Qué no le puedo dar a mi perro', 'Cada cuánto cepillar a mi gato', 'Ayuda'],
        )

    datos = obtener_conocimiento(tema, sub)
    if not datos:
        return _r('No tengo información cargada para ese tema.', ['Ayuda'])

    mascota = (
        'gato' if _coincide(texto_norm, r'\b(gato|gatos|felin)\b')
        else 'perro' if _coincide(texto_norm, r'\b(perro|perros|canin|cachorro)\b')
        else 'mascota'
    )

    if _coincide(texto_norm, r'\b(pulgas?|garrapatas?)\b'):
        return _r(
            f'**Pulgas o garrapatas en tu {mascota}**\n\n'
            '• Usa un antiparasitario indicado para la especie, el peso y la edad.\n'
            '• No apliques productos para perro en gatos: pueden ser tóxicos.\n'
            '• Lava su cama y aspira alfombras; repite el tratamiento según '
            'el fabricante.\n'
            '• Si hay heridas, apatía o fiebre, consulta al veterinario.\n\n'
            '⚠️ Esta información es orientativa. Ante cualquier síntoma, '
            'consulta a un veterinario.',
            ['Cada cuánto desparasitar a mi perro', 'Salud de mi gato', 'Ayuda'],
        )

    if _coincide(
        texto_norm,
        r'\b(vomit|diarrea|sangre|fiebre|convuls|intoxic|veneno|golpe|'
        r'respirar|decaid|no come|no bebe)\w*\b',
    ):
        return _r(
            f'**Signos de alerta en tu {mascota}**\n\n'
            '• Vómitos o diarrea por más de 24 horas, sangre o decaimiento '
            'requieren revisión veterinaria.\n'
            '• Mantén agua fresca y no administres medicamentos humanos.\n'
            '• Si es un cachorro, hay vómitos repetidos o dificultad para '
            'respirar, acude cuanto antes.\n\n'
            '⚠️ Esta información es orientativa. Ante cualquier síntoma, '
            'consulta a un veterinario.',
            ['Salud de mi gato', 'Cada cuánto desparasitar a mi perro', 'Ayuda'],
        )

    if _coincide(texto_norm, r'\b(sobrepeso|obesidad|gordo|gorda|adelgazar)\b'):
        return _r(
            f'**Control de peso en tu {mascota}**\n\n'
            '• Ajusta la porción al peso ideal y al nivel de actividad, '
            'no solo al peso actual.\n'
            '• Divide la comida en 2 o 3 tomas y reduce los premios calóricos.\n'
            '• Aumenta el juego y los paseos de forma gradual.\n'
            '• Un plan de adelgazamiento debe supervisarlo un veterinario.\n\n'
            '⚠️ Esta información es orientativa. Ante cualquier síntoma, '
            'consulta a un veterinario.',
            ['Qué le puedo dar a mi perro', 'Cada cuánto sacar a pasear a mi perro', 'Ayuda'],
        )

    if es_prohibicion and isinstance(datos, dict) and datos.get('alimentos_prohibidos'):
        prohibidos = ', '.join(str(item) for item in datos['alimentos_prohibidos'])
        return _r(
            f'🚫 **Evita darle estos alimentos a tu {mascota}:**\n\n'
            f'{prohibidos}.\n\n'
            '⚠️ Si ya los consumió, contacta al veterinario de inmediato.',
            ['Qué no le puedo dar a mi perro', 'Resumen de la tienda', 'Ayuda'],
        )

    def _etiqueta(valor):
        clave = str(valor).replace('_', ' ').strip()
        if valor in _ETIQUETAS_CONOCIMIENTO:
            return _ETIQUETAS_CONOCIMIENTO[valor]
        return clave[:1].upper() + clave[1:]

    def aplanar(obj, nivel=0):
        lineas = []
        if isinstance(obj, dict):
            for clave, valor in obj.items():
                etiqueta = _etiqueta(clave)
                if isinstance(valor, dict):
                    if nivel == 0:
                        if lineas:
                            lineas.append('')
                        lineas.append(f'**{etiqueta}**')
                    else:
                        lineas.append(f'• **{etiqueta}:**')
                    lineas.extend(aplanar(valor, nivel + 1))
                elif isinstance(valor, list):
                    lineas.append(
                        f'• **{etiqueta}:** {", ".join(map(str, valor))}'
                    )
                else:
                    lineas.append(f'• **{etiqueta}:** {valor}')
        elif isinstance(obj, list):
            lineas.extend(f'• {item}' for item in obj)
        else:
            lineas.append(str(obj))
        return lineas

    titulos = {
        'alimentacion': 'Alimentación',
        'salud': 'Salud y prevención',
        'cuidado_general': 'Cuidado general',
    }
    texto_respuesta = '\n'.join(aplanar(datos)[:10])
    return _r(
        f'🐾 **{titulos.get(tema, "Consejo de cuidado")}**\n\n'
        f'{texto_respuesta}\n\n'
        '⚠️ Esta información es orientativa. Ante cualquier síntoma, '
        'consulta a un veterinario.',
        ['Resumen de la tienda', 'Ver productos', 'Ayuda'],
    )


def _producto_por_entidad(valor):
    if not valor:
        return None
    coincidencias = list(Producto.objects.filter(nombre__icontains=valor)[:5])
    if len(coincidencias) == 1:
        return coincidencias[0]
    return None


def _cliente_por_entidad(valor):
    if not valor:
        return None
    coincidencias = list(Cliente.objects.filter(nombre__icontains=valor)[:5])
    if len(coincidencias) == 1:
        return coincidencias[0]
    return None


def _reconstruir_accion(mensaje, datos):
    """Construye un comando canónico solo con entidades verificadas."""
    entidades = datos.get('entidades') or {}
    producto = _producto_por_entidad(entidades.get('producto'))
    cliente = _cliente_por_entidad(entidades.get('cliente'))
    cantidad = str(entidades.get('cantidad') or '').strip()
    precio = str(entidades.get('precio') or '').strip()

    # El modelo a veces omite la cifra: se toma del mensaje original.
    if not cantidad and _coincide(normalizar(mensaje), r'\d'):
        encontrada = re.search(r'\d+(?:[.,]\d+)?', normalizar(mensaje))
        if encontrada:
            cantidad = encontrada.group(0)
    categoria = str(entidades.get('categoria') or '').strip()
    proveedor = str(entidades.get('proveedor') or '').strip()
    intencion = datos.get('intencion')

    # Las cifras deben aparecer en el mensaje original: evita inventar montos.
    original = normalizar(mensaje)
    if cantidad and _parse_numero(cantidad) is None and not re.search(
        rf'\b{re.escape(normalizar(cantidad))}\b', original
    ):
        cantidad = ''
    if precio and _parse_numero(precio) is None and not re.search(
        rf'\b{re.escape(normalizar(precio))}\b', original
    ):
        precio = ''

    if intencion == 'stock' and producto and cantidad:
        return f'agregar {cantidad} al stock de {producto.nombre}'
    if intencion == 'precio' and producto and precio:
        return f'cambiar precio de {producto.nombre} a {precio}'
    if intencion == 'venta' and producto and cantidad:
        sufijo = f' a {cliente.nombre}' if cliente else ''
        return f'vender {cantidad} {producto.nombre}{sufijo}'
    if intencion == 'compra' and producto and cantidad:
        sufijo = f' a {precio}' if precio else ''
        sufijo += f' proveedor {proveedor}' if proveedor else ''
        return f'registrar compra de {cantidad} {producto.nombre}{sufijo}'
    if intencion == 'detalle_producto' and producto:
        return f'ver {producto.nombre}'
    if intencion == 'crear_categoria' and categoria:
        return f'crear categoria {categoria}'
    return None


def _conversacion_activa(usuario, session, primer_texto=''):
    if session is None:
        return None
    try:
        conversacion_id = session.get('ia_conversacion_id')
        if conversacion_id:
            conversacion = ConversacionIA.objects.filter(
                pk=conversacion_id
            ).first()
            if conversacion:
                # Si nació sin título útil, se corrige con el primer mensaje.
                if (
                    primer_texto
                    and conversacion.titulo in ('', 'Nueva conversación')
                ):
                    titulo = str(primer_texto).strip()
                    titulo = titulo.splitlines()[0][:60] if titulo else ''
                    if titulo:
                        conversacion.titulo = titulo
                        conversacion.save(update_fields=['titulo'])
                return conversacion

        titulo = (session.get('ia_historial') or [{}])[0].get('texto', '')
        titulo = str(titulo or primer_texto or '').strip()
        titulo = titulo.splitlines()[0][:60] if titulo else ''
        conversacion = ConversacionIA.objects.create(
            usuario=usuario if getattr(usuario, 'pk', None) else None,
            titulo=titulo or 'Nueva conversación',
        )
        session['ia_conversacion_id'] = conversacion.pk
        return conversacion
    except Exception:
        logger.exception('No se pudo crear la conversación IA')
        return None


_TEMAS_TIENDA = (
    r'\b(productos?|inventario|catalogo|stock|existencias|ventas?|vendi|'
    r'vendido|vendio|vendieron|facturacion|facturado|facture|ingresos|'
    r'ingrese|clientes?|compras?|comprado|compre|compraron|gastos?|gastado|'
    r'gaste|ganancias?|gane|gano|precios?|cuesta|cuestan|vale|valen|'
    r'categorias?|proveedores?|pedidos?|facturas?|utilidad|utilidades|'
    r'margen|usuarios?|roles?|permisos?)\b'
)

_VERBOS_ACCION = (
    r'\b(crear|crea|eliminar|elimina|borrar|borra|agregar|agrega|anadir|'
    r'cambiar|cambia|vender|vende|registrar|registra|actualizar|actualiza|'
    r'modificar|modifica|deshacer|deshaz|revertir|reviert)\b'
)


def _parece_pregunta_general(texto, texto_norm):
    """Heurística conservadora para preguntas ajenas a la operación."""
    if not texto or len(texto_norm) < 4:
        return False
    if len(texto_norm.split()) < 2 and '?' not in texto:
        return False
    if _coincide(texto_norm, _TEMAS_TIENDA):
        return False
    if _coincide(texto_norm, _VERBOS_ACCION):
        return False
    return True


def _respuesta_general(texto, session):
    respuesta = ai_classifier.responder_conversacion(
        texto,
        historial=(session or {}).get('ia_historial', []),
    )
    if not respuesta:
        return None
    return _r(
        respuesta,
        ['Cuéntame más', 'Ayuda', 'Resumen de la tienda'],
    )


# Conocimiento mínimo local para responder aunque Ollama esté apagado.
_CAPITALES = {
    'chipre': ('Chipre', 'Nicosia'),
    'espana': ('España', 'Madrid'),
    'francia': ('Francia', 'París'),
    'italia': ('Italia', 'Roma'),
    'alemania': ('Alemania', 'Berlín'),
    'portugal': ('Portugal', 'Lisboa'),
    'reino unido': ('Reino Unido', 'Londres'),
    'inglaterra': ('Inglaterra', 'Londres'),
    'irlanda': ('Irlanda', 'Dublín'),
    'paises bajos': ('Países Bajos', 'Ámsterdam'),
    'holanda': ('Países Bajos', 'Ámsterdam'),
    'belgica': ('Bélgica', 'Bruselas'),
    'suiza': ('Suiza', 'Berna'),
    'austria': ('Austria', 'Viena'),
    'grecia': ('Grecia', 'Atenas'),
    'turquia': ('Turquía', 'Ankara'),
    'rusia': ('Rusia', 'Moscú'),
    'ucrania': ('Ucrania', 'Kiev'),
    'polonia': ('Polonia', 'Varsovia'),
    'suecia': ('Suecia', 'Estocolmo'),
    'noruega': ('Noruega', 'Oslo'),
    'dinamarca': ('Dinamarca', 'Copenhague'),
    'finlandia': ('Finlandia', 'Helsinki'),
    'islandia': ('Islandia', 'Reikiavik'),
    'mexico': ('México', 'Ciudad de México'),
    'guatemala': ('Guatemala', 'Ciudad de Guatemala'),
    'honduras': ('Honduras', 'Tegucigalpa'),
    'el salvador': ('El Salvador', 'San Salvador'),
    'nicaragua': ('Nicaragua', 'Managua'),
    'costa rica': ('Costa Rica', 'San José'),
    'panama': ('Panamá', 'Ciudad de Panamá'),
    'cuba': ('Cuba', 'La Habana'),
    'republica dominicana': ('República Dominicana', 'Santo Domingo'),
    'puerto rico': ('Puerto Rico', 'San Juan'),
    'colombia': ('Colombia', 'Bogotá'),
    'venezuela': ('Venezuela', 'Caracas'),
    'ecuador': ('Ecuador', 'Quito'),
    'peru': ('Perú', 'Lima'),
    'bolivia': ('Bolivia', 'Sucre (capital constitucional)'),
    'chile': ('Chile', 'Santiago'),
    'argentina': ('Argentina', 'Buenos Aires'),
    'uruguay': ('Uruguay', 'Montevideo'),
    'paraguay': ('Paraguay', 'Asunción'),
    'brasil': ('Brasil', 'Brasilia'),
    'estados unidos': ('Estados Unidos', 'Washington D. C.'),
    'eeuu': ('Estados Unidos', 'Washington D. C.'),
    'canada': ('Canadá', 'Ottawa'),
    'japon': ('Japón', 'Tokio'),
    'china': ('China', 'Pekín'),
    'india': ('India', 'Nueva Delhi'),
    'australia': ('Australia', 'Canberra'),
    'nueva zelanda': ('Nueva Zelanda', 'Wellington'),
    'egipto': ('Egipto', 'El Cairo'),
    'sudafrica': ('Sudáfrica', 'Pretoria (capital administrativa)'),
    'marruecos': ('Marruecos', 'Rabat'),
    'argelia': ('Argelia', 'Argel'),
    'nigeria': ('Nigeria', 'Abuya'),
    'kenia': ('Kenia', 'Nairobi'),
    'etiopia': ('Etiopía', 'Adís Abeba'),
    'israel': ('Israel', 'Jerusalén'),
    'arabia saudita': ('Arabia Saudita', 'Riad'),
    'iran': ('Irán', 'Teherán'),
    'irak': ('Irak', 'Bagdad'),
    'corea del sur': ('Corea del Sur', 'Seúl'),
    'corea del norte': ('Corea del Norte', 'Pionyang'),
    'tailandia': ('Tailandia', 'Bangkok'),
    'vietnam': ('Vietnam', 'Hanói'),
    'indonesia': ('Indonesia', 'Yakarta'),
    'filipinas': ('Filipinas', 'Manila'),
    'singapur': ('Singapur', 'Singapur'),
    'malasia': ('Malasia', 'Kuala Lumpur'),
}

_DIAS = [
    'lunes', 'martes', 'miércoles', 'jueves',
    'viernes', 'sábado', 'domingo',
]
_MESES = [
    'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
    'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
]


def _evaluar_matematica(texto):
    """Resuelve operaciones aritméticas simples sin usar ``eval``."""
    expresion = str(texto or '')
    expresion = expresion.replace('×', '*').replace('÷', '/')
    expresion = re.sub(r'\b(por|multiplicado por)\b', '*', expresion,
                       flags=re.IGNORECASE)
    expresion = re.sub(r'\b(dividido entre|dividido por)\b', '/', expresion,
                       flags=re.IGNORECASE)
    expresion = re.sub(r'\b(mas|más)\b', '+', expresion, flags=re.IGNORECASE)
    expresion = re.sub(r'\b(menos)\b', '-', expresion, flags=re.IGNORECASE)
    encontrado = re.search(
        r'[-+]?\d+(?:[.,]\d+)?(?:\s*[-+*/%]\s*[-+]?\d+(?:[.,]\d+)?)+'
        r'(?:\s*\*\*\s*\d+)?',
        expresion,
    )
    if not encontrado:
        return None

    limpia = encontrado.group(0).replace(',', '.').replace(' ', '')
    if not re.fullmatch(r'[0-9.+\-*/%()]+', limpia) or len(limpia) > 60:
        return None

    nodos_permitidos = (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow, ast.USub,
        ast.UAdd, ast.Load,
    )
    try:
        arbol = ast.parse(limpia, mode='eval')
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, nodos_permitidos):
                return None
            if isinstance(nodo, ast.Constant) and not isinstance(
                nodo.value, (int, float)
            ):
                return None
            if (
                isinstance(nodo, ast.BinOp)
                and isinstance(nodo.op, ast.Pow)
                and isinstance(nodo.right, ast.Constant)
                and abs(nodo.right.value) > 100
            ):
                return None
        valor = eval(compile(arbol, '<math>', 'eval'), {'__builtins__': {}}, {})
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError):
        return None

    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if isinstance(valor, float):
        valor = round(valor, 6)
    return f'El resultado de **{encontrado.group(0).strip()}** es **{valor}**.'


def _respuesta_general_local(texto, texto_norm):
    """Respuestas deterministas para preguntas comunes sin modelo local."""
    if 'capital' in texto_norm:
        for clave in sorted(_CAPITALES, key=len, reverse=True):
            pais, capital = _CAPITALES[clave]
            if _coincide(texto_norm, rf'\b{re.escape(clave)}\b'):
                return _r(
                    f'La capital de **{pais}** es **{capital}**.',
                    ['Cuéntame más', 'Ayuda'],
                )

    if re.fullmatch(
        r'(que dia es hoy|que fecha es hoy|fecha de hoy|hoy que dia|'
        r'que dia estamos|que fecha estamos|que dia de la semana es hoy)',
        texto_norm,
    ):
        hoy = timezone.localdate()
        return _r(
            f'Hoy es **{_DIAS[hoy.weekday()]}, {hoy.day} de '
            f'{_MESES[hoy.month - 1]} de {hoy.year}**.',
            ['¿Qué hora es?', 'Ayuda'],
        )

    if re.fullmatch(
        r'(que hora es|hora actual|que hora son|dime la hora|me dices la hora)',
        texto_norm,
    ):
        ahora = timezone.localtime()
        return _r(
            f'Son las **{ahora.hour:02d}:{ahora.minute:02d}**.',
            ['¿Qué día es hoy?', 'Ayuda'],
        )

    if re.fullmatch(
        r'(quien eres( tu)?|como te llamas|que eres|a que te dedicas)',
        texto_norm,
    ):
        return _r(
            'Soy **Homero IA**, el asistente local de Homero Pet Shop. '
            'Puedo consultar el inventario, las ventas y los clientes, '
            'ejecutar acciones del sistema y responder preguntas generales.',
            ['Ayuda', 'Resumen de la tienda'],
        )

    if re.fullmatch(
        r'(como estas( tu)?|como te va|que tal estas)',
        texto_norm,
    ):
        return _r(
            '¡Muy bien, gracias por preguntar! Estoy listo para ayudarte '
            'con la tienda o con lo que necesites.',
            ['Ayuda', 'Resumen de la tienda'],
        )

    if re.search(r'\d', texto) and (
        '?' in texto or _coincide(texto_norm, r'\b(cuanto|cuanta|calcula|resultado)\b')
    ):
        respuesta = _evaluar_matematica(texto)
        if respuesta:
            return _r(respuesta, ['Cuéntame más', 'Ayuda'])

    return None


def responder(mensaje, usuario=None, session=None):
    """Reglas primero (instantáneo); Ollama solo si las reglas no entendieron."""
    inicio = time.perf_counter()
    texto = (mensaje or '').strip()
    if not texto:
        return _r('Escribe una pregunta o una instrucción.')

    config = obtener_config()
    texto_norm = normalizar(texto)

    if _es_pregunta_mascota(texto_norm):
        resultado = _respuesta_pregunta_mascota(texto_norm)
        _registrar_mensajes(
            texto, resultado, 'pregunta_mascota', True, None, config,
            inicio, usuario, session, 'conocimiento',
        )
        return resultado

    resultado, intencion, entendido = _responder(texto, usuario, session)
    datos_ia = None
    intento_general = False

    usar_ia = (
        not entendido
        and getattr(config, 'habilitado', True)
        and getattr(config, 'usar_clasificador', True)
    )

    # Las preguntas generales se responden directo y nunca pasan por el
    # clasificador de acciones del negocio. Primero se resuelven los datos
    # deterministas (capitales, fecha, hora, matemáticas) y solo después se
    # consulta el modelo local.
    if usar_ia and _parece_pregunta_general(texto, texto_norm):
        intento_general = True

        resultado = _respuesta_general_local(texto, texto_norm)
        if resultado:
            datos_ia = {
                'intencion': 'conversacion',
                'confianza': 0.9,
                'consulta': texto,
                'entidades': {},
            }
            intencion = 'conversacion'
            entendido = True
            _registrar_mensajes(
                texto, resultado, intencion, entendido, datos_ia,
                config, inicio, usuario, session, 'reglas',
            )
            return resultado

        resultado = _respuesta_general(texto, session)
        if resultado:
            datos_ia = {
                'intencion': 'conversacion',
                'confianza': 0.8,
                'consulta': texto,
                'entidades': {},
            }
            intencion = 'conversacion'
            entendido = True
            _registrar_mensajes(
                texto, resultado, intencion, entendido, datos_ia,
                config, inicio, usuario, session, 'ollama',
            )
            return resultado

        # El modelo local no respondió: no se insiste con el clasificador.
        usar_ia = False

    if usar_ia:
        datos_ia = ai_classifier.clasificar(
            texto,
            productos=Producto.objects.only('nombre')[:40],
            clientes=Cliente.objects.only('nombre')[:25],
        )

        if datos_ia and datos_ia.get('confianza', 0) >= 0.55:
            if datos_ia['intencion'] == 'conversacion':
                intento_general = True
                resultado = _respuesta_general(texto, session)
                if resultado:
                    intencion = 'conversacion'
                    entendido = True
                    datos_ia['consulta'] = texto
                    _registrar_mensajes(
                        texto, resultado, intencion, entendido, datos_ia,
                        config, inicio, usuario, session, 'ollama',
                    )
                    return resultado

            # Corrección determinista: "aumentar/poner más" es stock, no venta.
            if (
                datos_ia['intencion'] == 'venta'
                and _coincide(
                    texto_norm,
                    r'\b(aumentar|aumenta|subir|sube|agregar|agrega|sumar|'
                    r'suma|incrementar|incrementa|existencias|cantidad disponible|'
                    r'poner|pon|mas|más)\b',
                )
                and not _coincide(
                    texto_norm, r'\b(vender|vende|venta|facturar|cobrar)\b'
                )
            ):
                datos_ia['intencion'] = 'stock'

            texto_efectivo = texto
            if datos_ia['intencion'] == 'pregunta_mascota':
                resultado = _respuesta_pregunta_mascota(normalizar(texto))
                intencion = 'pregunta_mascota'
                entendido = True
                datos_ia['consulta'] = texto
                _registrar_mensajes(
                    texto, resultado, intencion, entendido, datos_ia,
                    config, inicio, usuario, session, 'ollama',
                )
                return resultado

            if datos_ia['intencion'] in _INTENCIONES_SOLO_LECTURA:
                texto_efectivo = datos_ia['consulta']
            elif datos_ia['intencion'] in _INTENCIONES_ACCION:
                texto_efectivo = _reconstruir_accion(texto, datos_ia) or texto

            if texto_efectivo != texto:
                logger.info(
                    'Homero IA (Ollama): %s -> %s (conf=%.2f)',
                    texto, texto_efectivo, datos_ia.get('confianza', 0),
                )
                resultado, intencion, entendido = _responder(
                    texto_efectivo, usuario, session
                )

    # El clasificador puede devolver "conversacion" con confianza baja; en ese
    # caso se intentó arriba y, si el modelo no respondió, se avisa abajo.
    if intento_general and not entendido:
        resultado = _r(
            'No pude obtener una respuesta del **modelo local** en este '
            'momento. Verifica que Ollama esté abierto y vuelve a intentarlo.\n\n'
            'Mientras tanto sigo funcionando con los datos reales de la tienda.',
            [
                'Ayuda',
                'Resumen de la tienda',
                '¿Qué productos tienen bajo stock?',
            ],
        )
        intencion = 'conversacion'

    fuente = 'ollama+reglas' if datos_ia else 'reglas'
    _registrar_mensajes(
        texto, resultado, intencion, entendido, datos_ia, config,
        inicio, usuario, session, fuente,
    )
    return resultado


def _registrar_mensajes(texto, resultado, intencion, entendido, datos_ia,
                        config, inicio, usuario, session, fuente):
    """Persiste ambos lados de la conversación con métricas y modelo usado."""
    try:
        conversacion = _conversacion_activa(usuario, session, texto)
        latencia = int((time.perf_counter() - inicio) * 1000)
        modelo = getattr(config, 'modelo', '') if datos_ia else ''
        user_pk = usuario.pk if getattr(usuario, 'pk', None) else None
        confianza = datos_ia.get('confianza') if datos_ia else None

        MensajeIA.objects.create(
            usuario_id=user_pk,
            conversacion=conversacion,
            rol='usuario',
            mensaje=texto[:2000],
            intencion=intencion or '',
            entendido=entendido,
            confianza=confianza,
            latencia_ms=latencia,
            modelo=modelo,
        )
        mensaje_ia = MensajeIA.objects.create(
            usuario_id=user_pk,
            conversacion=conversacion,
            rol='ia',
            mensaje=resultado.get('respuesta', '')[:4000],
            intencion=intencion or '',
            entendido=entendido,
            respuesta=resultado.get('respuesta', '')[:4000],
            confianza=confianza,
            latencia_ms=latencia,
            modelo=f'{fuente}:{modelo}' if modelo else fuente,
        )
        if conversacion is not None:
            ConversacionIA.objects.filter(pk=conversacion.pk).update(
                updated_at=timezone.now()
            )
        resultado['mensaje_id'] = mensaje_ia.pk
        resultado['fuente'] = fuente
        if confianza is not None:
            resultado['confianza'] = round(confianza, 2)
    except Exception:
        logger.exception('No se pudo registrar el mensaje de Homero IA')


# ==========================================
# INSIGHTS PARA EL DASHBOARD
# ==========================================

def obtener_alertas():
    """Resumen de alertas para el badge del widget."""
    bajo = list(_productos_bajo_stock()[:10])
    return {
        'stock_bajo': _productos_bajo_stock().count(),
        'agotados': Producto.objects.filter(stock__lte=0).count(),
        'productos': [
            {
                'id': p.pk,
                'nombre': p.nombre,
                'stock': p.stock,
                'stock_minimo': p.stock_minimo,
            }
            for p in bajo
        ],
    }


def obtener_insights(limite=5):
    """Genera tarjetas de analisis automatico para el dashboard."""
    hoy = timezone.localdate()
    inicio_mes = hoy.replace(day=1)
    hace_30_dias = timezone.now() - timedelta(days=30)

    insights = []

    bajo_stock = list(
        _productos_bajo_stock()[:3]
    )
    total_bajo = _productos_bajo_stock().count()

    if total_bajo:
        nombres = ', '.join(
            f'{p.nombre} ({p.stock}/{p.stock_minimo})' for p in bajo_stock
        )
        insights.append({
            'nivel': 'warning',
            'icono': 'fa-triangle-exclamation',
            'texto': (
                f'{total_bajo} producto(s) necesitan reposición: {nombres}'
                + ('…' if total_bajo > 3 else '')
            ),
        })
    else:
        insights.append({
            'nivel': 'success',
            'icono': 'fa-circle-check',
            'texto': 'El inventario está en niveles saludables, sin alertas de stock.',
        })

    datos_mes = Venta.objects.filter(
        created_at__date__gte=inicio_mes
    ).aggregate(total=Sum('total'), cantidad=Count('id'))

    total_mes = datos_mes['total'] or Decimal('0')
    cantidad_mes = datos_mes['cantidad'] or 0

    inicio_anterior = (inicio_mes - timedelta(days=1)).replace(day=1)
    fin_anterior = inicio_mes - timedelta(days=1)
    total_anterior = Venta.objects.filter(
        created_at__date__gte=inicio_anterior,
        created_at__date__lte=fin_anterior,
    ).aggregate(total=Sum('total'))['total'] or Decimal('0')

    variacion = None
    if total_anterior:
        variacion = (total_mes - total_anterior) / total_anterior * 100

    if cantidad_mes:
        comparativa = ''
        if variacion is not None:
            flecha = '📈' if variacion >= 0 else '📉'
            comparativa = (
                f' {flecha} {variacion:+.1f}% frente al mes anterior.'
            )
        insights.append({
            'nivel': 'info',
            'icono': 'fa-chart-line',
            'texto': (
                f'Este mes se han registrado {cantidad_mes} venta(s) por '
                f'{_formatear_moneda(total_mes)}.{comparativa}'
            ),
        })
    else:
        insights.append({
            'nivel': 'info',
            'icono': 'fa-chart-line',
            'texto': 'Aún no hay ventas registradas este mes.',
        })

    detalles_mes = DetalleVenta.objects.filter(
        venta__created_at__date__gte=inicio_mes
    ).values('cantidad', 'subtotal', 'producto__costo')
    utilidad_mes = sum(
        (fila['subtotal'] or Decimal('0'))
        - (Decimal(fila['cantidad']) * (fila['producto__costo'] or Decimal('0')))
        for fila in detalles_mes
    )
    if utilidad_mes:
        insights.append({
            'nivel': 'success' if utilidad_mes > 0 else 'warning',
            'icono': 'fa-coins',
            'texto': (
                f'Utilidad bruta estimada del mes: '
                f'{_formatear_moneda(utilidad_mes)}.'
            ),
        })

    top = (
        DetalleVenta.objects.values('producto__nombre')
        .annotate(unidades=Sum('cantidad'))
        .order_by('-unidades')
        .first()
    )
    if top:
        insights.append({
            'nivel': 'success',
            'icono': 'fa-trophy',
            'texto': (
                f'El producto más vendido es {top["producto__nombre"]} '
                f'con {top["unidades"]} unidad(es).'
            ),
        })

    sin_ventas = (
        Producto.objects.filter(stock__gt=10)
        .exclude(detalles_venta__venta__created_at__gte=hace_30_dias)
        .count()
    )
    if sin_ventas:
        insights.append({
            'nivel': 'warning',
            'icono': 'fa-lightbulb',
            'texto': (
                f'{sin_ventas} producto(s) con stock alto no se han vendido '
                'en los últimos 30 días. Considera una promoción.'
            ),
        })

    insights.append({
        'nivel': 'info',
        'icono': 'fa-users',
        'texto': (
            f'La tienda tiene {Producto.objects.count()} producto(s), '
            f'{Cliente.objects.count()} cliente(s) y '
            f'{Categoria.objects.count()} categoría(s).'
        ),
    })

    return insights[:limite]
