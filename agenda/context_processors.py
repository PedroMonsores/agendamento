from django.conf import settings
from django.db import DatabaseError

from .models import Configuracao


def estabelecimento(request):
    try:
        nome = Configuracao.objects.values_list("nome", flat=True).filter(pk=1).first()
    except DatabaseError:
        nome = None
    contexto = {
        "nome_estabelecimento": nome or "Agendamento",
        "demo_mode": settings.DEMO_MODE,
    }
    if settings.DEMO_MODE:
        from .demo import proximo_reset

        try:
            contexto["proximo_reset"] = proximo_reset()
        except DatabaseError:
            contexto["proximo_reset"] = None
    return contexto
