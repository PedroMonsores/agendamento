"""Regras de cadastro que vão além de salvar um formulário."""

from dataclasses import dataclass

from django.contrib.auth.models import Group
from django.db import transaction

from contas.models import GRUPO_DONO, GRUPO_FUNCIONARIO, Usuario

from .models import Expediente


@dataclass
class ResultadoProfissional:
    profissional: object
    convidar: Usuario | None = None  # usuário novo que deve receber o convite
    acesso_removido: bool = False
    vinculado: bool = False  # usuário existente ligado ao profissional


def _so_funcionario(usuario):
    """Usuário cujo único papel é ser funcionário (não é dono nem superusuário)."""
    return not usuario.is_superuser and not usuario.groups.filter(name=GRUPO_DONO).exists()


@transaction.atomic
def salvar_profissional(form):
    """Salva o profissional e mantém o login dele coerente.

    - E-mail novo: cria usuário sem senha no grupo Funcionário (recebe convite).
    - E-mail de um usuário sem profissional (ex.: o dono que também atende): vincula.
    - E-mail alterado: atualiza o e-mail do login.
    - E-mail apagado: desvincula; se era só funcionário, desativa o login.
    - Profissional desativado: login de quem é só funcionário fica inativo também.
    """
    anterior = form.instance.usuario if form.instance.pk and form.instance.usuario_id else None
    profissional = form.save()
    email = form.cleaned_data["email_acesso"]
    resultado = ResultadoProfissional(profissional)

    if not email:
        if anterior:
            profissional.usuario = None
            profissional.save(update_fields=["usuario"])
            if _so_funcionario(anterior):
                anterior.is_active = False
                anterior.save(update_fields=["is_active"])
            resultado.acesso_removido = True
        return resultado

    if anterior:
        if anterior.email != email:
            anterior.email = email
            anterior.save(update_fields=["email"])
        usuario = anterior
    elif form.usuario_existente:
        usuario = form.usuario_existente
        resultado.vinculado = True
    else:
        nome, _, sobrenome = profissional.nome.partition(" ")
        usuario = Usuario.objects.create_user(email=email, password=None, first_name=nome, last_name=sobrenome)
        resultado.convidar = usuario

    if _so_funcionario(usuario):
        usuario.groups.add(Group.objects.get(name=GRUPO_FUNCIONARIO))

    if _so_funcionario(usuario) and usuario.is_active != profissional.ativo:
        usuario.is_active = profissional.ativo
        usuario.save(update_fields=["is_active"])

    if profissional.usuario_id != usuario.pk:
        profissional.usuario = usuario
        profissional.save(update_fields=["usuario"])
    return resultado


@transaction.atomic
def salvar_expediente(profissional, formset):
    """Grava os 7 dias: cria ou atualiza os dias trabalhados, apaga os de folga."""
    for dia, form in enumerate(formset.forms):
        dados = form.cleaned_data
        if dados.get("trabalha"):
            Expediente.objects.update_or_create(
                profissional=profissional,
                dia_semana=dia,
                defaults={
                    "inicio": dados["inicio"],
                    "fim": dados["fim"],
                    "intervalo_inicio": dados.get("intervalo_inicio"),
                    "intervalo_fim": dados.get("intervalo_fim"),
                },
            )
        else:
            Expediente.objects.filter(profissional=profissional, dia_semana=dia).delete()
