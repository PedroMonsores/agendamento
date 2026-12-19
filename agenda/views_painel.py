"""
Telas do dia a dia da equipe: painel, atendimento, agendamento manual e bloqueios.

Dono vê e altera tudo; funcionário só a própria agenda (agenda/acesso.py).
Objetos de outro profissional respondem 404, como se não existissem.
"""

from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from contas.permissoes import dono_obrigatorio, equipe_obrigatoria

from .acesso import agendamentos_visiveis, bloqueios_visiveis, profissional_do_usuario, profissionais_visiveis
from .disponibilidade import data_de, janelas_do_expediente
from .forms import AgendamentoManualForm, BloqueioForm, RemarcarForm
from .models import Agendamento, Expediente, Profissional
from .notificacoes import enviar_cancelamento, enviar_confirmacao, enviar_remarcacao
from .painel import montar_grade, resumo_do_dia
from .reservas import (
    HorarioIndisponivel,
    OperacaoInvalida,
    agendar_pela_equipe,
    criar_bloqueio,
    mudar_status,
    remarcar,
    status_possiveis,
)

ROTULO_ACAO = {
    Agendamento.Status.CONCLUIDO: "Concluído",
    Agendamento.Status.FALTA: "Faltou",
    Agendamento.Status.CANCELADO: "Cancelar",
}


def _rotulo_acao(atual, novo):
    if novo == Agendamento.Status.CONFIRMADO:
        return "Confirmar" if atual == Agendamento.Status.PENDENTE else "Desfazer: voltar para confirmado"
    return ROTULO_ACAO[novo]


def url_painel(dia):
    return f"{reverse('painel')}?{urlencode({'dia': dia.isoformat()})}"


def _dentro_do_expediente(agendamento):
    local = timezone.localtime(agendamento.inicio)
    exp = Expediente.objects.filter(profissional=agendamento.profissional, dia_semana=local.weekday()).first()
    if exp is None:
        return False
    tz = timezone.get_current_timezone()
    return any(j.inicio <= agendamento.inicio and agendamento.fim <= j.fim for j in janelas_do_expediente(exp, local.date(), tz))


# Painel


@equipe_obrigatoria
def painel(request):
    usuario = request.user
    hoje = timezone.localdate()
    dia = data_de(request.GET.get("dia")) or hoje
    contexto = {
        "dia": dia,
        "hoje": hoje,
        "anterior": dia - timedelta(days=1),
        "seguinte": dia + timedelta(days=1),
    }

    if usuario.e_dono:
        inicio_dia = datetime.combine(dia, time.min, tzinfo=timezone.get_current_timezone())
        # Ativos, e também inativos que ainda têm agendamento neste dia.
        profissionais = (
            Profissional.objects.filter(
                Q(ativo=True)
                | Q(agendamentos__inicio__gte=inicio_dia, agendamentos__inicio__lt=inicio_dia + timedelta(days=1))
            )
            .distinct()
            .order_by("nome")
        )
    else:
        prof = profissional_do_usuario(usuario)
        if prof is None:
            return render(request, "painel/painel.html", {**contexto, "sem_profissional": True})
        profissionais = [prof]

    grade = montar_grade(dia, profissionais, agendamentos_visiveis(usuario), bloqueios_visiveis(usuario))
    contexto.update({"grade": grade, "resumo": resumo_do_dia(grade)})
    return render(request, "painel/painel.html", contexto)


# Atendimento


@equipe_obrigatoria
def agendamento_equipe(request, pk):
    ag = get_object_or_404(agendamentos_visiveis(request.user).select_related("criado_por"), pk=pk)
    acoes = [(novo, _rotulo_acao(ag.status, novo)) for novo in status_possiveis(ag)]
    contexto = {
        "ag": ag,
        "acoes": acoes,
        "pode_remarcar": request.user.e_dono and ag.status in (Agendamento.Status.PENDENTE, Agendamento.Status.CONFIRMADO),
        "voltar": url_painel(timezone.localtime(ag.inicio).date()),
        "aguardando_inicio": ag.ativo and ag.inicio > timezone.now(),
    }
    return render(request, "painel/agendamento.html", contexto)


@require_POST
@equipe_obrigatoria
def agendamento_status(request, pk):
    ag = get_object_or_404(agendamentos_visiveis(request.user), pk=pk)
    novo = request.POST.get("status")
    if novo not in Agendamento.Status.values:
        messages.error(request, "Status inválido.")
        return redirect("agendamento_equipe", pk=pk)
    try:
        ag = mudar_status(ag, novo)
    except (OperacaoInvalida, HorarioIndisponivel) as erro:
        messages.error(request, str(erro))
        return redirect("agendamento_equipe", pk=pk)

    messages.success(request, f"{ag.cliente.nome}: {ag.get_status_display().lower()}.")
    if ag.status == Agendamento.Status.CANCELADO and ag.inicio > timezone.now():
        if enviar_cancelamento(ag, request):
            messages.info(request, f"O cliente foi avisado por e-mail ({ag.cliente.email}).")
    return redirect("agendamento_equipe", pk=pk)


