"""Relatório mensal e exportação CSV (fase 5)."""

import csv
import io
import random
from datetime import datetime
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from agenda.models import Agendamento, Cliente, Profissional, Servico
from agenda.relatorio import Mes, gerar, grafico_por_dia

pytestmark = pytest.mark.django_db

S = Agendamento.Status
DEZ = Mes(2026, 12)


def em(ano, mes, dia, hora=10, minuto=0):
    return datetime(ano, mes, dia, hora, minuto, tzinfo=timezone.get_current_timezone())


@pytest.fixture
def corte(db):
    return Servico.objects.create(nome="Corte", duracao_min=30, preco=Decimal("45.00"))


@pytest.fixture
def barba(db):
    return Servico.objects.create(nome="Barba", duracao_min=20, preco=Decimal("30.00"))


@pytest.fixture
def beto(corte, barba, funcionario):
    prof = Profissional.objects.create(nome="Beto", usuario=funcionario)
    prof.servicos.add(corte, barba)
    return prof


@pytest.fixture
def ana(corte, barba):
    prof = Profissional.objects.create(nome="Ana")
    prof.servicos.add(corte, barba)
    return prof


def _ag(prof, servico, inicio, status=S.CONCLUIDO, nome="Carla"):
    cliente = Cliente.objects.create(nome=nome, telefone="21999990000", email="carla@exemplo.com")
    return Agendamento.objects.create(cliente=cliente, profissional=prof, servico=servico, inicio=inicio, status=status)


DEPOIS = em(2027, 1, 15)  # "agora" no futuro: nada de dezembro está por vir


# ---------------------------------------------------------------- mês


def test_mes_de_texto_e_navegacao():
    assert Mes.de_texto("2026-12") == Mes(2026, 12)
    padrao = Mes(2026, 1)
    for invalido in ["", "2026-13", "abc", "1999-01", None]:
        assert Mes.de_texto(invalido, padrao=padrao) == padrao
    assert Mes(2026, 12).seguinte() == Mes(2027, 1)
    assert Mes(2027, 1).anterior() == Mes(2026, 12)
    assert Mes(2028, 2).dias == 29
    assert Mes(2026, 12).nome == "dezembro de 2026"
    inicio, fim = Mes(2026, 12).limites()
    assert (inicio, fim) == (em(2026, 12, 1, 0), em(2027, 1, 1, 0))


# ---------------------------------------------------------------- regras


def test_faturamento_so_conta_concluidos(corte, barba, ana):
    _ag(ana, corte, em(2026, 12, 3, 9))
    _ag(ana, barba, em(2026, 12, 3, 10))
    _ag(ana, corte, em(2026, 12, 4, 9), status=S.FALTA)
    _ag(ana, corte, em(2026, 12, 4, 10), status=S.CANCELADO)
    _ag(ana, corte, em(2026, 12, 5, 9), status=S.CONFIRMADO)  # passou sem baixa
    rel = gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS)
    assert rel.total.concluidos == 2
    assert rel.total.faturamento == Decimal("75.00")
    assert rel.total.faltas == 1 and rel.total.cancelados == 1
    assert rel.total.ticket_medio == Decimal("37.50")
    assert rel.taxa_falta == pytest.approx(1 / 3)
    assert rel.sem_baixa == 1 and rel.a_realizar == 0


def test_virada_do_mes_usa_o_fuso_do_estabelecimento(corte, ana):
    _ag(ana, corte, em(2026, 11, 30, 23, 30))  # 30/11 23:30 em SP = 01/12 em UTC
    _ag(ana, corte, em(2026, 12, 31, 23, 30))  # 31/12 23:30 em SP = 01/01 em UTC
    _ag(ana, corte, em(2027, 1, 1, 0, 15))
    rel = gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS)
    assert rel.total.concluidos == 1
    ultimo = rel.por_dia[-1]
    assert (ultimo.dia.day, ultimo.concluidos) == (31, 1)
    assert sum(d.concluidos for d in rel.por_dia) == 1


def test_mudar_o_preco_nao_altera_meses_passados(corte, ana):
    _ag(ana, corte, em(2026, 12, 10))
    antes = gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS).total.faturamento
    corte.preco = Decimal("99.00")
    corte.save()
    _ag(ana, corte, em(2027, 1, 10))
    assert gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS).total.faturamento == antes == Decimal("45.00")
    assert gerar(Mes(2027, 1), Agendamento.objects.all(), agora=DEPOIS).total.faturamento == Decimal("99.00")


