from decimal import Decimal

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


@register.filter
def porcento(fracao):
    """0.456 → '46%'."""
    if fracao is None:
        return "—"
    return f"{round(float(fracao) * 100)}%"


@register.filter
def variacao(fracao):
    """0.12 → '+12%'; -0.05 → '−5%' (sinal de menos tipográfico)."""
    if fracao is None:
        return ""
    pontos = round(float(fracao) * 100)
    if pontos == 0:
        return "0%"
    return f"+{pontos}%" if pontos > 0 else f"−{abs(pontos)}%"


@register.filter
def moeda(valor):
    """Decimal → 'R$ 6.565,00' (separador de milhar só aqui: ligá-lo no projeto todo mexeria em IDs e anos)."""
    if valor is None or valor == "":
        return "—"
    texto = f"{Decimal(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"
