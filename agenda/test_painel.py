"""Painel do dia, atendimento, agendamento manual, remarcação e bloqueios (fase 4)."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from django.utils import timezone

from agenda.disponibilidade import horarios_livres
from agenda.models import Agendamento, Bloqueio, Cliente, Configuracao, Expediente, Profissional, Servico
from agenda.painel import montar_grade, resumo_do_dia

pytestmark = pytest.mark.django_db

S = Agendamento.Status


@pytest.fixture
def dia():
    return timezone.localdate() + timedelta(days=2)


def em(dia, hora, minuto=0):
    return datetime.combine(dia, time(hora, minuto), tzinfo=timezone.get_current_timezone())


@pytest.fixture
def corte(db):
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=Decimal("45.00"))


def _profissional(nome, servico, usuario=None):
    prof = Profissional.objects.create(nome=nome, usuario=usuario)
    prof.servicos.add(servico)
    for d in range(7):
        Expediente.objects.create(
            profissional=prof, dia_semana=d, inicio=time(9), fim=time(18),
            intervalo_inicio=time(12), intervalo_fim=time(13),
        )
    return prof


@pytest.fixture
def beto(corte, funcionario):
    """Profissional ligado ao login do funcionário."""
    return _profissional("Beto", corte, usuario=funcionario)


@pytest.fixture
def ana(corte):
    """Outra profissional, sem login."""
    return _profissional("Ana", corte)


def _ag(prof, servico, inicio, nome="Carla", status=S.CONFIRMADO, email="carla@exemplo.com"):
    cliente = Cliente.objects.create(nome=nome, telefone="21999990000", email=email)
    return Agendamento.objects.create(cliente=cliente, profissional=prof, servico=servico, inicio=inicio, status=status)


@pytest.fixture
def logado_dono(client, dono):
    client.force_login(dono)
    return client


@pytest.fixture
def logado_func(client, funcionario):
    client.force_login(funcionario)
    return client


def _painel(client, dia):
    return client.get(reverse("painel"), {"dia": dia.isoformat()}).content.decode()


# ---------------------------------------------------------------- grade


def test_grade_posiciona_blocos_em_linhas_de_5_minutos(corte, ana, dia):
    _ag(ana, corte, em(dia, 10))
    _ag(ana, corte, em(dia, 14, 7), nome="Encaixe")  # fora da grade de 15 min
    grade = montar_grade(dia, [ana], Agendamento.objects.all(), Bloqueio.objects.all())
    assert grade.inicio == em(dia, 9) and grade.fim == em(dia, 18)
    assert grade.linhas == 9 * 12

    blocos = {b.objeto.cliente.nome: b for b in grade.colunas[0].blocos if b.tipo == "agendamento"}
    assert (blocos["Carla"].linha_inicio, blocos["Carla"].linha_fim) == (13, 19)  # 10:00–10:30
    assert (blocos["Encaixe"].linha_inicio, blocos["Encaixe"].linha_fim) == (62, 69)  # 14:07–14:37 ocupa as linhas tocadas

    intervalo = [b for b in grade.colunas[0].blocos if b.tipo == "fora" and b.rotulo == "Intervalo"][0]
    assert (intervalo.linha_inicio, intervalo.linha_fim) == (37, 49)


def test_grade_estica_para_agendamento_fora_do_expediente(corte, ana, dia):
    _ag(ana, corte, em(dia, 19, 30))
    grade = montar_grade(dia, [ana], Agendamento.objects.all(), Bloqueio.objects.all())
    assert grade.fim == em(dia, 20)


def test_grade_sem_nada_usa_horario_padrao(corte, dia):
    prof = Profissional.objects.create(nome="Sem expediente")
    grade = montar_grade(dia, [prof], Agendamento.objects.all(), Bloqueio.objects.all())
    assert (grade.inicio, grade.fim) == (em(dia, 8), em(dia, 18))
    assert grade.colunas[0].blocos[0].rotulo == "Folga"


def test_bloqueio_de_varios_dias_e_recortado_ao_dia(corte, ana, dia):
    Bloqueio.objects.create(profissional=ana, inicio=em(dia - timedelta(days=1), 0), fim=em(dia + timedelta(days=3), 0))
    grade = montar_grade(dia, [ana], Agendamento.objects.all(), Bloqueio.objects.all())
    bloqueio = [b for b in grade.colunas[0].blocos if b.tipo == "bloqueio"][0]
    assert (bloqueio.linha_inicio, bloqueio.linha_fim) == (1, grade.linhas + 1)
    assert (grade.inicio, grade.fim) == (em(dia, 9), em(dia, 18))  # não estica a grade para 24 h


def test_resumo_do_dia(corte, ana, dia):
    _ag(ana, corte, em(dia, 9))
    _ag(ana, corte, em(dia, 10), status=S.CONCLUIDO)
    _ag(ana, corte, em(dia, 11), status=S.FALTA)
    _ag(ana, corte, em(dia, 14), status=S.CANCELADO)
    resumo = resumo_do_dia(montar_grade(dia, [ana], Agendamento.objects.all(), Bloqueio.objects.all()))
    assert resumo == {
        "agendamentos": 2, "concluidos": 1, "faltas": 1, "cancelados": 1, "previsto": Decimal("90.00"),
    }


# ---------------------------------------------------------------- painel e permissões


def test_dono_ve_todos_os_profissionais(logado_dono, corte, beto, ana, dia):
    _ag(beto, corte, em(dia, 10), nome="Cliente do Beto")
    _ag(ana, corte, em(dia, 11), nome="Cliente da Ana")
    html = _painel(logado_dono, dia)
    assert "todos os profissionais" in html
    assert "Cliente do Beto" in html and "Cliente da Ana" in html
    assert reverse("agendamento_novo") in html


def test_funcionario_ve_so_a_propria_agenda(logado_func, corte, beto, ana, dia):
    _ag(beto, corte, em(dia, 10), nome="Cliente do Beto")
    _ag(ana, corte, em(dia, 11), nome="Cliente da Ana")
    html = _painel(logado_func, dia)
    assert "apenas a sua agenda" in html
    assert "Cliente do Beto" in html
    assert "Cliente da Ana" not in html and ">Ana<" not in html
    assert reverse("agendamento_novo") not in html


def test_funcionario_sem_profissional_ligado(logado_func):
    html = logado_func.get(reverse("painel")).content.decode()
    assert "não está ligado a um profissional" in html


def test_profissional_inativo_com_agendamento_aparece_para_o_dono(logado_dono, corte, ana, dia):
    _ag(ana, corte, em(dia, 10))
    ana.ativo = False
    ana.save()
    assert "Ana" in _painel(logado_dono, dia)
    assert "Ana" not in _painel(logado_dono, dia + timedelta(days=1))


def test_data_invalida_mostra_hoje(logado_dono):
    resposta = logado_dono.get(reverse("painel"), {"dia": "ontem"})
    assert resposta.status_code == 200


@pytest.mark.parametrize(
    "nome, args, metodo",
    [
        ("painel", [], "get"), ("agendamento_equipe", [1], "get"), ("agendamento_status", [1], "post"),
        ("agendamento_novo", [], "get"), ("agendamento_remarcar", [1], "get"),
        ("bloqueios", [], "get"), ("bloqueio_novo", [], "get"), ("bloqueio_excluir", [1], "post"),
    ],
)
def test_painel_exige_login(client, nome, args, metodo):
    resposta = getattr(client, metodo)(reverse(nome, args=args))
    assert resposta.status_code == 302
    assert resposta.url.startswith(reverse("login"))


def test_funcionario_nao_abre_agendamento_de_outro(logado_func, corte, beto, ana, dia):
    meu = _ag(beto, corte, em(dia, 10))
    alheio = _ag(ana, corte, em(dia, 10))
    assert logado_func.get(reverse("agendamento_equipe", args=[meu.pk])).status_code == 200
    assert logado_func.get(reverse("agendamento_equipe", args=[alheio.pk])).status_code == 404


def test_funcionario_nao_muda_status_de_outro(logado_func, corte, beto, ana, dia):
    alheio = _ag(ana, corte, em(dia, 10))
    resposta = logado_func.post(reverse("agendamento_status", args=[alheio.pk]), {"status": S.CANCELADO})
    assert resposta.status_code == 404
    alheio.refresh_from_db()
    assert alheio.status == S.CONFIRMADO


@pytest.mark.parametrize("nome", ["agendamento_novo", "agendamento_remarcar"])
def test_funcionario_nao_agenda_nem_remarca(logado_func, corte, beto, dia, nome):
    meu = _ag(beto, corte, em(dia, 10))
    args = [meu.pk] if nome == "agendamento_remarcar" else []
    assert logado_func.get(reverse(nome, args=args)).status_code == 403


# ---------------------------------------------------------------- status


def test_concluido_e_falta_so_depois_do_inicio(logado_dono, corte, ana, dia):
    futuro = _ag(ana, corte, em(dia, 10))
    html = logado_dono.get(reverse("agendamento_equipe", args=[futuro.pk])).content.decode()
    assert 'value="concluido"' not in html and 'value="falta"' not in html and 'value="cancelado"' in html

    resposta = logado_dono.post(reverse("agendamento_status", args=[futuro.pk]), {"status": S.CONCLUIDO}, follow=True)
    assert "depois do horário de início" in resposta.content.decode()
    futuro.refresh_from_db()
    assert futuro.status == S.CONFIRMADO


def test_funcionario_conclui_e_desfaz_o_proprio_atendimento(logado_func, corte, beto):
    inicio = timezone.now().replace(second=0, microsecond=0) - timedelta(hours=1)
    ag = _ag(beto, corte, inicio)
    url = reverse("agendamento_status", args=[ag.pk])
    logado_func.post(url, {"status": S.CONCLUIDO})
    ag.refresh_from_db()
    assert ag.status == S.CONCLUIDO
    html = logado_func.get(reverse("agendamento_equipe", args=[ag.pk])).content.decode()
    assert "Desfazer" in html
    logado_func.post(url, {"status": S.CONFIRMADO})
    ag.refresh_from_db()
    assert ag.status == S.CONFIRMADO


def test_cancelar_pela_equipe_avisa_o_cliente(logado_dono, corte, ana, dia, mailoutbox):
    ag = _ag(ana, corte, em(dia, 10))
    logado_dono.post(reverse("agendamento_status", args=[ag.pk]), {"status": S.CANCELADO})
    ag.refresh_from_db()
    assert ag.status == S.CANCELADO
    assert len(mailoutbox) == 1 and "cancelado" in mailoutbox[0].subject.lower()


def test_reabrir_cancelado_com_horario_ja_ocupado_e_recusado(logado_dono, corte, ana, dia):
    cancelado = _ag(ana, corte, em(dia, 10), status=S.CANCELADO)
    _ag(ana, corte, em(dia, 10), nome="Novo cliente")
    resposta = logado_dono.post(reverse("agendamento_status", args=[cancelado.pk]), {"status": S.CONFIRMADO}, follow=True)
    assert "já tem compromisso" in resposta.content.decode()
    cancelado.refresh_from_db()
    assert cancelado.status == S.CANCELADO


def test_status_invalido(logado_dono, corte, ana, dia):
    ag = _ag(ana, corte, em(dia, 10))
    resposta = logado_dono.post(reverse("agendamento_status", args=[ag.pk]), {"status": "pago"}, follow=True)
    assert "Status inválido" in resposta.content.decode()


# ---------------------------------------------------------------- agendamento manual


def _manual(client, prof, servico, dia, hora="10:00", **extra):
    dados = {"profissional": prof.pk, "servico": servico.pk, "data": dia.isoformat(), "hora": hora, "nome": "Walk-in"}
    dados.update(extra)
    return client.post(reverse("agendamento_novo"), dados)


def test_agendamento_manual_sem_contato(logado_dono, dono, corte, ana, dia, mailoutbox):
    resposta = _manual(logado_dono, ana, corte, dia, hora="10:07")
    assert resposta.status_code == 302
    assert resposta.url == f"{reverse('painel')}?dia={dia.isoformat()}"
    ag = Agendamento.objects.get()
    assert ag.origem == Agendamento.Origem.EQUIPE and ag.criado_por == dono
    assert ag.inicio == em(dia, 10, 7) and ag.preco == Decimal("45.00")
    assert ag.cliente.telefone == "" and ag.cliente.email == ""
    assert mailoutbox == []


def test_agendamento_manual_com_email_confirma(logado_dono, corte, ana, dia, mailoutbox):
    _manual(logado_dono, ana, corte, dia, telefone="(21) 98888-7777", email="Zeca@Exemplo.com")
    ag = Agendamento.objects.get()
    assert ag.cliente.telefone == "21988887777"
    assert mailoutbox[0].to == ["zeca@exemplo.com"]


def test_agendamento_manual_nao_sobrepoe(logado_dono, corte, ana, dia):
    _ag(ana, corte, em(dia, 10), nome="Já marcado")
    resposta = _manual(logado_dono, ana, corte, dia, hora="10:15")
    html = resposta.content.decode()
    assert resposta.status_code == 200
    assert "já tem compromisso" in html and "Já marcado" in html
    assert Agendamento.objects.count() == 1


def test_agendamento_manual_nao_sobrepoe_bloqueio(logado_dono, corte, ana, dia):
    Bloqueio.objects.create(profissional=ana, inicio=em(dia, 15), fim=em(dia, 16), motivo="Médico")
    html = _manual(logado_dono, ana, corte, dia, hora="15:30").content.decode()
    assert "Médico" in html
    assert not Agendamento.objects.exists()


def test_agendamento_manual_fora_do_expediente_avisa(logado_dono, corte, ana, dia):
    resposta = logado_dono.post(
        reverse("agendamento_novo"),
        {"profissional": ana.pk, "servico": corte.pk, "data": dia.isoformat(), "hora": "19:00", "nome": "Tarde"},
        follow=True,
    )
    assert "fora do expediente" in resposta.content.decode()
    assert Agendamento.objects.count() == 1


def test_agendamento_manual_servico_que_o_profissional_nao_faz(logado_dono, corte, ana, dia):
    barba = Servico.objects.create(nome="Barba", duracao_min=20, preco=30)
    html = _manual(logado_dono, ana, barba, dia).content.decode()
    assert "não faz este serviço" in html
    assert not Agendamento.objects.exists()


# ---------------------------------------------------------------- remarcar


def test_remarcar_para_outro_profissional_e_horario(logado_dono, corte, beto, ana, dia, mailoutbox):
    ag = _ag(ana, corte, em(dia, 10))
    resposta = logado_dono.post(
        reverse("agendamento_remarcar", args=[ag.pk]),
        {"profissional": beto.pk, "data": dia.isoformat(), "hora": "15:00"},
    )
    assert resposta.status_code == 302
    ag.refresh_from_db()
    assert ag.profissional == beto
    assert (ag.inicio, ag.fim) == (em(dia, 15), em(dia, 15, 30))
    assert "remarcado" in mailoutbox[0].subject.lower()


def test_remarcar_para_horario_ocupado_e_recusado(logado_dono, corte, ana, dia):
    ag = _ag(ana, corte, em(dia, 10))
    _ag(ana, corte, em(dia, 15), nome="Ocupante")
    html = logado_dono.post(
        reverse("agendamento_remarcar", args=[ag.pk]), {"profissional": ana.pk, "data": dia.isoformat(), "hora": "15:15"}
    ).content.decode()
    assert "Ocupante" in html
    ag.refresh_from_db()
    assert ag.inicio == em(dia, 10)


def test_remarcar_pouco_para_frente_ignora_o_proprio_horario(logado_dono, corte, ana, dia):
    ag = _ag(ana, corte, em(dia, 10))
    logado_dono.post(
        reverse("agendamento_remarcar", args=[ag.pk]), {"profissional": ana.pk, "data": dia.isoformat(), "hora": "10:15"}
    )
    ag.refresh_from_db()
    assert ag.inicio == em(dia, 10, 15)


def test_nao_remarca_atendimento_concluido(logado_dono, corte, ana, dia):
    ag = _ag(ana, corte, em(dia, 10), status=S.CONCLUIDO)
    html = logado_dono.post(
        reverse("agendamento_remarcar", args=[ag.pk]), {"profissional": ana.pk, "data": dia.isoformat(), "hora": "11:00"}
    ).content.decode()
    assert "pendentes ou confirmados" in html


# ---------------------------------------------------------------- bloqueios


def _bloquear(client, dia, prof=None, **dados):
    base = {"de": dia.isoformat(), "das": "14:00", "as_": "16:00", "motivo": "Médico"}
    if prof is not None:
        base["profissional"] = prof.pk
    base.update(dados)
    return client.post(reverse("bloqueio_novo"), base)


def test_funcionario_bloqueia_a_propria_agenda(logado_func, corte, beto, dia):
    resposta = _bloquear(logado_func, dia, prof=beto)
    assert resposta.status_code == 302
    bloqueio = Bloqueio.objects.get()
    assert (bloqueio.profissional, bloqueio.inicio, bloqueio.fim) == (beto, em(dia, 14), em(dia, 16))

    livres = horarios_livres(corte, [beto], [dia])[dia]
    assert em(dia, 13, 30) in livres and em(dia, 14) not in livres and em(dia, 16) in livres


def test_funcionario_nao_bloqueia_agenda_de_outro(logado_func, corte, beto, ana, dia):
    resposta = _bloquear(logado_func, dia, prof=ana)
    assert resposta.status_code == 200
    assert not Bloqueio.objects.exists()


def test_bloqueio_sobre_agendamento_lista_os_afetados_e_nao_salva(logado_dono, corte, ana, dia):
    ag = _ag(ana, corte, em(dia, 15), nome="Cliente afetado")
    html = _bloquear(logado_dono, dia, prof=ana).content.decode()
    assert "Remarque ou cancele" in html
    assert "Cliente afetado" in html and reverse("agendamento_equipe", args=[ag.pk]) in html
    assert not Bloqueio.objects.exists()

    ag.status = S.CANCELADO
    ag.save()
    assert _bloquear(logado_dono, dia, prof=ana).status_code == 302


def test_bloqueio_de_dias_inteiros(logado_dono, ana, dia):
    _bloquear(logado_dono, dia, prof=ana, ate=(dia + timedelta(days=2)).isoformat(), dia_inteiro="on", das="", as_="")
    bloqueio = Bloqueio.objects.get()
    assert bloqueio.inicio == em(dia, 0)
    assert bloqueio.fim == em(dia + timedelta(days=3), 0)


@pytest.mark.parametrize(
    "dados, erro",
    [
        ({"das": "16:00", "as_": "14:00"}, "depois do início"),
        ({"das": "", "as_": ""}, "Dia inteiro"),
        ({"ate": "2000-01-01"}, "igual ou depois"),
    ],
)
def test_bloqueio_invalido(logado_dono, ana, dia, dados, erro):
    html = _bloquear(logado_dono, dia, prof=ana, **dados).content.decode()
    assert erro in html
    assert not Bloqueio.objects.exists()


def test_lista_de_bloqueios_respeita_o_papel(logado_func, corte, beto, ana, dia):
    Bloqueio.objects.create(profissional=beto, inicio=em(dia, 9), fim=em(dia, 10), motivo="Meu")
    Bloqueio.objects.create(profissional=ana, inicio=em(dia, 9), fim=em(dia, 10), motivo="Da Ana")
    html = logado_func.get(reverse("bloqueios")).content.decode()
    assert "Meu" in html and "Da Ana" not in html


def test_funcionario_remove_so_o_proprio_bloqueio(logado_func, corte, beto, ana, dia):
    meu = Bloqueio.objects.create(profissional=beto, inicio=em(dia, 9), fim=em(dia, 10))
    alheio = Bloqueio.objects.create(profissional=ana, inicio=em(dia, 9), fim=em(dia, 10))
    assert logado_func.post(reverse("bloqueio_excluir", args=[alheio.pk])).status_code == 404
    assert logado_func.post(reverse("bloqueio_excluir", args=[meu.pk])).status_code == 302
    assert list(Bloqueio.objects.all()) == [alheio]


def test_remover_bloqueio_nao_redireciona_para_fora(logado_dono, ana, dia):
    b = Bloqueio.objects.create(profissional=ana, inicio=em(dia, 9), fim=em(dia, 10))
    resposta = logado_dono.post(reverse("bloqueio_excluir", args=[b.pk]), {"voltar": "//site-malicioso.com/"})
    assert resposta.url == reverse("bloqueios")
