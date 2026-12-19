"""Limite simples de tentativas por IP, guardado no cache do Django."""

from django.conf import settings
from django.core.cache import cache


def ip_do_cliente(request):
    """
    IP de quem fez o pedido.

    Atrás de proxy (Render, Railway, Fly.io), o IP real vem no X-Forwarded-For.
    Só confiamos nas entradas acrescentadas pelos nossos próprios proxies
    (PROXIES_CONFIAVEIS); o resto do cabeçalho pode ter sido forjado pelo cliente.
    """
    proxies = settings.PROXIES_CONFIAVEIS
    if proxies:
        encaminhado = [ip.strip() for ip in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if ip.strip()]
        if len(encaminhado) >= proxies:
            return encaminhado[-proxies]
    return request.META.get("REMOTE_ADDR", "desconhecido")


def _chave(request, acao):
    return f"limite:{acao}:{ip_do_cliente(request)}"


def registrar_tentativa(request, acao, janela_segundos):
    """Conta mais uma tentativa de `acao` para este IP e devolve o total na janela."""
    chave = _chave(request, acao)
    cache.add(chave, 0, timeout=janela_segundos)
    try:
        return cache.incr(chave)
    except ValueError:  # a chave expirou entre o add e o incr
        cache.set(chave, 1, timeout=janela_segundos)
        return 1


def limite_atingido(request, acao, limite):
    """True se este IP já fez `limite` tentativas de `acao` na janela atual (sem contar mais uma)."""
    return cache.get(_chave(request, acao), 0) >= limite


def excedeu_limite(request, acao, limite, janela_segundos):
    """Conta mais uma tentativa de `acao` para este IP; True se passou do limite na janela."""
    return registrar_tentativa(request, acao, janela_segundos) > limite
