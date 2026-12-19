"""
Montagem do painel do dia: uma coluna por profissional numa grade de horário.

Cada linha da grade vale MINUTOS_POR_LINHA minutos; o template posiciona os
blocos com `grid-row: inicio / fim`. A grade vai da primeira à última hora
cheia que contém expedientes e agendamentos do dia (08:00–18:00 se não houver nada).
"""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from .models import Agendamento, Expediente

MINUTOS_POR_LINHA = 5
PADRAO = (time(8), time(18))


@dataclass
class Bloco:
    tipo: str  # "agendamento", "bloqueio", "fora"
    linha_inicio: int
    linha_fim: int
    inicio: datetime
    fim: datetime
    objeto: object = None
    rotulo: str = ""

    @property
    def curto(self):
        return (self.fim - self.inicio) <= timedelta(minutes=20)


@dataclass
class Coluna:
    profissional: object
    expediente: object = None
    blocos: list = field(default_factory=list)
    cancelados: list = field(default_factory=list)

    @property
    def conteudo(self):
        """Agendamentos e bloqueios em ordem de horário (sem as faixas de fora do expediente)."""
        return [b for b in self.blocos if b.tipo != "fora"]


@dataclass
class Grade:
    dia: object
    inicio: datetime
    fim: datetime
    colunas: list
    agora_linha: int = None

    @property
    def linhas(self):
        return int((self.fim - self.inicio) / timedelta(minutes=MINUTOS_POR_LINHA))

    @property
    def horas(self):
        rotulos = []
        momento = self.inicio
        while momento < self.fim:
            rotulos.append((f"{momento:%H:%M}", self.linha(momento)))
            momento += timedelta(hours=1)
        return rotulos

    def linha(self, momento, para_cima=False):
        """Linha da grade (1 = início) em que o momento cai."""
        passos = (momento - self.inicio) / timedelta(minutes=MINUTOS_POR_LINHA)
        passos = math.ceil(passos) if para_cima else math.floor(passos)
        return max(1, min(self.linhas + 1, passos + 1))

    def bloco(self, tipo, inicio, fim, objeto=None, rotulo=""):
        """Bloco recortado aos limites da grade; ocupa ao menos uma linha."""
        inicio, fim = max(inicio, self.inicio), min(fim, self.fim)
        linha_inicio = self.linha(inicio)
        linha_fim = max(self.linha(fim, para_cima=True), linha_inicio + 1)
        return Bloco(tipo, linha_inicio, linha_fim, inicio, fim, objeto, rotulo)


def _hora_cheia_para_baixo(momento):
    return momento.replace(minute=0, second=0, microsecond=0)


def _hora_cheia_para_cima(momento):
    cheia = _hora_cheia_para_baixo(momento)
    return cheia if cheia == momento else cheia + timedelta(hours=1)


def montar_grade(dia, profissionais, agendamentos, bloqueios, agora=None):
    """
    profissionais: colunas, na ordem dada.
    agendamentos, bloqueios: querysets já filtrados pelo que o usuário pode ver.
    """
    tz = timezone.get_current_timezone()
    agora = agora or timezone.now()
    dia_inicio = datetime.combine(dia, time.min, tzinfo=tz)
    dia_fim = dia_inicio + timedelta(days=1)
    profissionais = list(profissionais)
    ids = [p.pk for p in profissionais]

    expedientes = {
        e.profissional_id: e for e in Expediente.objects.filter(profissional_id__in=ids, dia_semana=dia.weekday())
    }
    ags = defaultdict(list)
    for ag in agendamentos.filter(profissional_id__in=ids, inicio__lt=dia_fim, fim__gt=dia_inicio).order_by("inicio"):
        ags[ag.profissional_id].append(ag)
    blqs = defaultdict(list)
    for b in bloqueios.filter(profissional_id__in=ids, inicio__lt=dia_fim, fim__gt=dia_inicio).order_by("inicio"):
        blqs[b.profissional_id].append(b)

    # Limites: expedientes e agendamentos do dia (bloqueios longos, como férias, não esticam a grade).
    marcos = []
    for e in expedientes.values():
        marcos += [datetime.combine(dia, e.inicio, tzinfo=tz), datetime.combine(dia, e.fim, tzinfo=tz)]
    for lista in ags.values():
        for ag in lista:
            if ag.status != Agendamento.Status.CANCELADO:
                marcos += [max(ag.inicio, dia_inicio), min(ag.fim, dia_fim)]
    if marcos:
        inicio = _hora_cheia_para_baixo(min(marcos).astimezone(tz))
        fim = min(_hora_cheia_para_cima(max(marcos).astimezone(tz)), dia_fim)
    else:
        inicio, fim = (datetime.combine(dia, t, tzinfo=tz) for t in PADRAO)

    grade = Grade(dia=dia, inicio=inicio, fim=fim, colunas=[])
    if inicio <= agora < fim:
        grade.agora_linha = grade.linha(agora)

    def em(t):
        return datetime.combine(dia, t, tzinfo=tz)

    for prof in profissionais:
        exp = expedientes.get(prof.pk)
        coluna = Coluna(profissional=prof, expediente=exp)
        if exp is None:
            coluna.blocos.append(grade.bloco("fora", inicio, fim, rotulo="Folga"))
        else:
            faixas = [(inicio, em(exp.inicio), ""), (em(exp.fim), fim, "")]
            if exp.intervalo_inicio and exp.intervalo_fim:
                faixas.append((em(exp.intervalo_inicio), em(exp.intervalo_fim), "Intervalo"))
            for de, ate, rotulo in faixas:
                if ate > de:
                    coluna.blocos.append(grade.bloco("fora", de, ate, rotulo=rotulo))

        conteudo = []
        for ag in ags[prof.pk]:
            if ag.status == Agendamento.Status.CANCELADO:
                coluna.cancelados.append(ag)
            else:
                conteudo.append(grade.bloco("agendamento", ag.inicio, ag.fim, objeto=ag))
        for b in blqs[prof.pk]:
            if b.fim > inicio and b.inicio < fim:
                conteudo.append(grade.bloco("bloqueio", b.inicio, b.fim, objeto=b, rotulo=b.motivo or "Bloqueado"))
        coluna.blocos += sorted(conteudo, key=lambda bl: bl.inicio)
        grade.colunas.append(coluna)
    return grade


def resumo_do_dia(grade):
    """Contagens e valor previsto (pendentes, confirmados e concluídos) do que está na grade."""
    agendamentos = [b.objeto for c in grade.colunas for b in c.blocos if b.tipo == "agendamento"]
    cancelados = sum(len(c.cancelados) for c in grade.colunas)
    ativos = [a for a in agendamentos if a.ativo]
    S = Agendamento.Status
    return {
        "agendamentos": len(ativos),
        "concluidos": sum(1 for a in agendamentos if a.status == S.CONCLUIDO),
        "faltas": sum(1 for a in agendamentos if a.status == S.FALTA),
        "cancelados": cancelados,
        "previsto": sum((a.preco for a in ativos), Decimal("0")),
    }
