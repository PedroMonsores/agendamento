"""
Regras de gravação da agenda: reserva do cliente, agendamento manual,
remarcação, mudança de status e bloqueios.

Sem conflito, mesmo com dois cliques simultâneos:
1. a transação trava as linhas dos profissionais envolvidos (SELECT ... FOR UPDATE),
   então duas reservas para o mesmo profissional rodam uma de cada vez;
2. dentro dela, o horário é recalculado do zero antes de gravar;
3. no PostgreSQL, a exclusion constraint `agendamento_sem_sobreposicao`
   (migration 0004) recusa no próprio banco qualquer sobreposição que escape.
"""

from contextlib import contextmanager
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .disponibilidade import menos_ocupado, profissionais_do_servico, profissionais_livres_em
from .models import Agendamento, Bloqueio, Cliente, Configuracao, Profissional

Status = Agendamento.Status

# SQLSTATE do PostgreSQL para violação de exclusion constraint.
VIOLACAO_EXCLUSAO = "23P01"


class HorarioIndisponivel(Exception):
    """O horário deixou de estar livre (ou nunca esteve)."""

    def __init__(self, mensagem="Horário indisponível.", agendamentos=(), bloqueios=()):
        super().__init__(mensagem)
        self.agendamentos = list(agendamentos)
        self.bloqueios = list(bloqueios)


class OperacaoInvalida(Exception):
    """A ação não é permitida no estado atual do agendamento."""


def _e_conflito_de_horario(erro):
    causa = erro.__cause__
    return getattr(causa, "sqlstate", None) == VIOLACAO_EXCLUSAO or getattr(causa, "pgcode", None) == VIOLACAO_EXCLUSAO


@contextmanager
def _barreira_do_banco():
    """Traduz a recusa da exclusion constraint (PostgreSQL) em HorarioIndisponivel."""
    try:
        yield
    except IntegrityError as erro:
        if _e_conflito_de_horario(erro):
            raise HorarioIndisponivel("Horário ocupado por outro agendamento.") from erro
        raise


def _travar(*profissionais):
    """Trava as linhas dos profissionais, sempre em ordem de pk (evita deadlock)."""
    ids = sorted({p.pk for p in profissionais})
    return list(Profissional.objects.select_for_update().filter(pk__in=ids).order_by("pk"))


def conflitos(profissional, inicio, fim, ignorar=None):
    """Agendamentos ativos e bloqueios do profissional que cruzam [inicio, fim)."""
    agendamentos = Agendamento.objects.filter(
        profissional=profissional, status__in=Agendamento.STATUS_ATIVOS, inicio__lt=fim, fim__gt=inicio
    ).select_related("cliente", "servico")
    if ignorar is not None:
        agendamentos = agendamentos.exclude(pk=ignorar.pk)
    bloqueios = Bloqueio.objects.filter(profissional=profissional, inicio__lt=fim, fim__gt=inicio)
    return list(agendamentos), list(bloqueios)


def _exigir_livre(profissional, inicio, fim, ignorar=None):
    agendamentos, bloqueios = conflitos(profissional, inicio, fim, ignorar)
    if agendamentos or bloqueios:
        raise HorarioIndisponivel(
            f"{profissional.nome} já tem compromisso nesse horário.", agendamentos, bloqueios
        )


def _cliente_para(nome, telefone, email):
    """Reaproveita o cadastro com os mesmos dados de contato; senão, cria um novo."""
    if email:
        cliente = Cliente.objects.filter(email__iexact=email, telefone=telefone).order_by("pk").first()
    elif telefone:
        cliente = Cliente.objects.filter(telefone=telefone, nome__iexact=nome).order_by("pk").first()
    else:
        cliente = None  # sem contato, não dá para saber se é a mesma pessoa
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
    with _barreira_do_banco(), transaction.atomic():
        candidatos = profissionais_do_servico(servico)
        if profissional is not None:
            candidatos = candidatos.filter(pk=profissional.pk)
        candidatos = _travar(*candidatos)

        livres = profissionais_livres_em(servico, candidatos, inicio, agora=agora)
        if not livres:
            raise HorarioIndisponivel("Horário indisponível.")
        escolhido = livres[0] if profissional is not None else menos_ocupado(livres, timezone.localtime(inicio).date())

        cliente = _cliente_para(nome, telefone, email)
        return Agendamento.objects.create(
            cliente=cliente,
            profissional=escolhido,
            servico=servico,
            inicio=inicio,
            status=Status.CONFIRMADO,
            origem=Agendamento.Origem.CLIENTE,
        )


