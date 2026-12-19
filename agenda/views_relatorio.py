"""Relatório mensal (dono: estabelecimento inteiro; funcionário: só o próprio) e exportação CSV."""

import csv

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from contas.permissoes import dono_obrigatorio, equipe_obrigatoria

from .acesso import agendamentos_visiveis, profissional_do_usuario
from .models import Agendamento
from .relatorio import Mes, gerar, grafico_por_dia, linhas_csv

# Planilhas abrem texto que começa com estes caracteres como fórmula.
INICIO_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _celula_segura(valor):
    valor = str(valor)
    return f"'{valor}" if valor.startswith(INICIO_DE_FORMULA) else valor


@equipe_obrigatoria
def relatorio(request):
    hoje = timezone.localdate()
    atual = Mes(hoje.year, hoje.month)
    mes = Mes.de_texto(request.GET.get("mes"), padrao=atual)
    contexto = {"mes": mes, "anterior": mes.anterior(), "seguinte": mes.seguinte(), "atual": atual}

    if not request.user.e_dono and profissional_do_usuario(request.user) is None:
        return render(request, "relatorio/relatorio.html", {**contexto, "sem_profissional": True})

    rel = gerar(mes, agendamentos_visiveis(request.user))
    contexto.update({
        "rel": rel,
        "grafico": grafico_por_dia(rel.por_dia),
        "mostrar_profissionais": request.user.e_dono,
        "mes_futuro": mes.primeiro_dia > hoje,
    })
    return render(request, "relatorio/relatorio.html", contexto)


@dono_obrigatorio
def relatorio_csv(request):
    hoje = timezone.localdate()
    mes = Mes.de_texto(request.GET.get("mes"), padrao=Mes(hoje.year, hoje.month))
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="agendamentos-{mes.texto}.csv"'
    resposta.write("\ufeff")  # BOM: o Excel em português abre acentos corretamente
    escritor = csv.writer(resposta, delimiter=";")
    for linha in linhas_csv(mes, Agendamento.objects.all()):
        escritor.writerow([_celula_segura(c) for c in linha])
    return resposta
