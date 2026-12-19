"""Página pública de agendamento: fluxo do cliente, e-mails, cancelamento e limites."""

import re
from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from agenda.models import Agendamento, Expediente, Profissional, Servico

pytestmark = pytest.mark.django_db

DADOS = {"nome": "Carla Souza", "telefone": "(21) 99999-0000", "email": "Carla@Exemplo.com"}


@pytest.fixture
def dia():
    # Dois dias à frente: longe da antecedência mínima e dentro da janela de 30 dias.
    return timezone.localdate() + timedelta(days=2)


@pytest.fixture
def corte(db):
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=Decimal("45.00"), descricao="Tesoura e máquina")


def _profissional(nome, *servicos):
    prof = Profissional.objects.create(nome=nome)
    prof.servicos.add(*servicos)
    for d in range(7):
        Expediente.objects.create(
            profissional=prof, dia_semana=d, inicio=time(9), fim=time(18),
            intervalo_inicio=time(12), intervalo_fim=time(13),
        )
    return prof


@pytest.fixture
def beto(corte):
    return _profissional("Beto", corte)


@pytest.fixture
def ana(corte):
    return _profissional("Ana", corte)


def _inicio(dia, hora=10, minuto=0):
    return f"{dia.isoformat()}T{hora:02d}:{minuto:02d}"


def _quando(dia, hora=10, minuto=0):
    return datetime.combine(dia, time(hora, minuto), tzinfo=timezone.get_current_timezone())


def _confirmar(client, servico, prof, dia, hora=10, minuto=0, dados=DADOS):
    if prof is None:
        url = reverse("agendar_confirmar_qualquer", args=[servico.pk])
    else:
        url = reverse("agendar_confirmar", args=[servico.pk, prof.pk])
    return client.post(url, {"inicio": _inicio(dia, hora, minuto), **dados})


# ---------------------------------------------------------------- passos


def test_inicio_lista_so_servicos_agendaveis(client, corte, beto):
    Servico.objects.create(nome="Barba inativa", duracao_min=20, preco=10, ativo=False)
    Servico.objects.create(nome="Sem ninguém", duracao_min=20, preco=10)
    resposta = client.get(reverse("inicio"))
    assert resposta.status_code == 200
    html = resposta.content.decode()
    assert "Corte" in html and "45,00" in html
    assert "Barba inativa" not in html and "Sem ninguém" not in html
    assert "Área da equipe" in html and reverse("privacidade") in html


def test_inicio_tambem_abre_para_a_equipe_logada(client, dono, corte, beto):
    client.force_login(dono)
    resposta = client.get(reverse("inicio"))
    assert resposta.status_code == 200
    assert "Agende seu horário" in resposta.content.decode()


def test_profissional_inativo_nao_aparece(client, corte, beto, ana):
    ana.ativo = False
    ana.save()
    html = client.get(reverse("agendar_profissional", args=[corte.pk])).content.decode()
    assert "Beto" in html and "Ana" not in html
    assert "Qualquer profissional" not in html  # só faz sentido com mais de um


def test_qualquer_profissional_aparece_com_dois_ou_mais(client, corte, beto, ana):
    html = client.get(reverse("agendar_profissional", args=[corte.pk])).content.decode()
    assert "Qualquer profissional" in html


@pytest.mark.parametrize("situacao", ["servico_inativo", "profissional_de_outro_servico", "inexistente"])
def test_urls_invalidas_dao_404(client, corte, beto, situacao):
    if situacao == "servico_inativo":
        corte.ativo = False
        corte.save()
        url = reverse("agendar_horario", args=[corte.pk, beto.pk])
    elif situacao == "profissional_de_outro_servico":
        barba = Servico.objects.create(nome="Barba", duracao_min=20, preco=30)
        _profissional("Caio", barba)
        url = reverse("agendar_horario", args=[corte.pk, Profissional.objects.get(nome="Caio").pk])
    else:
        url = reverse("agendar_profissional", args=[9999])
    assert client.get(url).status_code == 404


