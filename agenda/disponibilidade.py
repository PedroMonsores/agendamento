"""
Cálculo de horários livres.

Um horário está livre quando o serviço cabe inteiro no expediente do
profissional (fora do intervalo), não toca em bloqueio, não se sobrepõe a
agendamento ativo e respeita a antecedência mínima e a janela máxima.

`gerar_horarios` é pura (sem banco) e concentra as regras; `horarios_livres`
carrega os dados de vários profissionais e dias com poucas consultas.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from .models import Agendamento, Bloqueio, Configuracao, Expediente


@dataclass(frozen=True)
class Intervalo:
    """Período semiaberto [inicio, fim)."""

    inicio: datetime
    fim: datetime

    def sobrepoe(self, outro):
        return self.inicio < outro.fim and outro.inicio < self.fim


def janelas_do_expediente(expediente, dia, tz):
    """Períodos de trabalho de um dia, já sem o intervalo (almoço)."""

    def em(t):
        return datetime.combine(dia, t, tzinfo=tz)

    if expediente.intervalo_inicio and expediente.intervalo_fim:
        return [
            Intervalo(em(expediente.inicio), em(expediente.intervalo_inicio)),
            Intervalo(em(expediente.intervalo_fim), em(expediente.fim)),
        ]
    return [Intervalo(em(expediente.inicio), em(expediente.fim))]


def _primeiro_na_grade(momento, grade_min):
    """Primeiro horário >= momento que cai num múltiplo da grade (contada da meia-noite local)."""
    meia_noite = momento.replace(hour=0, minute=0, second=0, microsecond=0)
    minutos = (momento - meia_noite) / timedelta(minutes=1)
    passos = -(-minutos // grade_min)  # arredonda para cima
    return meia_noite + timedelta(minutes=passos * grade_min)


def gerar_horarios(janelas, ocupados, duracao_min, grade_min, nao_antes_de=None):
    """
    Inícios possíveis para um serviço de `duracao_min` minutos.

    janelas: períodos de trabalho; ocupados: bloqueios e agendamentos ativos;
    nao_antes_de: antecedência mínima (o horário precisa começar a partir dele).
    """
    duracao = timedelta(minutes=duracao_min)
    passo = timedelta(minutes=grade_min)
    ocupados = sorted(ocupados, key=lambda o: o.inicio)
    horarios = []
    for janela in sorted(janelas, key=lambda j: j.inicio):
        inicio = _primeiro_na_grade(janela.inicio, grade_min)
        while inicio + duracao <= janela.fim:
            candidato = Intervalo(inicio, inicio + duracao)
            if (nao_antes_de is None or inicio >= nao_antes_de) and not any(
                candidato.sobrepoe(o) for o in ocupados
            ):
                horarios.append(inicio)
            inicio += passo
    return horarios


def dias_reservaveis(config=None, agora=None):
    """Datas de hoje até o fim da janela máxima (inclusive)."""
    config = config or Configuracao.carregar()
    hoje = timezone.localdate(agora or timezone.now())
    return [hoje + timedelta(days=i) for i in range(config.janela_max_dias + 1)]


def horarios_livres(servico, profissionais, dias, agora=None, config=None):
    """
    Horários livres de cada dia, com os profissionais livres em cada horário.

    Retorna {dia: {inicio: [profissional, ...]}}, com os dias e horários em ordem.
    Faz três consultas, qualquer que seja o número de profissionais e dias.
    """
    config = config or Configuracao.carregar()
    agora = agora or timezone.now()
    tz = timezone.get_current_timezone()
    profissionais = list(profissionais)
    dias = sorted(set(dias))
    resultado = {dia: {} for dia in dias}
    if not profissionais or not dias:
        return resultado

    ids = [p.pk for p in profissionais]
    periodo_inicio = datetime.combine(dias[0], time.min, tzinfo=tz)
    periodo_fim = datetime.combine(dias[-1] + timedelta(days=1), time.min, tzinfo=tz)

    expedientes = defaultdict(dict)
    for exp in Expediente.objects.filter(profissional_id__in=ids):
        expedientes[exp.profissional_id][exp.dia_semana] = exp

    ocupados = defaultdict(list)
    for prof_id, inicio, fim in Bloqueio.objects.filter(
        profissional_id__in=ids, inicio__lt=periodo_fim, fim__gt=periodo_inicio
    ).values_list("profissional_id", "inicio", "fim"):
        ocupados[prof_id].append(Intervalo(inicio, fim))
    for prof_id, inicio, fim in Agendamento.objects.filter(
        profissional_id__in=ids,
        status__in=Agendamento.STATUS_ATIVOS,
        inicio__lt=periodo_fim,
        fim__gt=periodo_inicio,
    ).values_list("profissional_id", "inicio", "fim"):
        ocupados[prof_id].append(Intervalo(inicio, fim))

    nao_antes_de = agora + timedelta(hours=config.antecedencia_min_horas)
    ultimo_dia = dias_reservaveis(config, agora)[-1]

    for dia in dias:
        if dia > ultimo_dia:
            continue
        por_horario = defaultdict(list)
        for prof in profissionais:
            exp = expedientes[prof.pk].get(dia.weekday())
            if not exp:
                continue
            janelas = janelas_do_expediente(exp, dia, tz)
            for inicio in gerar_horarios(
                janelas, ocupados[prof.pk], servico.duracao_min, config.intervalo_grade_min, nao_antes_de
            ):
                por_horario[inicio].append(prof)
        resultado[dia] = dict(sorted(por_horario.items()))
    return resultado


def profissionais_livres_em(servico, profissionais, inicio, agora=None, config=None):
    """Profissionais (entre os dados) livres para o serviço exatamente neste início."""
    dia = timezone.localtime(inicio).date()
    livres = horarios_livres(servico, profissionais, [dia], agora=agora, config=config)
    return livres[dia].get(inicio, [])


def profissionais_do_servico(servico):
    """Profissionais ativos que fazem o serviço, em ordem de nome."""
    return servico.profissionais.filter(ativo=True).order_by("nome", "pk")


def menos_ocupado(profissionais, dia):
    """Regra do “qualquer profissional”: o livre com menos atendimentos no dia."""
    tz = timezone.get_current_timezone()
    inicio = datetime.combine(dia, time.min, tzinfo=tz)
    fim = inicio + timedelta(days=1)
    contagem = defaultdict(int)
    for prof_id in Agendamento.objects.filter(
        profissional__in=profissionais,
        status__in=Agendamento.STATUS_ATIVOS,
        inicio__gte=inicio,
        inicio__lt=fim,
    ).values_list("profissional_id", flat=True):
        contagem[prof_id] += 1
    return min(profissionais, key=lambda p: (contagem[p.pk], p.nome, p.pk))


def data_de(valor):
    """Converte 'AAAA-MM-DD' em date; None se inválido."""
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        return None


def inicio_de(valor):
    """Converte 'AAAA-MM-DDTHH:MM' (hora local) em datetime com fuso; None se inválido."""
    try:
        momento = datetime.fromisoformat(valor)
    except (TypeError, ValueError):
        return None
    if timezone.is_naive(momento):
        momento = momento.replace(tzinfo=timezone.get_current_timezone())
    return momento