def test_relatorio_bate_com_a_soma_manual(corte, barba, ana, beto):
    sorteio = random.Random(42)
    criados = []
    for _ in range(120):
        dia = sorteio.randint(1, 31)
        ag = _ag(
            sorteio.choice([ana, beto]), sorteio.choice([corte, barba]), em(2026, 12, dia, sorteio.randint(8, 19)),
            status=sorteio.choice([S.CONCLUIDO, S.CONCLUIDO, S.CONCLUIDO, S.FALTA, S.CANCELADO, S.CONFIRMADO]),
        )
        criados.append(ag)
    concluidos = [a for a in criados if a.status == S.CONCLUIDO]
    rel = gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS)

    assert rel.total.faturamento == sum(a.preco for a in concluidos)
    assert rel.total.concluidos == len(concluidos)
    for linha in rel.por_profissional:
        assert linha.faturamento == sum(a.preco for a in concluidos if a.profissional.nome == linha.nome)
    for linha in rel.por_servico:
        assert linha.faturamento == sum(a.preco for a in concluidos if a.servico.nome == linha.nome)
    assert sum(d.faturamento for d in rel.por_dia) == rel.total.faturamento
    assert sum(l.participacao for l in rel.por_profissional) == pytest.approx(1)


def test_linhas_ordenadas_por_faturamento(corte, barba, ana, beto):
    _ag(ana, corte, em(2026, 12, 1))
    _ag(beto, corte, em(2026, 12, 1))
    _ag(beto, barba, em(2026, 12, 2))
    rel = gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS)
    assert [l.nome for l in rel.por_profissional] == ["Beto", "Ana"]
    assert rel.por_profissional[0].participacao == pytest.approx(75 / 120)
    assert [l.nome for l in rel.por_servico] == ["Corte", "Barba"]


def test_comparacao_com_o_mes_anterior(corte, ana):
    _ag(ana, corte, em(2026, 11, 10))
    _ag(ana, corte, em(2026, 11, 11))
    _ag(ana, corte, em(2026, 12, 10))
    rel = gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS)
    assert rel.faturamento_anterior == Decimal("90.00")
    assert rel.variacao == pytest.approx(-0.5)
    assert gerar(Mes(2026, 11), Agendamento.objects.all(), agora=DEPOIS).variacao is None


def test_agendamentos_por_vir_no_mes(corte, ana):
    _ag(ana, corte, em(2026, 12, 20), status=S.CONFIRMADO)
    _ag(ana, corte, em(2026, 12, 5), status=S.CONFIRMADO)
    rel = gerar(DEZ, Agendamento.objects.all(), agora=em(2026, 12, 10))
    assert (rel.a_realizar, rel.a_realizar_valor, rel.sem_baixa) == (1, Decimal("45.00"), 1)
    assert rel.total.faturamento == 0


# ---------------------------------------------------------------- gráfico


def test_grafico_destaca_o_maior_dia_e_usa_ponto_decimal(corte, barba, ana):
    _ag(ana, corte, em(2026, 12, 3))
    _ag(ana, corte, em(2026, 12, 7))
    _ag(ana, barba, em(2026, 12, 7, 11))
    g = grafico_por_dia(gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS).por_dia)
    assert len(g["colunas"]) == 31
    destaques = [c for c in g["colunas"] if c.get("destaque")]
    assert len(destaques) == 1 and destaques[0]["dia"].dia.day == 7
    assert all("." in c["faixa_x"] and "," not in c["faixa_x"] for c in g["colunas"])
    assert all("," not in m["y"] for m in g["marcas"])
    assert [m["texto"] for m in g["marcas"]][:2] == ["R$ 0", "R$ 20"]


def test_grafico_vazio():
    g = grafico_por_dia(gerar(DEZ, Agendamento.objects.none(), agora=DEPOIS).por_dia)
    assert g["vazio"] is True


# ---------------------------------------------------------------- telas e permissões


def _mes_atual():
    hoje = timezone.localdate()
    return Mes(hoje.year, hoje.month)


def test_dono_ve_o_estabelecimento_inteiro(client, dono, corte, ana, beto):
    _ag(ana, corte, em(2026, 12, 3))
    _ag(beto, corte, em(2026, 12, 4))
    client.force_login(dono)
    html = client.get(reverse("relatorio"), {"mes": "2026-12"}).content.decode()
    assert "Estabelecimento inteiro" in html
    assert "Por profissional" in html and ">Ana<" in html and ">Beto<" in html
    assert "R$ 90,00" in html
    assert reverse("relatorio_csv") in html


