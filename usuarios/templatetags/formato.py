"""Filtros de formato para plantillas de Homero Pet Shop (Colombia)."""

from django import template

register = template.Library()


@register.filter(name='cop')
def pesos(valor, decimales=0):
    """Formatea un número como pesos colombianos: $18.417 o $1.250,50.

    Sigue la convención colombiana: punto para miles y coma para decimales.
    """
    if valor in (None, ''):
        return '$0'

    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return str(valor)

    try:
        decimales = int(decimales)
    except (TypeError, ValueError):
        decimales = 0

    decimales = max(0, min(decimales, 2))

    negativo = numero < 0
    absoluto = abs(numero)

    if decimales:
        texto = f'{absoluto:,.{decimales}f}'
    else:
        texto = f'{absoluto:,.0f}'

    miles, _, dec = texto.partition('.')
    miles = miles.replace(',', '.')
    salida = miles
    if decimales:
        salida = f'{miles},{dec}'

    return f'{"-" if negativo else ""}${salida}'


@register.filter(name='telefono_co')
def telefono_co(valor):
    """Presenta un número celular colombiano: 300 123 4567."""
    if not valor:
        return ''

    digitos = ''.join(ch for ch in str(valor) if ch.isdigit())

    if len(digitos) == 10 and digitos.startswith(('3', '6', '1')):
        return f'{digitos[:3]} {digitos[3:6]} {digitos[6:]}'

    return str(valor)
