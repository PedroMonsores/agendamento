import pytest
from django.contrib.auth.models import Group

from contas.models import GRUPO_DONO, GRUPO_FUNCIONARIO, Usuario

SENHA = "senha-forte-123"


def _criar_usuario(email, grupo=None, **extra):
    usuario = Usuario.objects.create_user(email=email, password=SENHA, **extra)
    if grupo:
        usuario.groups.add(Group.objects.get(name=grupo))
    return usuario


@pytest.fixture
def dono(db):
    return _criar_usuario("dono@exemplo.com", GRUPO_DONO, first_name="Dona")


@pytest.fixture
def funcionario(db):
    return _criar_usuario("barbeiro@exemplo.com", GRUPO_FUNCIONARIO, first_name="Beto")


@pytest.fixture
def sem_papel(db):
    return _criar_usuario("sem-papel@exemplo.com")


@pytest.fixture(autouse=True)
def _cache_limpo():
    # O limite de tentativas usa o cache; cada teste começa do zero.
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()
