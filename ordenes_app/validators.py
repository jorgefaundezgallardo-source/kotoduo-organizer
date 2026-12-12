import re
from django.core.exceptions import ValidationError


PATRONES_PROHIBIDOS = [
    (
        re.compile(r'(\$\s*\d|\b\d{1,3}(?:\.\d{3})+\s*(?:clp|pesos|usd)\b|\b(?:clp|usd)\s*\d)', re.IGNORECASE),
        'No ingreses precios ni montos en las órdenes de taller.',
    ),
    (
        re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'),
        'No ingreses correos electrónicos en la ficha del pedido.',
    ),
    (
        re.compile(r'(?:\+?56\s*9\s*\d{4}\s*\d{4}|\b9\s?\d{4}[\s-]?\d{4}\b)'),
        'No ingreses números de teléfono en la ficha del pedido.',
    ),
    (
        re.compile(r'\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b'),
        'No ingreses RUT de clientes en la ficha del pedido.',
    ),
]


def validar_texto_sin_datos_sensibles(valor):
    """Bloquea montos y datos personales de clientes en campos de texto de órdenes."""
    if not valor:
        return valor
    texto = str(valor)
    for patron, mensaje in PATRONES_PROHIBIDOS:
        if patron.search(texto):
            raise ValidationError(mensaje)
    return texto


def validar_cantidad_unidades(cantidad):
    """Valida que la cantidad solicitada esté dentro de un rango operativo razonable."""
    try:
        num = int(cantidad)
    except (TypeError, ValueError):
        raise ValidationError('La cantidad de unidades debe ser un número entero válido.')
    if num < 1 or num > 10000:
        raise ValidationError('La cantidad de unidades debe estar entre 1 y 10.000.')
    return num