def test_funcionario_ve_so_o_proprio_relatorio(client, funcionario, corte, ana, beto):
    _ag(ana, corte, em(2026, 12, 3))
    _ag(ana, corte, em(2026, 12, 3, 11))
    _ag(beto, corte, em(2026, 12, 4))
    client.force_login(funcionario)
    html = client.get(reverse("relatorio"), {"mes": "2026-12"}).content.decode()
    assert "Somente os seus atendimentos" in html
    assert "R$ 45,00" in html and "R$ 135,00" not in html and "R$ 90,00" not in html
    assert "Por profissional" not in html and ">Ana<" not in html
    assert reverse("relatorio_csv") not in html


def test_funcionario_sem_profissional(client, funcionario):
    client.force_login(funcionario)
    assert "não está ligado a um profissional" in client.get(reverse("relatorio")).content.decode()


def test_relatorio_exige_login(client):
    for url in [reverse("relatorio"), reverse("relatorio_csv")]:
        resposta = client.get(url)
        assert resposta.status_code == 302 and resposta.url.startswith(reverse("login"))


def test_mes_invalido_mostra_o_mes_atual(client, dono):
    client.force_login(dono)
    resposta = client.get(reverse("relatorio"), {"mes": "2026-99"})
    assert resposta.status_code == 200
    assert _mes_atual().nome in resposta.content.decode()


def test_mes_sem_atendimentos(client, dono):
    client.force_login(dono)
    html = client.get(reverse("relatorio"), {"mes": "2026-12"}).content.decode()
    assert "Nenhum atendimento concluído" in html


# ---------------------------------------------------------------- CSV


def test_csv_do_mes(client, dono, corte, ana):
    _ag(ana, corte, em(2026, 12, 3, 9, 30), nome="Carla Souza")
    _ag(ana, corte, em(2026, 12, 4), status=S.FALTA, nome="=HIPERLINK(\"http://x\")")
    _ag(ana, corte, em(2027, 1, 2), nome="Fora do mês")
    client.force_login(dono)
    resposta = client.get(reverse("relatorio_csv"), {"mes": "2026-12"})
    assert resposta["Content-Type"].startswith("text/csv")
    assert 'filename="agendamentos-2026-12.csv"' in resposta["Content-Disposition"]
    texto = resposta.content.decode("utf-8")
    assert texto.startswith("\ufeff")
    linhas = list(csv.reader(io.StringIO(texto.lstrip("\ufeff")), delimiter=";"))
    assert linhas[0][0] == "Data" and len(linhas) == 3
    assert linhas[1][:6] == ["03/12/2026", "09:30", "10:00", "Ana", "Corte", "Carla Souza"]
    assert linhas[1][8:] == ["45,00", "Sim"]
    assert linhas[2][5].startswith("'=")  # não vira fórmula na planilha
    assert linhas[2][9] == "Não"
    assert "21999990000" not in texto and "carla@exemplo.com" not in texto


def test_csv_so_para_o_dono(client, funcionario, beto):
    client.force_login(funcionario)
    assert client.get(reverse("relatorio_csv")).status_code == 403


def test_eixo_do_grafico_contem_o_maior_dia_com_folga(corte, ana):
    for i in range(13):  # 13 × 45 = 585 num só dia
        _ag(ana, corte, em(2026, 12, 12, 8 + i // 2, 30 * (i % 2)))
    g = grafico_por_dia(gerar(DEZ, Agendamento.objects.all(), agora=DEPOIS).por_dia)
    topo_area = g["topo"]
    maior = next(c for c in g["colunas"] if c.get("destaque"))
    assert float(maior["rotulo_topo"]) > 0  # o rótulo cabe dentro do SVG
    # o topo da coluna (rótulo + 6) fica abaixo do topo da área do gráfico
    assert float(maior["rotulo_topo"]) + 6 >= topo_area
    assert g["marcas"][-1]["texto"] == "R$ 800"  # passo 200: 585 → teto 600, folga → 800


def test_mes_em_andamento_compara_com_o_mesmo_periodo(corte, ana):
    _ag(ana, corte, em(2026, 11, 5))
    _ag(ana, corte, em(2026, 11, 25))  # depois do dia 10 de novembro: fora da comparação
    _ag(ana, corte, em(2026, 12, 5))
    rel = gerar(DEZ, Agendamento.objects.all(), agora=em(2026, 12, 10, 12))
    assert rel.comparacao_ate_dia == 10
    assert rel.faturamento_anterior == Decimal("45.00")
    assert rel.variacao == pytest.approx(0)


def test_formato_de_moeda():
    from agenda.templatetags.agenda_extras import moeda

    assert moeda(Decimal("6565")) == "R$ 6.565,00"
    assert moeda(Decimal("1234567.8")) == "R$ 1.234.567,80"
    assert moeda(Decimal("45")) == "R$ 45,00"
