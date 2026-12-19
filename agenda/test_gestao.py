from datetime import time
from decimal import Decimal

import pytest
from django.core import mail
from django.urls import reverse

from agenda.models import Configuracao, Expediente, Profissional, Servico
from conftest import SENHA
from contas.models import GRUPO_FUNCIONARIO, Usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def logado_dono(client, dono):
    client.force_login(dono)
    return client


@pytest.fixture
def corte():
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=Decimal("45.00"))


@pytest.fixture
def barba():
    return Servico.objects.create(nome="Barba", duracao_min=20, preco=Decimal("30.00"))


def dados_expediente(dias):
    """dias: {indice: (inicio, fim, int_ini, int_fim)}; os demais dias ficam de folga."""
    dados = {"dia-TOTAL_FORMS": "7", "dia-INITIAL_FORMS": "7", "dia-MIN_NUM_FORMS": "7", "dia-MAX_NUM_FORMS": "7"}
    for i in range(7):
        if i in dias:
            ini, fim, ii, if_ = dias[i]
            dados.update({
                f"dia-{i}-trabalha": "on", f"dia-{i}-inicio": ini, f"dia-{i}-fim": fim,
                f"dia-{i}-intervalo_inicio": ii, f"dia-{i}-intervalo_fim": if_,
            })
    return dados


# Acesso


ROTAS_DONO = [
    ("servicos", {}),
    ("servico_novo", {}),
    ("profissionais", {}),
    ("profissional_novo", {}),
    ("configuracao", {}),
]


@pytest.mark.parametrize("rota,kwargs", ROTAS_DONO)
def test_funcionario_nao_acessa_gestao(client, funcionario, rota, kwargs):
    client.force_login(funcionario)
    assert client.get(reverse(rota, kwargs=kwargs)).status_code == 403


@pytest.mark.parametrize("rota,kwargs", ROTAS_DONO)
def test_anonimo_vai_para_login(client, rota, kwargs):
    resposta = client.get(reverse(rota, kwargs=kwargs))
    assert resposta.status_code == 302
    assert resposta.url.startswith(reverse("login"))


@pytest.mark.parametrize("rota,kwargs", ROTAS_DONO)
def test_dono_acessa_gestao(logado_dono, rota, kwargs):
    assert logado_dono.get(reverse(rota, kwargs=kwargs)).status_code == 200


def test_funcionario_nao_edita_profissional_nem_expediente(client, funcionario):
    prof = Profissional.objects.create(nome="Ana")
    client.force_login(funcionario)
    assert client.get(reverse("profissional_editar", args=[prof.pk])).status_code == 403
    assert client.post(reverse("profissional_expediente", args=[prof.pk]), dados_expediente({})).status_code == 403


def test_menu_de_gestao_so_aparece_para_dono(client, dono, funcionario):
    client.force_login(funcionario)
    assert reverse("servicos") not in client.get(reverse("painel")).content.decode()
    client.force_login(dono)
    assert reverse("servicos") in client.get(reverse("painel")).content.decode()


# Serviços


def test_cria_servico_com_preco_em_formato_brasileiro(logado_dono):
    resposta = logado_dono.post(reverse("servico_novo"), {
        "nome": "Corte + barba", "descricao": "", "duracao_min": "50", "preco": "70,50", "ativo": "on",
    })
    assert resposta.status_code == 302
    servico = Servico.objects.get(nome="Corte + barba")
    assert servico.preco == Decimal("70.50")
    assert servico.duracao_min == 50


@pytest.mark.parametrize("duracao,preco", [("0", "10"), ("30", "-1"), ("", "10")])
def test_servico_invalido_nao_salva(logado_dono, duracao, preco):
    resposta = logado_dono.post(reverse("servico_novo"), {"nome": "X", "duracao_min": duracao, "preco": preco})
    assert resposta.status_code == 200
    assert not Servico.objects.filter(nome="X").exists()


def test_edita_servico(logado_dono, corte):
    logado_dono.post(reverse("servico_editar", args=[corte.pk]), {
        "nome": "Corte masculino", "duracao_min": "40", "preco": "50", "ativo": "on",
    })
    corte.refresh_from_db()
    assert corte.nome == "Corte masculino" and corte.duracao_min == 40


