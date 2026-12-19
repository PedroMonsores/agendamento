"""Cálculo de horários livres e gravação sem conflito (portão da fase 3)."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError, connection, transaction

from agenda.disponibilidade import (
    Intervalo,
    gerar_horarios,
    horarios_livres,
    menos_ocupado,
    profissionais_livres_em,
)
from agenda.models import Agendamento, Bloqueio, Cliente, Configuracao, Expediente, Profissional, Servico
from agenda.reservas import HorarioIndisponivel, cancelar_pelo_cliente, cliente_pode_cancelar, reservar

SP = ZoneInfo("America/Sao_Paulo")
DIA = date(2027, 3, 10)  # quarta-feira
QUARTA = DIA.weekday()
# "Agora" fixo: véspera do DIA, para a antecedência mínima não interferir.
AGORA = datetime(2027, 3, 9, 8, 0, tzinfo=SP)


def h(hora, minuto=0, dia=DIA):
    return datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=SP)


def horas(lista):
    return [f"{x.astimezone(SP):%H:%M}" for x in lista]


# ---------------------------------------------------------------- função pura


def test_janela_simples_em_grade_de_15():
    livres = gerar_horarios([Intervalo(h(9), h(12))], [], duracao_min=30, grade_min=15)
    assert horas(livres)[0] == "09:00"
    assert horas(livres)[-1] == "11:30"  # 11:30 + 30 min = 12:00, cabe exatamente
    assert len(livres) == 11


def test_servico_nao_atravessa_o_intervalo():
    janelas = [Intervalo(h(9), h(12)), Intervalo(h(13), h(18))]
    livres = horas(gerar_horarios(janelas, [], duracao_min=60, grade_min=15))
    assert "11:00" in livres
    assert "11:15" not in livres  # terminaria 12:15, dentro do almoço
    assert not any(x.startswith("12:") for x in livres)
    assert "13:00" in livres
    assert livres[-1] == "17:00"


def test_bloqueio_parcial_derruba_todo_horario_que_toca_nele():
    livres = horas(gerar_horarios([Intervalo(h(9), h(12))], [Intervalo(h(10, 10), h(10, 20))], 30, 15))
    assert "09:30" in livres  # 09:30–10:00, termina antes do bloqueio
    assert "09:45" not in livres and "10:00" not in livres and "10:15" not in livres
    assert "10:30" in livres


def test_horarios_encostados_nao_contam_como_sobreposicao():
    livres = horas(gerar_horarios([Intervalo(h(9), h(12))], [Intervalo(h(10), h(10, 30))], 30, 15))
    assert "09:30" in livres and "10:30" in livres
    assert "09:45" not in livres and "10:00" not in livres and "10:15" not in livres


def test_grade_alinhada_ao_relogio():
    livres = horas(gerar_horarios([Intervalo(h(9, 10), h(10))], [], 30, 15))
    assert livres == ["09:15", "09:30"]


def test_antecedencia_minima():
    livres = horas(gerar_horarios([Intervalo(h(9), h(12))], [], 30, 15, nao_antes_de=h(10, 5)))
    assert livres[0] == "10:15"


def test_servico_maior_que_a_janela_nao_tem_horario():
    assert gerar_horarios([Intervalo(h(9), h(9, 45))], [], 60, 15) == []


def test_bloqueio_que_vem_do_dia_anterior():
    ontem_noite = h(22, dia=DIA - timedelta(days=1))
    livres = horas(gerar_horarios([Intervalo(h(9), h(12))], [Intervalo(ontem_noite, h(10))], 30, 15))
    assert livres[0] == "10:00"


# ---------------------------------------------------------------- com banco



@pytest.fixture
def config(db):
    return Configuracao.carregar()


@pytest.fixture
def corte(db):
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=Decimal("45.00"))


def _profissional(nome, servico, inicio=time(9), fim=time(18), almoco=(time(12), time(13))):
    prof = Profissional.objects.create(nome=nome)
    prof.servicos.add(servico)
    Expediente.objects.create(
        profissional=prof, dia_semana=QUARTA, inicio=inicio, fim=fim,
        intervalo_inicio=almoco[0] if almoco else None, intervalo_fim=almoco[1] if almoco else None,
    )
    return prof


@pytest.fixture
def beto(corte):
    return _profissional("Beto", corte)


@pytest.fixture
def ana(corte):
    return _profissional("Ana", corte)


@pytest.fixture
def cliente(db):
    return Cliente.objects.create(nome="Carla", telefone="21999990000", email="carla@exemplo.com")


def _agendar(prof, servico, cliente, inicio, status=Agendamento.Status.CONFIRMADO):
    return Agendamento.objects.create(cliente=cliente, profissional=prof, servico=servico, inicio=inicio, status=status)


def _livres(servico, profs, dia=DIA, agora=AGORA, config=None):
    return horas(horarios_livres(servico, profs, [dia], agora=agora, config=config)[dia])


@pytest.mark.django_db
def test_dia_sem_expediente_nao_tem_horario(corte, beto, config):
    quinta = DIA + timedelta(days=1)
    assert horarios_livres(corte, [beto], [quinta], agora=AGORA, config=config)[quinta] == {}


@pytest.mark.django_db
def test_expediente_com_almoco(corte, beto, config):
    livres = _livres(corte, [beto], config=config)
    assert livres[0] == "09:00" and livres[-1] == "17:30"
    assert "11:30" in livres and "11:45" not in livres and "12:00" not in livres and "13:00" in livres


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status, ocupa",
    [("pendente", True), ("confirmado", True), ("concluido", True), ("falta", False), ("cancelado", False)],
)
def test_so_status_ativos_ocupam_o_horario(corte, beto, cliente, config, status, ocupa):
    _agendar(beto, corte, cliente, h(10), status=status)
    assert ("10:00" not in _livres(corte, [beto], config=config)) is ocupa


@pytest.mark.django_db
def test_bloqueio_tira_horarios(corte, beto, config):
    Bloqueio.objects.create(profissional=beto, inicio=h(14), fim=h(16), motivo="Médico")
    livres = _livres(corte, [beto], config=config)
    assert "13:30" in livres and "14:00" not in livres and "15:30" not in livres and "16:00" in livres


@pytest.mark.django_db
def test_agenda_de_um_profissional_nao_afeta_outro(corte, beto, ana, cliente, config):
    _agendar(beto, corte, cliente, h(10))
    assert "10:00" not in _livres(corte, [beto], config=config)
    assert "10:00" in _livres(corte, [ana], config=config)
    assert "10:00" in _livres(corte, [beto, ana], config=config)  # “qualquer profissional”


@pytest.mark.django_db
def test_antecedencia_e_grade_vem_da_configuracao(corte, beto, config):
    config.antecedencia_min_horas = 2
    config.intervalo_grade_min = 30
    config.save()
    livres = _livres(corte, [beto], agora=h(9, 10), config=config)
    assert livres[0] == "11:30"  # 09:10 + 2 h = 11:10 → próximo múltiplo de 30 min
    assert all(x.endswith((":00", ":30")) for x in livres)


@pytest.mark.django_db
def test_dia_alem_da_janela_maxima(corte, beto, config):
    config.janela_max_dias = 7
    config.save()
    agora = h(8, dia=DIA - timedelta(days=8))
    assert _livres(corte, [beto], agora=agora, config=config) == []
    assert _livres(corte, [beto], agora=h(8, dia=DIA - timedelta(days=7)), config=config) != []


@pytest.mark.django_db
def test_dia_que_ja_passou(corte, beto, config):
    assert _livres(corte, [beto], agora=h(8, dia=DIA + timedelta(days=7)), config=config) == []


@pytest.mark.django_db
def test_consultas_constantes_para_muitos_profissionais_e_dias(corte, config, django_assert_num_queries):
    profs = [_profissional(f"P{i}", corte) for i in range(10)]
    dias = [DIA + timedelta(days=i) for i in range(30)]
    with django_assert_num_queries(3):
        resultado = horarios_livres(corte, profs, dias, agora=AGORA, config=config)
    assert len(resultado[DIA]) > 0


@pytest.mark.django_db
def test_qualquer_profissional_escolhe_o_menos_ocupado(corte, beto, ana, cliente):
    _agendar(ana, corte, cliente, h(9))
    _agendar(ana, corte, cliente, h(15))
    _agendar(beto, corte, cliente, h(16))
    assert menos_ocupado([beto, ana], DIA) == beto


# ---------------------------------------------------------------- gravação


DADOS = {"nome": "Carla", "telefone": "21999990000", "email": "carla@exemplo.com"}


@pytest.mark.django_db
def test_reservar_grava_confirmado_com_preco_congelado(corte, beto):
    ag = reservar(corte, beto, h(10), agora=AGORA, **DADOS)
    assert ag.profissional == beto
    assert ag.status == Agendamento.Status.CONFIRMADO
    assert ag.origem == Agendamento.Origem.CLIENTE
    assert ag.fim == h(10, 30) and ag.preco == Decimal("45.00")


@pytest.mark.django_db
def test_segunda_reserva_no_mesmo_horario_e_recusada(corte, beto):
    reservar(corte, beto, h(10), agora=AGORA, **DADOS)
    with pytest.raises(HorarioIndisponivel):
        reservar(corte, beto, h(10, 15), agora=AGORA, **{**DADOS, "email": "outro@exemplo.com"})
    assert Agendamento.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("inicio", [h(10, 7), h(12, 0), h(7, 0), h(17, 45)])
def test_reserva_fora_da_grade_ou_do_expediente_e_recusada(corte, beto, inicio):
    with pytest.raises(HorarioIndisponivel):
        reservar(corte, beto, inicio, agora=AGORA, **DADOS)


@pytest.mark.django_db
def test_reserva_respeita_a_antecedencia(corte, beto):
    with pytest.raises(HorarioIndisponivel):
        reservar(corte, beto, h(10), agora=h(9, 30), **DADOS)


@pytest.mark.django_db
def test_reserva_de_profissional_que_nao_faz_o_servico(corte, beto):
    barba = Servico.objects.create(nome="Barba", duracao_min=20, preco=Decimal("30.00"))
    with pytest.raises(HorarioIndisponivel):
        reservar(barba, beto, h(10), agora=AGORA, **DADOS)


@pytest.mark.django_db
def test_reserva_com_qualquer_profissional_vai_para_quem_esta_livre(corte, beto, ana, cliente):
    _agendar(ana, corte, cliente, h(10))
    ag = reservar(corte, None, h(10), agora=AGORA, **DADOS)
    assert ag.profissional == beto
    with pytest.raises(HorarioIndisponivel):
        reservar(corte, None, h(10), agora=AGORA, **DADOS)


@pytest.mark.django_db
def test_mesmo_cliente_e_reaproveitado(corte, beto):
    reservar(corte, beto, h(10), agora=AGORA, **DADOS)
    reservar(corte, beto, h(11), agora=AGORA, **{**DADOS, "email": "CARLA@exemplo.com"})
    assert Cliente.objects.count() == 1


@pytest.mark.django_db
def test_cancelamento_pelo_cliente_respeita_o_prazo(corte, beto, config):
    ag = reservar(corte, beto, h(10), agora=AGORA, **DADOS)
    assert cliente_pode_cancelar(ag, agora=h(8)) is True  # limite padrão: 2 h antes
    assert cliente_pode_cancelar(ag, agora=h(8, 1)) is False
    assert cancelar_pelo_cliente(ag, agora=h(9)) is False
    assert cancelar_pelo_cliente(ag, agora=h(7)) is True
    ag.refresh_from_db()
    assert ag.status == Agendamento.Status.CANCELADO
    assert cancelar_pelo_cliente(ag, agora=h(7)) is False  # não cancela duas vezes
    assert profissionais_livres_em(corte, [beto], h(10), agora=AGORA) == [beto]


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != "postgresql", reason="exclusion constraint existe só no PostgreSQL")
def test_banco_recusa_sobreposicao_mesmo_sem_passar_pela_reserva(corte, beto, cliente):
    _agendar(beto, corte, cliente, h(10))
    with pytest.raises(IntegrityError), transaction.atomic():
        _agendar(beto, corte, cliente, h(10, 15))
    _agendar(beto, corte, cliente, h(10, 15), status=Agendamento.Status.CANCELADO)  # cancelado não conflita
