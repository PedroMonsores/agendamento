"""E-mails para o cliente final (confirmação, remarcação e cancelamento)."""

import logging

from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse

from .models import Configuracao
from .reservas import prazo_cancelamento

logger = logging.getLogger(__name__)


def _enviar(agendamento, request, modelo):
    if not agendamento.cliente.email:
        return False  # agendamento manual sem e-mail
    config = Configuracao.carregar()
    contexto = {
        "ag": agendamento,
        "estabelecimento": config.nome,
        "link": request.build_absolute_uri(reverse("agendamento_detalhe", args=[agendamento.token_cancelamento])),
        "prazo_cancelamento": prazo_cancelamento(agendamento, config),
    }
    assunto = render_to_string(f"emails/{modelo}_assunto.txt", contexto).strip()
    corpo = render_to_string(f"emails/{modelo}.txt", contexto)
    try:
        send_mail(assunto, corpo, None, [agendamento.cliente.email])
    except Exception:
        # O agendamento já está salvo; uma falha no e-mail não pode desfazê-lo.
        logger.exception("Falha ao enviar e-mail '%s' do agendamento %s", modelo, agendamento.pk)
        return False
    return True


def enviar_confirmacao(agendamento, request):
    return _enviar(agendamento, request, "agendamento_confirmado")


def enviar_cancelamento(agendamento, request):
    return _enviar(agendamento, request, "agendamento_cancelado")


def enviar_remarcacao(agendamento, request):
    return _enviar(agendamento, request, "agendamento_remarcado")
