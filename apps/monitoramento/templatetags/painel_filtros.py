from django import template

register = template.Library()


@register.filter
def kilo(valor):
    """W/VA/VAr -> kW/kVA/kVAr -- puramente de exibição, sem mudar o que é
    gravado no banco (continua em unidade base)."""
    if valor is None:
        return None
    return valor / 1000
