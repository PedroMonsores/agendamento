from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from contas.forms import enviar_convite
from contas.permissoes import dono_obrigatorio, equipe_obrigatoria

from .cadastros import salvar_expediente, salvar_profissional
from .forms import ConfiguracaoForm, ExpedienteFormSet, ProfissionalForm, ServicoForm, expediente_inicial
from .models import Configuracao, DiaSemana, Profissional, Servico


def inicio(request):
    # Fase 3 troca isto pela página pública de agendamento.
    if request.user.is_authenticated:
        return redirect("painel")
    return redirect("login")


@equipe_obrigatoria
def painel(request):
    """Painel provisório. O painel do dia completo chega na fase 4."""
    return render(request, "agenda/painel.html", {"hoje": timezone.localdate()})


# Serviços


@dono_obrigatorio
def servicos(request):
    lista = Servico.objects.all().order_by("-ativo", "nome")
    return render(request, "gestao/servicos.html", {"servicos": lista})


@dono_obrigatorio
def servico_form(request, pk=None):
    servico = get_object_or_404(Servico, pk=pk) if pk else None
    form = ServicoForm(request.POST or None, instance=servico)
    if request.method == "POST" and form.is_valid():
        servico = form.save()
        messages.success(request, f"Serviço “{servico.nome}” salvo.")
        return redirect("servicos")
    titulo = f"Editar serviço: {servico.nome}" if servico else "Novo serviço"
    return render(request, "gestao/form.html", {"form": form, "titulo": titulo, "voltar": "servicos"})


@require_POST
@dono_obrigatorio
def servico_alternar(request, pk):
    servico = get_object_or_404(Servico, pk=pk)
    servico.ativo = not servico.ativo
    servico.save(update_fields=["ativo"])
    estado = "ativado" if servico.ativo else "desativado"
    messages.success(request, f"Serviço “{servico.nome}” {estado}.")
    return redirect("servicos")


# Profissionais


@dono_obrigatorio
def profissionais(request):
    lista = (
        Profissional.objects.select_related("usuario")
        .prefetch_related("servicos", "expedientes")
        .order_by("-ativo", "nome")
    )
    return render(request, "gestao/profissionais.html", {"profissionais": lista, "dias": DiaSemana})


@dono_obrigatorio
def profissional_form(request, pk=None):
    profissional = get_object_or_404(Profissional.objects.select_related("usuario"), pk=pk) if pk else None
    form = ProfissionalForm(request.POST or None, instance=profissional)
    if request.method == "POST" and form.is_valid():
        novo = profissional is None
        resultado = salvar_profissional(form)
        prof = resultado.profissional
        messages.success(request, f"Profissional “{prof.nome}” salvo.")
        if resultado.convidar:
            nome = Configuracao.carregar().nome
            if enviar_convite(resultado.convidar, request, nome):
                messages.info(request, f"Convite enviado para {resultado.convidar.email}.")
        if resultado.vinculado:
            messages.info(request, f"Acesso ligado ao usuário {prof.usuario.email}.")
        if resultado.acesso_removido:
            messages.info(request, "O acesso deste profissional foi removido.")
        if novo:
            messages.info(request, "Agora defina os dias e horários de trabalho.")
            return redirect("profissional_expediente", pk=prof.pk)
        return redirect("profissionais")
    contexto = {"form": form, "profissional": profissional}
    return render(request, "gestao/profissional_form.html", contexto)


@require_POST
@dono_obrigatorio
def profissional_convite(request, pk):
    profissional = get_object_or_404(Profissional.objects.select_related("usuario"), pk=pk)
    usuario = profissional.usuario
    if not usuario or not usuario.is_active:
        messages.error(request, "Este profissional não tem acesso ativo.")
    elif enviar_convite(usuario, request, Configuracao.carregar().nome):
        messages.success(request, f"Link para criar senha enviado para {usuario.email}.")
    return redirect("profissional_editar", pk=pk)


@dono_obrigatorio
def profissional_expediente(request, pk):
    profissional = get_object_or_404(Profissional, pk=pk)
    formset = ExpedienteFormSet(request.POST or None, initial=expediente_inicial(profissional), prefix="dia")
    if request.method == "POST" and formset.is_valid():
        salvar_expediente(profissional, formset)
        messages.success(request, f"Expediente de {profissional.nome} salvo.")
        return redirect("profissionais")
    return render(request, "gestao/expediente.html", {"profissional": profissional, "formset": formset})


# Configuração


@dono_obrigatorio
def configuracao(request):
    form = ConfiguracaoForm(request.POST or None, instance=Configuracao.carregar())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Configuração salva.")
        return redirect("configuracao")
    return render(request, "gestao/form.html", {"form": form, "titulo": "Configuração do estabelecimento"})