def test_alternar_servico_exige_post(logado_dono, corte):
    assert logado_dono.get(reverse("servico_alternar", args=[corte.pk])).status_code == 405
    logado_dono.post(reverse("servico_alternar", args=[corte.pk]))
    corte.refresh_from_db()
    assert not corte.ativo


# Profissionais


def test_cria_profissional_sem_acesso(logado_dono, corte):
    resposta = logado_dono.post(reverse("profissional_novo"), {"nome": "Ana", "servicos": [corte.pk], "ativo": "on"})
    prof = Profissional.objects.get(nome="Ana")
    assert resposta.url == reverse("profissional_expediente", args=[prof.pk])
    assert prof.usuario is None
    assert list(prof.servicos.all()) == [corte]
    assert mail.outbox == []


def test_cria_profissional_com_acesso_envia_convite(logado_dono, corte):
    logado_dono.post(reverse("profissional_novo"), {
        "nome": "Bruno Lima", "servicos": [corte.pk], "ativo": "on", "email_acesso": "Bruno@Exemplo.com",
    })
    prof = Profissional.objects.get(nome="Bruno Lima")
    usuario = prof.usuario
    assert usuario.email == "bruno@exemplo.com"
    assert usuario.first_name == "Bruno" and usuario.last_name == "Lima"
    assert not usuario.has_usable_password()
    assert usuario.groups.filter(name=GRUPO_FUNCIONARIO).exists()
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["bruno@exemplo.com"]
    assert "/conta/reset/" in mail.outbox[0].body


def test_convite_permite_criar_senha_e_entrar(client, logado_dono, corte):
    logado_dono.post(reverse("profissional_novo"), {"nome": "Caio", "ativo": "on", "email_acesso": "caio@exemplo.com"})
    link = next(linha for linha in mail.outbox[0].body.splitlines() if "/conta/reset/" in linha)
    caminho = link.split("://", 1)[1].split("/", 1)[1]
    logado_dono.logout()

    resposta = client.get("/" + caminho, follow=True)
    url_form = resposta.redirect_chain[-1][0]
    client.post(url_form, {"new_password1": SENHA, "new_password2": SENHA})

    resposta = client.post(reverse("login"), {"username": "caio@exemplo.com", "password": SENHA})
    assert resposta.status_code == 302
    assert client.get(reverse("painel")).status_code == 200


def test_recuperar_senha_funciona_para_convidado_sem_senha(client, logado_dono):
    logado_dono.post(reverse("profissional_novo"), {"nome": "Duda", "ativo": "on", "email_acesso": "duda@exemplo.com"})
    mail.outbox.clear()
    client.post(reverse("password_reset"), {"email": "duda@exemplo.com"})
    assert len(mail.outbox) == 1


def test_email_de_outro_profissional_e_recusado(logado_dono):
    usuario = Usuario.objects.create_user(email="ana@exemplo.com", password=SENHA)
    Profissional.objects.create(nome="Ana", usuario=usuario)
    resposta = logado_dono.post(reverse("profissional_novo"), {"nome": "Outra", "ativo": "on", "email_acesso": "ANA@exemplo.com"})
    assert resposta.status_code == 200
    assert "já é o acesso de Ana" in resposta.content.decode()
    assert not Profissional.objects.filter(nome="Outra").exists()


def test_dono_que_tambem_atende_e_vinculado(logado_dono, dono):
    logado_dono.post(reverse("profissional_novo"), {"nome": "Dona", "ativo": "on", "email_acesso": dono.email})
    prof = Profissional.objects.get(nome="Dona")
    assert prof.usuario == dono
    dono = Usuario.objects.get(pk=dono.pk)
    assert dono.e_dono
    assert not dono.groups.filter(name=GRUPO_FUNCIONARIO).exists()
    assert mail.outbox == []


def test_desativar_profissional_desativa_login_do_funcionario(logado_dono, funcionario):
    prof = Profissional.objects.create(nome="Beto", usuario=funcionario)
    logado_dono.post(reverse("profissional_editar", args=[prof.pk]), {"nome": "Beto", "email_acesso": funcionario.email})
    funcionario.refresh_from_db()
    assert not funcionario.is_active


def test_desativar_profissional_nao_desativa_dono(logado_dono, dono):
    prof = Profissional.objects.create(nome="Dona", usuario=dono)
    logado_dono.post(reverse("profissional_editar", args=[prof.pk]), {"nome": "Dona", "email_acesso": dono.email})
    dono.refresh_from_db()
    assert dono.is_active


