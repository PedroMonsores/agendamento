import pytest
from django.contrib.auth.models import Group
from django.core import mail
from django.db import IntegrityError
from django.urls import reverse

from conftest import SENHA
from contas.models import GRUPO_DONO, GRUPO_FUNCIONARIO, Usuario

pytestmark = pytest.mark.django_db


def test_migration_cria_grupos_dono_e_funcionario():
    nomes = set(Group.objects.values_list("name", flat=True))
    assert {GRUPO_DONO, GRUPO_FUNCIONARIO} <= nomes


def test_email_e_normalizado_para_minusculas():
    usuario = Usuario.objects.create_user(email="  Ana@Exemplo.COM ", password=SENHA)
    assert usuario.email == "ana@exemplo.com"


def test_email_unico_sem_diferenciar_caixa():
    Usuario.objects.create_user(email="ana@exemplo.com", password=SENHA)
    with pytest.raises(IntegrityError):
        Usuario.objects.create_user(email="ANA@exemplo.com", password=SENHA)


def test_login_por_email_sem_diferenciar_caixa(client, funcionario):
    resposta = client.post(reverse("login"), {"username": "BARBEIRO@Exemplo.com", "password": SENHA})
    assert resposta.status_code == 302
    assert resposta.url == reverse("painel")


def test_login_com_senha_errada_mostra_erro(client, funcionario):
    resposta = client.post(reverse("login"), {"username": funcionario.email, "password": "errada"})
    assert resposta.status_code == 200
    assert "E-mail ou senha incorretos." in resposta.content.decode()


def test_papeis(dono, funcionario, sem_papel):
    assert dono.e_dono and not dono.e_funcionario and dono.papel == GRUPO_DONO
    assert funcionario.e_funcionario and not funcionario.e_dono and funcionario.papel == GRUPO_FUNCIONARIO
    assert sem_papel.papel is None


def test_superusuario_conta_como_dono():
    admin = Usuario.objects.create_superuser(email="admin@exemplo.com", password=SENHA)
    assert admin.e_dono


def test_usuario_inativo_nao_tem_papel(funcionario):
    funcionario.is_active = False
    funcionario.save()
    funcionario = Usuario.objects.get(pk=funcionario.pk)
    assert funcionario.papel is None


def test_painel_exige_login(client):
    resposta = client.get(reverse("painel"))
    assert resposta.status_code == 302
    assert resposta.url.startswith(reverse("login"))


def test_painel_recusa_usuario_sem_papel(client, sem_papel):
    client.force_login(sem_papel)
    assert client.get(reverse("painel")).status_code == 403


def test_painel_do_funcionario(client, funcionario):
    client.force_login(funcionario)
    resposta = client.get(reverse("painel"))
    assert resposta.status_code == 200
    assert "apenas a sua agenda" in resposta.content.decode()


def test_painel_do_dono(client, dono):
    client.force_login(dono)
    resposta = client.get(reverse("painel"))
    assert resposta.status_code == 200
    assert "todos os profissionais" in resposta.content.decode()


def test_logout_por_post(client, dono):
    client.force_login(dono)
    resposta = client.post(reverse("logout"))
    assert resposta.status_code == 302
    assert client.get(reverse("painel")).status_code == 302


def test_recuperacao_de_senha_envia_email(client, funcionario):
    resposta = client.post(reverse("password_reset"), {"email": funcionario.email})
    assert resposta.status_code == 302
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [funcionario.email]
    assert "/conta/reset/" in mail.outbox[0].body
