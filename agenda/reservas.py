"""
Criação e cancelamento de agendamentos feitos pelo cliente.

Sem conflito, mesmo com dois cliques simultâneos:
1. a transação trava as linhas dos profissionais envolvidos (SELECT ... FOR UPDATE),
   então duas reservas para o mesmo profissional rodam uma de cada vez;
2. dentro dela, o horário é recalculado do zero antes de gravar;
3. no PostgreSQL, a exclusion constraint `agendamento_sem_sobreposicao`
   (migration 0004) recusa no próprio banco qualquer sobreposição que escape.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .disponibilidade import menos_ocupado, profissionais_do_servico, profissionais_livres_em
from .models import Agendamento, Cliente, Configuracao, Profissional

# SQLSTATE do PostgreSQL para violação de exclusion constraint.
VIOLACAO_EXCLUSAO = "23P01"


class HorarioIndisponivel(Exception):
    """O horário deixou de estar livre (ou nunca esteve)."""


def _e_conflito_de_horario(erro):
    causa = erro.__cause__
    return getattr(causa, "sqlstate", None) == VIOLACAO_EXCLUSAO or getattr(causa, "pgcode", None) == VIOLACAO_EXCLUSAO


def _cliente_para(nome, telefone, email):
    """Reaproveita o cadastro com o mesmo e-mail e telefone; senão, cria um novo."""
    cliente = Cliente.objects.filter(email__iexact=email, telefone=telefone).order_by("pk").first()
    if cliente:
        return cliente
    return Cliente.objects.create(nome=nome, telefone=telefone, email=email)


def reservar(servico, profissional, inicio, nome, telefone, email, agora=None):
    """
    Grava o agendamento do cliente. `profissional=None` significa “qualquer profissional”.

    Levanta HorarioIndisponivel se o horário não estiver livre no momento da gravação.
    """
    if not servico.ativo:
        raise HorarioIndisponivel("Serviço indisponível.")
    try:
        with transaction.atomic():
            candidatos = profissionais_do_servico(servico)
            if profissional is not None:
                candidatos = candidatos.filter(pk=profissional.pk)
            # Trava em ordem de pk para evitar deadlock entre reservas concorrentes.
            candidatos = list(Profissional.objects.select_for_update().filter(pk__in=candidatos).order_by("pk"))

            livres = profissionais_livres_em(servico, candidatos, inicio, agora=agora)
            if not livres:
                raise HorarioIndisponivel("Horário indisponível.")
            escolhido = livres[0] if profissional is not None else menos_ocupado(livres, timezone.localtime(inicio).date())

            cliente = _cliente_para(nome, telefone, email)
            with transaction.atomic():  # savepoint: o erro do banco não invalida a transação externa
                return Agendamento.objects.create(
                    cliente=cliente,
                    profissional=escolhido,
                    servico=servico,
                    inicio=inicio,
                    status=Agendamento.Status.CONFIRMADO,
                    origem=Agendamento.Origem.CLIENTE,
                )
    except IntegrityError as erro:
        if _e_conflito_de_horario(erro):
            raise HorarioIndisponivel("Horário ocupado por outra reserva.") from erro
        raise


def prazo_cancelamento(agendamento, config=None):
    """Último momento em que o próprio cliente ainda pode cancelar."""
    config = config or Configuracao.carregar()
    return agendamento.inicio - timedelta(hours=config.cancelamento_limite_horas)


def cliente_pode_cancelar(agendamento, agora=None, config=None):
    if agendamento.status not in (Agendamento.Status.PENDENTE, Agendamento.Status.CONFIRMADO):
        return False
    return (agora or timezone.now()) <= prazo_cancelamento(agendamento, config)


def cancelar_pelo_cliente(agendamento, agora=None):
    """Cancela se ainda estiver no prazo. Retorna True se cancelou."""
    with transaction.atomic():
        agendamento = Agendamento.objects.select_for_update().get(pk=agendamento.pk)
        if not cliente_pode_cancelar(agendamento, agora):
            return False
        agendamento.status = Agendamento.Status.CANCELADO
        agendamento.save(update_fields=["status", "atualizado_em"])
        return True
