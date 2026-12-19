"""Modo demonstração e preparação para produção (fase 6)."""

import io
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from agenda.demo import EMAIL_DONO, EMAIL_FUNCIONARIO, SENHA_DEMO, popular, proximo_reset, recriar_se_vencida
from agenda.models import Agendamento, Bloqueio, Configuracao, Expediente, Profissional, Servico
from agenda.relatorio import Mes, gerar
from contas.models import Usuario

pytestmark = pytest.mark.django_db

S = Agendamento.Status
AGORA = datetime(2026, 12, 16, 14, 20, tzinfo=timezone.get_current_timezone())  # uma quarta-feira à tarde


@pytest.fixture
def demo(settings):
    settings.DEMO_MODE = True
    popular(agora=AGORA)
    return settings


# ---------------------------------------------------------------- seed_demo


def test_seed_recusa_sem_demo_mode(settings):
    settings.DEMO_MODE = False
    with pytest.raises(CommandError, match="DEMO_MODE"):
        call_command("seed_demo")


def test_seed_com_force(settings):
    settings.DEMO_MODE = False
    saida = io.StringIO()
    call_command("seed_demo", "--force", stdout=saida)
    assert "Demonstração recriada" in saida.getvalue()
    assert Servico.objects.count() == 8 and Profissional.objects.count() == 3
    assert Usuario.objects.filter(is_superuser=False).count() == 2


def test_seed_e_idempotente(demo):
    def retrato():
        return sorted(
            Agendamento.objects.values_list("profissional__nome", "servico__nome", "inicio", "status", "preco")
        )

    primeiro = retrato()
    popular(agora=AGORA)
    assert len(primeiro) > 300
    assert retrato() == primeiro  # mesmo resultado: recria, não acumula


def test_seed_cria_os_logins_de_demonstracao(demo, client):
    dono = Usuario.objects.get(email=EMAIL_DONO)
    funcionario = Usuario.objects.get(email=EMAIL_FUNCIONARIO)
    assert dono.e_dono and funcionario.e_funcionario
    assert dono.check_password(SENHA_DEMO) and funcionario.check_password(SENHA_DEMO)
    assert funcionario.profissional.nome == "Rafael Moura"


def test_seed_apaga_dados_de_visitantes_e_mantem_superusuario(demo):
    admin = Usuario.objects.create_superuser(email="admin@exemplo.com", password="x-admin-123")
    Usuario.objects.create_user(email="visitante@exemplo.com", password="x-vis-123")
    Servico.objects.create(nome="Criado por visitante", duracao_min=10, preco=1)
    popular(agora=AGORA)
    assert Usuario.objects.filter(pk=admin.pk).exists()
    assert not Usuario.objects.filter(email="visitante@exemplo.com").exists()
    assert not Servico.objects.filter(nome="Criado por visitante").exists()


def test_seed_nunca_sobrepoe_agendamentos_nem_bloqueios(demo):
    por_prof = defaultdict(list)
    for ag in Agendamento.objects.filter(status__in=Agendamento.STATUS_ATIVOS).order_by("inicio"):
        por_prof[ag.profissional_id].append(ag)
    for lista in por_prof.values():
        for anterior, seguinte in zip(lista, lista[1:]):
            assert anterior.fim <= seguinte.inicio
    for b in Bloqueio.objects.all():
        assert not Agendamento.objects.filter(
            profissional=b.profissional, status__in=Agendamento.STATUS_ATIVOS, inicio__lt=b.fim, fim__gt=b.inicio
        ).exists()


def test_seed_respeita_o_expediente(demo):
    for ag in Agendamento.objects.select_related("profissional"):
        local_inicio, local_fim = timezone.localtime(ag.inicio), timezone.localtime(ag.fim)
        exp = Expediente.objects.get(profissional=ag.profissional, dia_semana=local_inicio.weekday())
        assert exp.inicio <= local_inicio.time() and local_fim.time() <= exp.fim
        assert local_fim.time() <= exp.intervalo_inicio or local_inicio.time() >= exp.intervalo_fim


def test_seed_status_coerentes_com_o_tempo(demo):
    assert not Agendamento.objects.filter(fim__lte=AGORA, status__in=[S.CONFIRMADO, S.PENDENTE]).exists()
    assert not Agendamento.objects.filter(inicio__gt=AGORA, status__in=[S.CONCLUIDO, S.FALTA]).exists()
    hoje = timezone.localtime(AGORA).date()
    assert Agendamento.objects.filter(inicio__date=hoje, status=S.CONCLUIDO).exists()
    assert Agendamento.objects.filter(inicio__gt=AGORA, status=S.CONFIRMADO).exists()