def test_apagar_email_remove_acesso(logado_dono, funcionario):
    prof = Profissional.objects.create(nome="Beto", usuario=funcionario)
    logado_dono.post(reverse("profissional_editar", args=[prof.pk]), {"nome": "Beto", "ativo": "on", "email_acesso": ""})
    prof.refresh_from_db()
    funcionario.refresh_from_db()
    assert prof.usuario is None
    assert not funcionario.is_active


def test_trocar_email_atualiza_login(logado_dono, funcionario):
    prof = Profissional.objects.create(nome="Beto", usuario=funcionario)
    logado_dono.post(reverse("profissional_editar", args=[prof.pk]), {"nome": "Beto", "ativo": "on", "email_acesso": "novo@exemplo.com"})
    funcionario.refresh_from_db()
    assert funcionario.email == "novo@exemplo.com"


def test_servico_inativo_nao_aparece_para_novo_profissional(logado_dono, corte, barba):
    barba.ativo = False
    barba.save()
    html = logado_dono.get(reverse("profissional_novo")).content.decode()
    assert "Corte" in html and "Barba" not in html


def test_reenviar_convite(logado_dono, funcionario):
    prof = Profissional.objects.create(nome="Beto", usuario=funcionario)
    logado_dono.post(reverse("profissional_convite", args=[prof.pk]))
    assert len(mail.outbox) == 1


# Expediente


def test_salva_expediente_e_apaga_dias_de_folga(logado_dono):
    prof = Profissional.objects.create(nome="Ana")
    Expediente.objects.create(profissional=prof, dia_semana=6, inicio=time(9), fim=time(12))  # domingo antigo
    resposta = logado_dono.post(reverse("profissional_expediente", args=[prof.pk]), dados_expediente({
        0: ("09:00", "18:00", "12:00", "13:00"),
        5: ("08:00", "14:00", "", ""),
    }))
    assert resposta.status_code == 302
    dias = {e.dia_semana: e for e in prof.expedientes.all()}
    assert set(dias) == {0, 5}
    assert dias[0].intervalo_inicio == time(12)
    assert dias[5].intervalo_inicio is None


@pytest.mark.parametrize("dia", [
    ("18:00", "09:00", "", ""),       # fim antes do início
    ("09:00", "18:00", "12:00", ""),  # intervalo incompleto
    ("09:00", "18:00", "17:30", "18:30"),  # intervalo fora do expediente
    ("", "18:00", "", ""),            # sem início
])
def test_expediente_invalido_nao_salva_nada(logado_dono, dia):
    prof = Profissional.objects.create(nome="Ana")
    resposta = logado_dono.post(reverse("profissional_expediente", args=[prof.pk]), dados_expediente({
        0: ("09:00", "18:00", "", ""), 1: dia,
    }))
    assert resposta.status_code == 200
    assert not prof.expedientes.exists()


def test_formulario_de_expediente_vem_preenchido(logado_dono):
    prof = Profissional.objects.create(nome="Ana")
    Expediente.objects.create(profissional=prof, dia_semana=2, inicio=time(10), fim=time(19))
    html = logado_dono.get(reverse("profissional_expediente", args=[prof.pk])).content.decode()
    assert 'value="10:00"' in html and 'value="19:00"' in html


# Configuração


def test_salva_configuracao(logado_dono):
    resposta = logado_dono.post(reverse("configuracao"), {
        "nome": "Barbearia do Zé", "intervalo_grade_min": "30", "antecedencia_min_horas": "2",
        "janela_max_dias": "15", "cancelamento_limite_horas": "3",
    })
    assert resposta.status_code == 302
    config = Configuracao.carregar()
    assert config.nome == "Barbearia do Zé" and config.intervalo_grade_min == 30
    assert "Barbearia do Zé" in logado_dono.get(reverse("painel")).content.decode()


def test_configuracao_recusa_grade_fora_das_opcoes(logado_dono):
    resposta = logado_dono.post(reverse("configuracao"), {
        "nome": "X", "intervalo_grade_min": "7", "antecedencia_min_horas": "1",
        "janela_max_dias": "30", "cancelamento_limite_horas": "2",
    })
    assert resposta.status_code == 200
    assert Configuracao.carregar().intervalo_grade_min == 15
