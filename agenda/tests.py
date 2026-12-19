from datetime import time, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from agenda.models import Agendamento, Bloqueio, Cliente, Configuracao, DiaSemana, Expediente, Profissional, Servico

pytestmark = pytest.mark.django_db


@pytest.fixture
def corte():
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=Decimal("45.00"))


@pytest.fixture
def profissional(corte):
    prof = Profissional.objects.create(nome="Beto")
    prof.servicos.add(corte)
    return prof


@pytest.fixture
def cliente():
    return Cliente.objects.create(nome="Carla", telefone="21999990000", email="carla@exemplo.com")


def test_configuracao_e_linha_unica():
    config = Configuracao.carregar()
    assert config.pk == 1
    assert config.intervalo_grade_min == 15
    outra = Configuracao(nome="Outra")
    outra.save()
    assert Configuracao.objects.count() == 1
    assert Configuracao.carregar().nome == "Outra"


def test_agendamento_congela_preco_e_duracao_e_calcula_fim(corte, profissional, cliente):
    inicio = timezone.now().replace(microsecond=0) + timedelta(days=1)
    ag = Agendamento.objects.create(cliente=cliente, profissional=profissional, servico=corte, inicio=inicio)
    assert ag.preco == Decimal("45.00")
    assert ag.duracao_min == 30
    assert ag.fim == inicio + timedelta(minutes=30)
    assert ag.ativo

    corte.preco = Decimal("60.00")
    corte.save()
    ag.refresh_from_db()
    assert ag.preco == Decimal("45.00")


def test_status_inativos_liberam_horario(corte, profissional, cliente):
    ag = Agendamento.objects.create(
        cliente=cliente, profissional=profissional, servico=corte,
        inicio=timezone.now() + timedelta(days=1), status=Agendamento.Status.CANCELADO,
    )
    assert not ag.ativo


def test_agendamento_protege_servico_em_uso(corte, profissional, cliente):
    Agendamento.objects.create(cliente=cliente, profissional=profissional, servico=corte, inicio=timezone.now())
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            corte.delete()


def test_bloqueio_exige_fim_apos_inicio(profissional):
    agora = timezone.now()
    bloqueio = Bloqueio(profissional=profissional, inicio=agora, fim=agora)
    with pytest.raises(ValidationError):
        bloqueio.full_clean()
    with pytest.raises(IntegrityError):
        bloqueio.save()


def test_expediente_um_por_dia(profissional):
    Expediente.objects.create(profissional=profissional, dia_semana=DiaSemana.SEGUNDA, inicio=time(9), fim=time(18))
    with pytest.raises(IntegrityError):
        Expediente.objects.create(profissional=profissional, dia_semana=DiaSemana.SEGUNDA, inicio=time(10), fim=time(12))


def test_expediente_intervalo_dentro_do_horario(profissional):
    fora = Expediente(
        profissional=profissional, dia_semana=DiaSemana.TERCA,
        inicio=time(9), fim=time(18), intervalo_inicio=time(17), intervalo_fim=time(19),
    )
    with pytest.raises(ValidationError):
        fora.full_clean()
    with pytest.raises(IntegrityError):
        fora.save()


def test_expediente_valido_com_intervalo(profissional):
    exp = Expediente(
        profissional=profissional, dia_semana=DiaSemana.QUARTA,
        inicio=time(9), fim=time(18), intervalo_inicio=time(12), intervalo_fim=time(13),
    )
    exp.full_clean()
    exp.save()
    assert "Quarta-feira 09:00–18:00" in str(exp)