def test_seed_tem_historico_para_o_relatorio_e_preco_congelado(demo):
    atual = gerar(Mes(2026, 12), Agendamento.objects.all(), agora=AGORA)
    for mes in (Mes(2026, 9), Mes(2026, 10), Mes(2026, 11)):
        rel = gerar(mes, Agendamento.objects.all(), agora=AGORA)
        assert rel.total.concluidos > 50 and rel.total.faturamento > 0
        corte = Agendamento.objects.filter(
            servico__nome="Corte masculino", inicio__gte=mes.limites()[0], inicio__lt=mes.limites()[1]
        )
        assert set(corte.values_list("preco", flat=True)) == {Decimal("40.00")}
    assert atual.total.concluidos > 0
    assert Servico.objects.get(nome="Corte masculino").preco == Decimal("45.00")


# ---------------------------------------------------------------- telas da demo


def test_login_com_um_clique(demo, client):
    html = client.get(reverse("login")).content.decode()
    assert "Entrar como dono" in html and "Entrar como funcionário" in html
    assert EMAIL_DONO in html and SENHA_DEMO in html
    assert "Esqueci minha senha" not in html
    resposta = client.post(reverse("login"), {"username": EMAIL_FUNCIONARIO, "password": SENHA_DEMO})
    assert resposta.status_code == 302 and resposta.url == reverse("painel")


def test_sem_demo_nao_mostra_os_logins(client, settings):
    settings.DEMO_MODE = False
    html = client.get(reverse("login")).content.decode()
    assert "Entrar como dono" not in html and "Esqueci minha senha" in html


def test_aviso_de_reset_no_topo(demo, client):
    html = client.get(reverse("inicio")).content.decode()
    proxima = timezone.localtime(proximo_reset())
    assert f"a partir de {proxima:%d/%m} às {proxima:%H:%M}" in html


def _envelhecer(horas):
    """Simula que a demonstração foi recriada `horas` atrás."""
    Configuracao.objects.filter(pk=1).update(demo_recriada_em=timezone.now() - timedelta(hours=horas))
    cache.clear()


def test_dentro_do_prazo_nao_recria(demo):
    _envelhecer(5)
    Servico.objects.create(nome="Criado por visitante", duracao_min=10, preco=1)
    assert recriar_se_vencida() is False
    assert Servico.objects.filter(nome="Criado por visitante").exists()


def test_depois_do_prazo_a_primeira_visita_recria(demo, client):
    client.force_login(Usuario.objects.get(email=EMAIL_DONO))
    Servico.objects.create(nome="Criado por visitante", duracao_min=10, preco=1)
    _envelhecer(7)

    resposta = client.get(reverse("painel"))
    assert resposta.status_code == 302 and resposta.url.startswith(reverse("login"))  # sessão antiga apagada
    assert not Servico.objects.filter(nome="Criado por visitante").exists()
    recriada = Configuracao.carregar().demo_recriada_em
    assert timezone.now() - recriada < timedelta(minutes=1)

    # Visitas seguintes não recriam de novo.
    client.post(reverse("login"), {"username": EMAIL_DONO, "password": SENHA_DEMO})
    assert client.get(reverse("painel")).status_code == 200
    assert Configuracao.carregar().demo_recriada_em == recriada


def test_login_depois_do_prazo_entra_nos_dados_novos(demo, client):
    _envelhecer(7)
    resposta = client.post(reverse("login"), {"username": EMAIL_FUNCIONARIO, "password": SENHA_DEMO})
    assert resposta.status_code == 302 and resposta.url == reverse("painel")


def test_health_check_nao_recria(demo, client):
    Servico.objects.create(nome="Criado por visitante", duracao_min=10, preco=1)
    _envelhecer(7)
    assert client.get("/saude/").status_code == 200
    assert Servico.objects.filter(nome="Criado por visitante").exists()


def test_fora_da_demo_nunca_recria(client, settings, corte_avulso):
    settings.DEMO_MODE = False
    client.get(reverse("inicio"))
    assert Servico.objects.filter(pk=corte_avulso.pk).exists()


@pytest.fixture
def corte_avulso(db):
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=45)


@pytest.mark.parametrize("rota", ["password_reset", "password_change"])
def test_senha_nao_muda_na_demo(demo, client, rota):
    client.force_login(Usuario.objects.get(email=EMAIL_DONO))
    resposta = client.get(reverse(rota))
    assert resposta.status_code == 403
    assert "Indisponível na demonstração" in resposta.content.decode()