def agendar_pela_equipe(servico, profissional, inicio, nome, telefone="", email="", observacoes="", usuario=None):
    """
    Agendamento manual (cliente que ligou ou chegou sem marcar).

    Ao contrário da página pública, aceita qualquer minuto, horário fora do
    expediente e sem antecedência; só não aceita sobrepor agendamento ou bloqueio.
    """
    if not profissional.servicos.filter(pk=servico.pk).exists():
        raise OperacaoInvalida(f"{profissional.nome} não faz o serviço {servico.nome}.")
    fim = inicio + timedelta(minutes=servico.duracao_min)
    with _barreira_do_banco(), transaction.atomic():
        _travar(profissional)
        _exigir_livre(profissional, inicio, fim)
        return Agendamento.objects.create(
            cliente=_cliente_para(nome, telefone, email),
            profissional=profissional,
            servico=servico,
            inicio=inicio,
            status=Status.CONFIRMADO,
            origem=Agendamento.Origem.EQUIPE,
            observacoes=observacoes,
            criado_por=usuario,
        )


def remarcar(agendamento, profissional, inicio):
    """Move o agendamento para outro horário e/ou profissional, mantendo preço e duração."""
    if agendamento.status not in (Status.PENDENTE, Status.CONFIRMADO):
        raise OperacaoInvalida("Só dá para remarcar agendamentos pendentes ou confirmados.")
    if not profissional.servicos.filter(pk=agendamento.servico_id).exists():
        raise OperacaoInvalida(f"{profissional.nome} não faz o serviço {agendamento.servico.nome}.")
    fim = inicio + timedelta(minutes=agendamento.duracao_min)
    with _barreira_do_banco(), transaction.atomic():
        _travar(profissional, agendamento.profissional)
        agendamento = Agendamento.objects.select_for_update().get(pk=agendamento.pk)
        if agendamento.status not in (Status.PENDENTE, Status.CONFIRMADO):
            raise OperacaoInvalida("Só dá para remarcar agendamentos pendentes ou confirmados.")
        _exigir_livre(profissional, inicio, fim, ignorar=agendamento)
        agendamento.profissional = profissional
        agendamento.inicio = inicio
        agendamento.fim = fim
        agendamento.save(update_fields=["profissional", "inicio", "fim", "atualizado_em"])
        return agendamento


# Mudanças de status permitidas à equipe. Voltar para "confirmado" desfaz um engano.
TRANSICOES = {
    Status.PENDENTE: (Status.CONFIRMADO, Status.CONCLUIDO, Status.FALTA, Status.CANCELADO),
    Status.CONFIRMADO: (Status.CONCLUIDO, Status.FALTA, Status.CANCELADO),
    Status.CONCLUIDO: (Status.CONFIRMADO,),
    Status.FALTA: (Status.CONFIRMADO,),
    Status.CANCELADO: (Status.CONFIRMADO,),
}
SO_DEPOIS_DO_INICIO = (Status.CONCLUIDO, Status.FALTA)


def status_possiveis(agendamento, agora=None):
    agora = agora or timezone.now()
    return [
        novo for novo in TRANSICOES[agendamento.status]
        if novo not in SO_DEPOIS_DO_INICIO or agendamento.inicio <= agora
    ]


def mudar_status(agendamento, novo, agora=None):
    """Aplica a mudança de status; levanta OperacaoInvalida ou HorarioIndisponivel."""
    with _barreira_do_banco(), transaction.atomic():
        _travar(agendamento.profissional)
        agendamento = Agendamento.objects.select_for_update().get(pk=agendamento.pk)
        if novo not in status_possiveis(agendamento, agora):
            if novo in SO_DEPOIS_DO_INICIO and novo in TRANSICOES[agendamento.status]:
                raise OperacaoInvalida("Só dá para marcar concluído ou falta depois do horário de início.")
            raise OperacaoInvalida("Essa mudança de status não é permitida.")
        if novo in Agendamento.STATUS_ATIVOS and agendamento.status not in Agendamento.STATUS_ATIVOS:
            # Reabrir um agendamento volta a ocupar o horário: precisa estar livre.
            _exigir_livre(agendamento.profissional, agendamento.inicio, agendamento.fim, ignorar=agendamento)
        agendamento.status = novo
        agendamento.save(update_fields=["status", "atualizado_em"])
        return agendamento


def criar_bloqueio(profissional, inicio, fim, motivo="", usuario=None):
    """
    Grava o bloqueio só se não houver agendamento ativo no período.

    Havendo, levanta HorarioIndisponivel com a lista dos afetados: a equipe
    remarca ou cancela e tenta de novo.
    """
    with transaction.atomic():
        _travar(profissional)
        agendamentos, _ = conflitos(profissional, inicio, fim)
        if agendamentos:
            raise HorarioIndisponivel(
                "Há agendamentos nesse período. Remarque ou cancele antes de bloquear.", agendamentos
            )
        return Bloqueio.objects.create(
            profissional=profissional, inicio=inicio, fim=fim, motivo=motivo, criado_por=usuario
        )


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