@dono_obrigatorio
def agendamento_novo(request):
    inicial = {}
    if dia := data_de(request.GET.get("dia")):
        inicial["data"] = dia
    if request.GET.get("profissional", "").isdigit():
        inicial["profissional"] = int(request.GET["profissional"])
    form = AgendamentoManualForm(request.POST or None, initial=inicial)
    conflito = None
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            ag = agendar_pela_equipe(
                d["servico"], d["profissional"], d["inicio"], d["nome"], d["telefone"], d["email"],
                d["observacoes"], usuario=request.user,
            )
        except HorarioIndisponivel as erro:
            conflito = erro
            form.add_error(None, str(erro))
        except OperacaoInvalida as erro:
            form.add_error(None, str(erro))
        else:
            messages.success(request, f"Agendado: {ag.cliente.nome} às {timezone.localtime(ag.inicio):%H:%M} com {ag.profissional.nome}.")
            if not _dentro_do_expediente(ag):
                messages.warning(request, "Atenção: este horário fica fora do expediente do profissional.")
            if enviar_confirmacao(ag, request):
                messages.info(request, f"Confirmação enviada para {ag.cliente.email}.")
            return redirect(url_painel(timezone.localtime(ag.inicio).date()))
    voltar = url_painel(inicial.get("data") or timezone.localdate())
    return render(request, "painel/agendamento_form.html", {"form": form, "conflito": conflito, "voltar": voltar})


@dono_obrigatorio
def agendamento_remarcar(request, pk):
    ag = get_object_or_404(Agendamento.objects.select_related("cliente", "servico", "profissional"), pk=pk)
    form = RemarcarForm(request.POST or None, agendamento=ag)
    conflito = None
    if request.method == "POST" and form.is_valid():
        try:
            ag = remarcar(ag, form.cleaned_data["profissional"], form.cleaned_data["inicio"])
        except HorarioIndisponivel as erro:
            conflito = erro
            form.add_error(None, str(erro))
        except OperacaoInvalida as erro:
            form.add_error(None, str(erro))
        else:
            messages.success(request, f"Remarcado para {timezone.localtime(ag.inicio):%d/%m às %H:%M} com {ag.profissional.nome}.")
            if not _dentro_do_expediente(ag):
                messages.warning(request, "Atenção: o novo horário fica fora do expediente do profissional.")
            if ag.inicio > timezone.now() and enviar_remarcacao(ag, request):
                messages.info(request, f"O cliente foi avisado por e-mail ({ag.cliente.email}).")
            return redirect("agendamento_equipe", pk=ag.pk)
    contexto = {"form": form, "ag": ag, "conflito": conflito}
    return render(request, "painel/remarcar.html", contexto)


# Bloqueios


@equipe_obrigatoria
def bloqueios(request):
    lista = bloqueios_visiveis(request.user).filter(fim__gt=timezone.now()).order_by("inicio")
    contexto = {"bloqueios": lista, "sem_profissional": not profissionais_visiveis(request.user).exists()}
    return render(request, "painel/bloqueios.html", contexto)


@equipe_obrigatoria
def bloqueio_novo(request):
    profissionais = profissionais_visiveis(request.user).filter(ativo=True).order_by("nome")
    if not profissionais.exists():
        messages.error(request, "Seu login não está ligado a um profissional ativo. Fale com o dono.")
        return redirect("bloqueios")
    inicial = {"de": data_de(request.GET.get("dia")) or timezone.localdate()}
    if request.GET.get("profissional", "").isdigit():
        inicial["profissional"] = int(request.GET["profissional"])
    form = BloqueioForm(request.POST or None, profissionais=profissionais, initial=inicial)
    conflito = None
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            bloqueio = criar_bloqueio(d["profissional"], d["inicio"], d["fim"], d["motivo"], usuario=request.user)
        except HorarioIndisponivel as erro:
            conflito = erro
            form.add_error(None, str(erro))
        else:
            messages.success(request, f"Agenda de {bloqueio.profissional.nome} bloqueada.")
            return redirect(url_painel(timezone.localtime(bloqueio.inicio).date()))
    return render(request, "painel/bloqueio_form.html", {"form": form, "conflito": conflito})


@require_POST
@equipe_obrigatoria
def bloqueio_excluir(request, pk):
    bloqueio = get_object_or_404(bloqueios_visiveis(request.user), pk=pk)
    bloqueio.delete()
    messages.success(request, "Bloqueio removido; os horários voltaram a ficar livres.")
    voltar = request.POST.get("voltar", "")
    if url_has_allowed_host_and_scheme(voltar, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(voltar)
    return redirect("bloqueios")
