"""
O que cada usuário da equipe pode ver e alterar.

Toda consulta do painel parte destas funções: o dono vê tudo; o funcionário,
só o que é do profissional ligado ao login dele. Um objeto de outro
profissional nem chega a ser carregado (a view responde 404).
"""

from .models import Agendamento, Bloqueio, Profissional


def profissional_do_usuario(usuario):
    """Profissional ligado ao login, ou None."""
    try:
        return usuario.profissional
    except Profissional.DoesNotExist:
        return None


def profissionais_visiveis(usuario):
    if usuario.e_dono:
        return Profissional.objects.all()
    return Profissional.objects.filter(usuario=usuario, usuario__isnull=False)


def agendamentos_visiveis(usuario):
    qs = Agendamento.objects.select_related("cliente", "servico", "profissional")
    if usuario.e_dono:
        return qs
    return qs.filter(profissional__usuario=usuario, profissional__usuario__isnull=False)


def bloqueios_visiveis(usuario):
    qs = Bloqueio.objects.select_related("profissional")
    if usuario.e_dono:
        return qs
    return qs.filter(profissional__usuario=usuario, profissional__usuario__isnull=False)