def test_horarios_do_dia_escolhido(client, corte, beto, dia):
    url = reverse("agendar_horario", args=[corte.pk, beto.pk])
    html = client.get(f"{url}?dia={dia.isoformat()}").content.decode()
    confirmar = reverse("agendar_confirmar", args=[corte.pk, beto.pk])
    assert f'{confirmar}?inicio={_inicio(dia, 9)}' in html
    assert f'{confirmar}?inicio={_inicio(dia, 17, 30)}' in html
    assert f'{confirmar}?inicio={_inicio(dia, 12)}' not in html  # almoço
    assert "Manhã" in html and "Tarde" in html


def test_horario_ocupado_some_da_lista(client, corte, beto, dia):
    _confirmar(client, corte, beto, dia, 10)
    url = reverse("agendar_horario", args=[corte.pk, beto.pk])
    html = client.get(f"{url}?dia={dia.isoformat()}").content.decode()
    assert f"inicio={_inicio(dia, 10)}" not in html
    assert f"inicio={_inicio(dia, 10, 30)}" in html


def test_sem_expediente_mostra_aviso(client, corte):
    prof = Profissional.objects.create(nome="Sem agenda")
    prof.servicos.add(corte)
    html = client.get(reverse("agendar_horario", args=[corte.pk, prof.pk])).content.decode()
    assert "Não há horários livres" in html


# ---------------------------------------------------------------- confirmação


def test_agendamento_completo_com_email(client, corte, beto, dia, mailoutbox):
    resposta = _confirmar(client, corte, beto, dia, 10)
    ag = Agendamento.objects.get()
    assert resposta.status_code == 302
    assert resposta.url == reverse("agendamento_detalhe", args=[ag.token_cancelamento])
    assert ag.inicio == _quando(dia, 10)
    assert ag.cliente.telefone == "21999990000" and ag.cliente.email == "carla@exemplo.com"

    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == ["carla@exemplo.com"]
    assert "confirmado" in email.subject.lower()
    assert str(ag.token_cancelamento) in email.body
    assert "Beto" in email.body and "10:00" in email.body

    html = client.get(resposta.url).content.decode()
    assert "Agendamento confirmado" in html
    assert "(21) 99999-0000" in html
    assert "Cancelar agendamento" in html


def test_dados_invalidos_nao_gravam(client, corte, beto, dia):
    resposta = _confirmar(client, corte, beto, dia, 10, dados={**DADOS, "telefone": "1234", "email": "x"})
    assert resposta.status_code == 200
    html = resposta.content.decode()
    assert "telefone com DDD" in html
    assert not Agendamento.objects.exists()


def test_horario_fora_da_grade_volta_para_a_lista(client, corte, beto, dia):
    url = reverse("agendar_confirmar", args=[corte.pk, beto.pk])
    resposta = client.get(f"{url}?inicio={_inicio(dia, 10, 7)}")
    assert resposta.status_code == 302
    assert f"dia={dia.isoformat()}" in resposta.url


def test_segundo_cliente_no_mesmo_horario_recebe_aviso(client, corte, beto, dia):
    url = reverse("agendar_confirmar", args=[corte.pk, beto.pk])
    tela = client.get(f"{url}?inicio={_inicio(dia, 10)}")  # os dois abriram a tela ao mesmo tempo
    assert tela.status_code == 200
    _confirmar(client, corte, beto, dia, 10)
    resposta = client.post(url, {"inicio": _inicio(dia, 10), **DADOS}, follow=True)
    assert Agendamento.objects.count() == 1
    assert "não está mais disponível" in resposta.content.decode()


def test_qualquer_profissional_atribui_quem_esta_livre(client, corte, beto, ana, dia):
    _confirmar(client, corte, beto, dia, 10)
    _confirmar(client, corte, None, dia, 10, dados={**DADOS, "email": "outra@exemplo.com"})
    assert sorted(a.profissional.nome for a in Agendamento.objects.all()) == ["Ana", "Beto"]