def test_recuperar_senha_funciona_fora_da_demo(client, settings):
    settings.DEMO_MODE = False
    assert client.get(reverse("password_reset")).status_code == 200


def _form_profissional(prof, **mudancas):
    dados = {
        "nome": prof.nome, "ativo": "on", "email_acesso": prof.usuario.email if prof.usuario else "",
        "servicos": [s.pk for s in prof.servicos.all()],
    }
    dados.update(mudancas)
    return {k: v for k, v in dados.items() if v is not None}


@pytest.mark.parametrize(
    "mudanca, erro",
    [
        ({"email_acesso": "outro@exemplo.com"}, "não pode ser trocado"),
        ({"email_acesso": ""}, "não pode ser trocado"),
        ({"ativo": None}, "não pode ser desativado"),
    ],
)
def test_login_demo_protegido_no_cadastro(demo, client, mudanca, erro):
    client.force_login(Usuario.objects.get(email=EMAIL_DONO))
    rafael = Profissional.objects.get(usuario__email=EMAIL_FUNCIONARIO)
    resposta = client.post(reverse("profissional_editar", args=[rafael.pk]), _form_profissional(rafael, **mudanca))
    assert resposta.status_code == 200 and erro in resposta.content.decode()
    funcionario = Usuario.objects.get(email=EMAIL_FUNCIONARIO)
    assert funcionario.is_active and funcionario.profissional == rafael


def test_demo_ainda_permite_editar_o_nome(demo, client):
    client.force_login(Usuario.objects.get(email=EMAIL_DONO))
    rafael = Profissional.objects.get(usuario__email=EMAIL_FUNCIONARIO)
    client.post(reverse("profissional_editar", args=[rafael.pk]), _form_profissional(rafael, nome="Rafael M."))
    rafael.refresh_from_db()
    assert rafael.nome == "Rafael M."


# ---------------------------------------------------------------- produção


def test_limite_de_tentativas_de_login(client, dono, settings):
    from conftest import SENHA

    settings.LIMITE_LOGIN_FALHAS = 3
    for _ in range(3):
        assert client.post(reverse("login"), {"username": dono.email, "password": "errada"}).status_code == 200
    resposta = client.post(reverse("login"), {"username": dono.email, "password": SENHA})
    assert resposta.status_code == 429
    assert "Muitas tentativas" in resposta.content.decode()
    assert "_auth_user_id" not in client.session


def test_login_certo_nao_conta_como_tentativa(client, dono, settings):
    from conftest import SENHA

    settings.LIMITE_LOGIN_FALHAS = 1
    for _ in range(3):
        assert client.post(reverse("login"), {"username": dono.email, "password": SENHA}).status_code == 302
        client.logout()


def test_health_check(client):
    resposta = client.get("/saude/")
    assert resposta.status_code == 200 and resposta.content == b"ok"


# ---------------------------------------------------------------- subida do site (seed_demo --se-vencida)


def test_subida_com_banco_vazio_cria_a_demo(settings):
    settings.DEMO_MODE = True
    saida = io.StringIO()
    call_command("seed_demo", "--se-vencida", stdout=saida)
    assert "Demonstração recriada" in saida.getvalue()
    assert Usuario.objects.filter(email=EMAIL_DONO).exists()
    assert Agendamento.objects.count() > 300


def test_subida_dentro_do_prazo_mantem_os_dados(demo):
    Servico.objects.create(nome="Criado por visitante", duracao_min=10, preco=1)
    cache.clear()  # outro processo: cache vazio, decide pelo banco
    saida = io.StringIO()
    call_command("seed_demo", "--se-vencida", stdout=saida)
    assert "nada a recriar" in saida.getvalue()
    assert Servico.objects.filter(nome="Criado por visitante").exists()


def test_subida_com_demo_vencida_recria(demo):
    Servico.objects.create(nome="Criado por visitante", duracao_min=10, preco=1)
    _envelhecer(7)
    call_command("seed_demo", "--se-vencida", stdout=io.StringIO())
    assert not Servico.objects.filter(nome="Criado por visitante").exists()


def test_sqlite_configurado_para_varios_processos():
    from django.conf import settings as conf

    opcoes = conf.DATABASES["default"]["OPTIONS"]
    assert "journal_mode=WAL" in opcoes["init_command"]
    assert opcoes["transaction_mode"] == "IMMEDIATE"
