from django.shortcuts import redirect, render
from django.utils import timezone

from contas.permissoes import equipe_obrigatoria


def inicio(request):
    # Fase 3 troca isto pela página pública de agendamento.
    if request.user.is_authenticated:
        return redirect("painel")
    return redirect("login")


@equipe_obrigatoria
def painel(request):
    """Painel provisório da fase 1. O painel do dia completo chega na fase 4."""
    return render(request, "agenda/painel.html", {"hoje": timezone.localdate()})
