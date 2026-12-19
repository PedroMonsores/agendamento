"""
Página pública de agendamento (sem login).

Fluxo: serviço → profissional → dia e horário → dados do cliente → confirmação.
Cada passo é uma URL própria e funciona sem JavaScript.
"""

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .disponibilidade import (
    data_de,
    dias_reservaveis,
    horarios_livres,
    inicio_de,
    profissionais_do_servico,
    profissionais_livres_em,
)
from .forms import DadosClienteForm
from .limites import excedeu_limite
from .models import Agendamento, Configuracao, Servico
from .notificacoes import enviar_cancelamento, enviar_confirmacao
from .reservas import HorarioIndisponivel, cancelar_pelo_cliente, cliente_pode_cancelar, prazo_cancelamento, reservar


def _servico_agendavel(servico_id):
    servico = get_object_or_404(Servico, pk=servico_id, ativo=True)
    profissionais = list(profissionais_do_servico(servico))
    if not profissionais:
        raise Http404("Serviço sem profissional disponível.")
    return servico, profissionais


def _escolha(servico_id, prof_id):
    """Serviço, profissional escolhido (None = qualquer) e candidatos válidos."""
    servico, profissionais = _servico_agendavel(servico_id)
    if prof_id is None:
        return servico, None, profissionais
    escolhido = next((p for p in profissionais if p.pk == prof_id), None)
    if escolhido is None:
        raise Http404("Profissional não atende este serviço.")
    return servico, escolhido, [escolhido]


def _url_horarios(servico, profissional, dia=None):
    if profissional is None:
        url = reverse("agendar_horario_qualquer", args=[servico.pk])
    else:
        url = reverse("agendar_horario", args=[servico.pk, profissional.pk])
    return f"{url}?dia={dia.isoformat()}" if dia else url


def _url_confirmar(servico, profissional):
    if profissional is None:
        return reverse("agendar_confirmar_qualquer", args=[servico.pk])
    return reverse("agendar_confirmar", args=[servico.pk, profissional.pk])


def inicio(request):
    """Passo 1: escolher o serviço."""
    servicos = Servico.objects.filter(ativo=True, profissionais__ativo=True).distinct().order_by("nome")
    return render(request, "publico/servicos.html", {"servicos": servicos, "passo": 1})


def escolher_profissional(request, servico_id):
    """Passo 2: escolher o profissional (ou qualquer um)."""
    servico, profissionais = _servico_agendavel(servico_id)
    contexto = {"servico": servico, "profissionais": profissionais, "passo": 2}
    return render(request, "publico/profissionais.html", contexto)


def escolher_horario(request, servico_id, prof_id=None):
    """Passo 3: escolher o dia e o horário."""
    servico, profissional, candidatos = _escolha(servico_id, prof_id)
    config = Configuracao.carregar()
    dias = dias_reservaveis(config)
    livres = horarios_livres(servico, candidatos, dias, config=config)
    dias_com_horario = [dia for dia in dias if livres[dia]]

    dia = data_de(request.GET.get("dia"))
    if dia not in livres:
        dia = dias_com_horario[0] if dias_com_horario else dias[0]

    periodos = {"Manhã": [], "Tarde": [], "Noite": []}
    for inicio_horario in livres[dia]:
        hora = inicio_horario.hour
        periodo = "Manhã" if hora < 12 else "Tarde" if hora < 18 else "Noite"
        periodos[periodo].append(inicio_horario)

    contexto = {
        "servico": servico,
        "profissional": profissional,
        "dias": [(d, bool(livres[d]), _url_horarios(servico, profissional, d)) for d in dias],
        "dia": dia,
        "periodos": {nome: lista for nome, lista in periodos.items() if lista},
        "tem_horario": bool(dias_com_horario),
        "url_confirmar": _url_confirmar(servico, profissional),
        "passo": 3,
    }
    return render(request, "publico/horarios.html", contexto)


def confirmar(request, servico_id, prof_id=None):
    """Passo 4: dados do cliente e gravação."""
    servico, profissional, candidatos = _escolha(servico_id, prof_id)
    inicio_escolhido = inicio_de(request.POST.get("inicio") or request.GET.get("inicio"))
    if inicio_escolhido is None:
        return redirect(_url_horarios(servico, profissional))

    dia = timezone.localtime(inicio_escolhido).date()
    if not profissionais_livres_em(servico, candidatos, inicio_escolhido):
        messages.error(request, "Esse horário não está mais disponível. Escolha outro.")
        return redirect(_url_horarios(servico, profissional, dia))

    form = DadosClienteForm(request.POST or None)
    if request.method == "POST":
        if excedeu_limite(request, "agendar", settings.LIMITE_AGENDAMENTOS_POR_HORA, 60 * 60):
            return render(request, "publico/limite.html", status=429)
        if form.is_valid():
            try:
                agendamento = reservar(servico, profissional, inicio_escolhido, **form.cleaned_data)
            except HorarioIndisponivel:
                messages.error(request, "Alguém acabou de reservar esse horário. Escolha outro, por favor.")
                return redirect(_url_horarios(servico, profissional, dia))
            enviar_confirmacao(agendamento, request)
            return redirect("agendamento_detalhe", token=agendamento.token_cancelamento)

    contexto = {
        "servico": servico,
        "profissional": profissional,
        "inicio": inicio_escolhido,
        "inicio_valor": timezone.localtime(inicio_escolhido).strftime("%Y-%m-%dT%H:%M"),
        "form": form,
        "voltar": _url_horarios(servico, profissional, dia),
        "passo": 4,
    }
    return render(request, "publico/confirmar.html", contexto)


def agendamento_detalhe(request, token):
    """Passo 5 e link do e-mail: resumo do agendamento e botão para cancelar."""
    agendamento = get_object_or_404(
        Agendamento.objects.select_related("servico", "profissional", "cliente"), token_cancelamento=token
    )
    contexto = {
        "ag": agendamento,
        "pode_cancelar": cliente_pode_cancelar(agendamento),
        "prazo_cancelamento": prazo_cancelamento(agendamento),
        "passo": 5,
    }
    return render(request, "publico/agendamento.html", contexto)


@require_POST
def agendamento_cancelar(request, token):
    agendamento = get_object_or_404(Agendamento.objects.select_related("cliente"), token_cancelamento=token)
    if cancelar_pelo_cliente(agendamento):
        agendamento.refresh_from_db()
        enviar_cancelamento(agendamento, request)
        messages.success(request, "Agendamento cancelado. O horário foi liberado.")
    else:
        messages.error(request, "Este agendamento não pode mais ser cancelado por aqui. Fale com o estabelecimento.")
    return redirect("agendamento_detalhe", token=token)


def privacidade(request):
    return render(request, "publico/privacidade.html")