def test_limite_de_agendamentos_por_ip(client, corte, beto, dia, settings):
    settings.LIMITE_AGENDAMENTOS_POR_HORA = 2
    assert _confirmar(client, corte, beto, dia, 9).status_code == 302
    assert _confirmar(client, corte, beto, dia, 10).status_code == 302
    resposta = _confirmar(client, corte, beto, dia, 11)
    assert resposta.status_code == 429
    assert Agendamento.objects.count() == 2


def test_limite_usa_o_ip_do_proxy_confiavel(client, corte, beto, dia, settings):
    settings.LIMITE_AGENDAMENTOS_POR_HORA = 1
    settings.PROXIES_CONFIAVEIS = 1
    assert client.post(
        reverse("agendar_confirmar", args=[corte.pk, beto.pk]),
        {"inicio": _inicio(dia, 9), **DADOS}, HTTP_X_FORWARDED_FOR="1.1.1.1, 2.2.2.2",
    ).status_code == 302
    # Mesmo IP real (2.2.2.2), com a primeira entrada forjada: continua limitado.
    assert client.post(
        reverse("agendar_confirmar", args=[corte.pk, beto.pk]),
        {"inicio": _inicio(dia, 10), **DADOS}, HTTP_X_FORWARDED_FOR="9.9.9.9, 2.2.2.2",
    ).status_code == 429
    # Outro IP real passa.
    assert client.post(
        reverse("agendar_confirmar", args=[corte.pk, beto.pk]),
        {"inicio": _inicio(dia, 11), **DADOS}, HTTP_X_FORWARDED_FOR="3.3.3.3",
    ).status_code == 302


# ---------------------------------------------------------------- cancelamento


def test_cliente_cancela_pelo_link(client, corte, beto, dia, mailoutbox):
    _confirmar(client, corte, beto, dia, 10)
    ag = Agendamento.objects.get()
    resposta = client.post(reverse("agendamento_cancelar", args=[ag.token_cancelamento]), follow=True)
    ag.refresh_from_db()
    assert ag.status == Agendamento.Status.CANCELADO
    assert "Agendamento cancelado" in resposta.content.decode()
    assert "cancelado" in mailoutbox[-1].subject.lower()

    url = reverse("agendar_horario", args=[corte.pk, beto.pk])
    assert f"inicio={_inicio(dia, 10)}" in client.get(f"{url}?dia={dia.isoformat()}").content.decode()


def test_cancelar_fora_do_prazo_nao_cancela(client, corte, beto, cliente_perto):
    ag = cliente_perto
    html = client.get(reverse("agendamento_detalhe", args=[ag.token_cancelamento])).content.decode()
    assert "Cancelar agendamento" not in html
    assert "prazo para cancelar" in html
    client.post(reverse("agendamento_cancelar", args=[ag.token_cancelamento]))
    ag.refresh_from_db()
    assert ag.status == Agendamento.Status.CONFIRMADO


@pytest.fixture
def cliente_perto(corte, beto):
    from agenda.models import Cliente

    cliente = Cliente.objects.create(nome="Davi", telefone="21988887777", email="davi@exemplo.com")
    inicio = timezone.now().replace(second=0, microsecond=0) + timedelta(hours=1)
    return Agendamento.objects.create(cliente=cliente, profissional=beto, servico=corte, inicio=inicio)


def test_cancelar_exige_post(client, cliente_perto):
    assert client.get(reverse("agendamento_cancelar", args=[cliente_perto.token_cancelamento])).status_code == 405


def test_token_desconhecido_da_404(client):
    assert client.get("/agendamento/00000000-0000-4000-8000-000000000000/").status_code == 404


def test_pagina_do_agendamento_nao_e_indexada(client, cliente_perto):
    html = client.get(reverse("agendamento_detalhe", args=[cliente_perto.token_cancelamento])).content.decode()
    assert re.search(r'<meta name="robots" content="noindex">', html)


def test_politica_de_privacidade(client):
    resposta = client.get(reverse("privacidade"))
    assert resposta.status_code == 200
    assert "LGPD" in resposta.content.decode() or "13.709" in resposta.content.decode()
