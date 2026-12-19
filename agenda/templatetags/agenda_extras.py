from django import template

register = template.Library()


@register.filter
def telefone(valor):
    """'21999990000' → '(21) 99999-0000'; outros formatos ficam como estão."""
    digitos = "".join(c for c in str(valor or "") if c.isdigit())
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    return valor
