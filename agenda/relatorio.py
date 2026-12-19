"""
Relatório mensal: atendimentos e faturamento.

Regra (PRD): faturamento é a soma dos preços dos agendamentos *concluídos* no mês.
Faltas e cancelamentos não entram no valor, mas aparecem contados. O preço é o
congelado no agendamento, então mudar o preço de um serviço não altera meses passados.
O mês de um agendamento é o do seu início, no fuso do estabelecimento.
"""

import calendar
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from .models import Agendamento

S = Agendamento.Status
ZERO = Decimal("0.00")


def centavos(valor):
    """Sempre duas casas: o SQLite devolve somas como Decimal('90'), o PostgreSQL como Decimal('90.00')."""
    return Decimal(valor or 0).quantize(Decimal("0.01"))

_SOMA_CONCLUIDOS = Coalesce(
    Sum("preco", filter=Q(status=S.CONCLUIDO)), Value(ZERO), output_field=DecimalField(max_digits=12, decimal_places=2)
)
AGREGADOS = {
    "concluidos": Count("pk", filter=Q(status=S.CONCLUIDO)),
    "faturamento": _SOMA_CONCLUIDOS,
    "faltas": Count("pk", filter=Q(status=S.FALTA)),
    "cancelados": Count("pk", filter=Q(status=S.CANCELADO)),
}

MESES = [
    "", "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


@dataclass(frozen=True)
class Mes:
    ano: int
    mes: int

    @classmethod
    def de_texto(cls, valor, padrao=None):
        """'AAAA-MM' → Mes; padrao (ou o mês atual) se inválido."""
        try:
            ano, mes = (int(p) for p in str(valor).split("-"))
            if 2000 <= ano <= 2100 and 1 <= mes <= 12:
                return cls(ano, mes)
        except (TypeError, ValueError):
            pass
        if padrao is not None:
            return padrao
        hoje = timezone.localdate()
        return cls(hoje.year, hoje.month)

    @property
    def texto(self):
        return f"{self.ano:04d}-{self.mes:02d}"

    @property
    def nome(self):
        return f"{MESES[self.mes]} de {self.ano}"

    @property
    def nome_curto(self):
        return MESES[self.mes]

    @property
    def dias(self):
        return calendar.monthrange(self.ano, self.mes)[1]

    @property
    def primeiro_dia(self):
        return date(self.ano, self.mes, 1)

    def anterior(self):
        return Mes(self.ano - 1, 12) if self.mes == 1 else Mes(self.ano, self.mes - 1)

    def seguinte(self):
        return Mes(self.ano + 1, 1) if self.mes == 12 else Mes(self.ano, self.mes + 1)

    def limites(self):
        """[início, fim) do mês no fuso do estabelecimento."""
        tz = timezone.get_current_timezone()
        seguinte = self.seguinte()
        return (
            datetime.combine(self.primeiro_dia, time.min, tzinfo=tz),
            datetime.combine(seguinte.primeiro_dia, time.min, tzinfo=tz),
        )


@dataclass
class Linha:
    nome: str
    concluidos: int = 0
    faturamento: Decimal = ZERO
    faltas: int = 0
    cancelados: int = 0
    participacao: float = 0.0  # fração do faturamento total (0–1)

    def __post_init__(self):
        self.faturamento = centavos(self.faturamento)

    @property
    def ticket_medio(self):
        return (self.faturamento / self.concluidos).quantize(Decimal("0.01")) if self.concluidos else None


@dataclass
class Dia:
    dia: date
    concluidos: int = 0
    faturamento: Decimal = ZERO


@dataclass
class Relatorio:
    mes: Mes
    total: Linha
    por_profissional: list = field(default_factory=list)
    por_servico: list = field(default_factory=list)
    por_dia: list = field(default_factory=list)
    sem_baixa: int = 0  # já passaram e seguem pendentes/confirmados: não entram no faturamento
    a_realizar: int = 0
    a_realizar_valor: Decimal = ZERO
    faturamento_anterior: Decimal = ZERO
    comparacao_ate_dia: int = None  # mês em andamento: compara com os mesmos dias do mês anterior

    @property
    def taxa_falta(self):
        base = self.total.concluidos + self.total.faltas
        return self.total.faltas / base if base else None

    @property
    def variacao(self):
        """Variação do faturamento contra o mês anterior (fração), ou None sem base."""
        if not self.faturamento_anterior:
            return None
        return float((self.total.faturamento - self.faturamento_anterior) / self.faturamento_anterior)


def _linhas(queryset, campo_nome, total):
    linhas = []
    for row in queryset.values(campo_nome).annotate(**AGREGADOS).order_by("-faturamento", campo_nome):
        linha = Linha(nome=row[campo_nome], **{k: row[k] for k in AGREGADOS})
        linha.participacao = float(linha.faturamento / total) if total else 0.0
        linhas.append(linha)
    return linhas


def gerar(mes, agendamentos, agora=None):
    """
    agendamentos: queryset já filtrado pelo que o usuário pode ver
    (dono: todos; funcionário: só os dele — agenda/acesso.py).
    """
    agora = agora or timezone.now()
    inicio, fim = mes.limites()
    do_mes = agendamentos.filter(inicio__gte=inicio, inicio__lt=fim).order_by()

    total = Linha(nome="Total", **do_mes.aggregate(**AGREGADOS))
    total.participacao = 1.0 if total.faturamento else 0.0

    por_dia = {mes.primeiro_dia + timedelta(days=i): Dia(mes.primeiro_dia + timedelta(days=i)) for i in range(mes.dias)}
    tz = timezone.get_current_timezone()
    for row in (
        do_mes.filter(status=S.CONCLUIDO)
        .annotate(dia=TruncDate("inicio", tzinfo=tz))
        .values("dia")
        .annotate(concluidos=Count("pk"), faturamento=Sum("preco"))
    ):
        por_dia[row["dia"]].concluidos = row["concluidos"]
        por_dia[row["dia"]].faturamento = centavos(row["faturamento"])

    abertos = do_mes.filter(status__in=(S.PENDENTE, S.CONFIRMADO))
    futuros = abertos.filter(inicio__gte=agora).aggregate(
        n=Count("pk"), valor=Coalesce(Sum("preco"), Value(ZERO), output_field=DecimalField(max_digits=12, decimal_places=2))
    )

    # Mês em andamento: compara com o mesmo trecho do mês anterior (dia 1 até o dia de hoje),
    # senão um mês pela metade sempre pareceria pior que o anterior inteiro.
    ini_ant, fim_ant = mes.anterior().limites()
    ate_dia = None
    if inicio <= agora < fim:
        ate_dia = timezone.localtime(agora).day
        fim_ant = min(fim_ant, ini_ant + (agora - inicio))
    anterior = agendamentos.filter(inicio__gte=ini_ant, inicio__lt=fim_ant).order_by().aggregate(v=_SOMA_CONCLUIDOS)["v"]

    return Relatorio(
        mes=mes,
        total=total,
        por_profissional=_linhas(do_mes, "profissional__nome", total.faturamento),
        por_servico=_linhas(do_mes, "servico__nome", total.faturamento),
        por_dia=list(por_dia.values()),
        sem_baixa=abertos.filter(inicio__lt=agora).count(),
        a_realizar=futuros["n"],
        a_realizar_valor=centavos(futuros["valor"]),
        faturamento_anterior=centavos(anterior),
        comparacao_ate_dia=ate_dia,
    )


def linhas_csv(mes, agendamentos):
    """Um agendamento por linha, sem telefone ou e-mail do cliente (LGPD: só o necessário)."""
    inicio, fim = mes.limites()
    qs = (
        agendamentos.filter(inicio__gte=inicio, inicio__lt=fim)
        .select_related("profissional", "servico", "cliente")
        .order_by("inicio", "pk")
    )
    yield ["Data", "Início", "Fim", "Profissional", "Serviço", "Cliente", "Status", "Origem", "Preço (R$)", "Entra no faturamento"]
    for ag in qs:
        local_inicio, local_fim = timezone.localtime(ag.inicio), timezone.localtime(ag.fim)
        yield [
            f"{local_inicio:%d/%m/%Y}",
            f"{local_inicio:%H:%M}",
            f"{local_fim:%H:%M}",
            ag.profissional.nome,
            ag.servico.nome,
            ag.cliente.nome,
            ag.get_status_display(),
            "Página pública" if ag.origem == Agendamento.Origem.CLIENTE else "Equipe",
            f"{ag.preco:.2f}".replace(".", ","),
            "Sim" if ag.status == S.CONCLUIDO else "Não",
        ]


# ---------------------------------------------------------------- gráfico (SVG gerado no servidor)

GRAFICO = {"largura": 720, "altura": 220, "esq": 56, "dir": 8, "topo": 22, "base": 26, "coluna_max": 24, "vao": 2, "raio": 4}


def _passo_redondo(maximo, marcas=4):
    """Passo “redondo” (1, 2, 2,5 ou 5 × 10^k) para cerca de `marcas` linhas de grade."""
    bruto = maximo / marcas
    potencia = Decimal(10) ** (len(str(int(bruto))) - 1) if bruto >= 1 else Decimal(1)
    for fator in (1, 2, Decimal("2.5"), 5, 10):
        if potencia * fator >= bruto:
            return potencia * fator
    return potencia * 10


def _moeda_curta(valor):
    valor = Decimal(valor)
    if valor >= 1000:
        texto = f"{valor / 1000:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"R$ {texto} mil"
    return f"R$ {int(valor)}"


def _coluna(x, y, largura, base, raio):
    """Coluna com topo arredondado e base reta (cresce da linha de base)."""
    altura = base - y
    r = min(raio, altura, largura / 2)
    return (
        f"M{x:.1f},{base:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}"
        f"H{x + largura - r:.1f}Q{x + largura:.1f},{y:.1f} {x + largura:.1f},{y + r:.1f}V{base:.1f}Z"
    )


def _n(valor):
    """Coordenada como texto com ponto decimal (o template localizado usaria vírgula e quebraria o SVG)."""
    return f"{valor:.1f}"


def grafico_por_dia(dias):
    """Colunas do faturamento diário: geometria pronta para o template desenhar."""
    g = GRAFICO
    area_l = g["largura"] - g["esq"] - g["dir"]
    base = g["altura"] - g["base"]
    area_a = base - g["topo"]
    maximo = max((d.faturamento for d in dias), default=ZERO)
    passo = _passo_redondo(maximo) if maximo else Decimal(100)
    if maximo:
        teto = passo * max(1, math.ceil(maximo / passo))
        if maximo / teto > Decimal("0.9"):  # folga para o rótulo do maior dia
            teto += passo
    else:
        teto = passo * 4

    def y_de(valor):
        return base - float(Decimal(valor) / teto) * area_a

    faixa = area_l / len(dias)
    largura = min(g["coluna_max"], faixa - g["vao"])
    colunas = []
    maior = max(dias, key=lambda d: d.faturamento) if maximo else None
    for i, d in enumerate(dias):
        x_faixa = g["esq"] + i * faixa
        coluna = {
            "dia": d,
            "faixa_x": _n(x_faixa),
            "faixa_l": _n(faixa),
            "centro": _n(x_faixa + faixa / 2),
            "rotulo_x": d.dia.day in (1, 5, 10, 15, 20, 25) or i == len(dias) - 1,
        }
        if d.faturamento:
            y = y_de(d.faturamento)
            coluna["caminho"] = _coluna(x_faixa + (faixa - largura) / 2, y, largura, base, g["raio"])
            coluna["rotulo_topo"] = _n(y - 6)
            coluna["destaque"] = d is maior
        colunas.append(coluna)

    marcas = []
    valor = ZERO
    while valor <= teto:
        marcas.append({"y": _n(y_de(valor)), "texto": _moeda_curta(valor)})
        valor += passo
    return {
        **g, "colunas": colunas, "marcas": marcas, "vazio": not maximo,
        "alvo_altura": _n(area_a), "rotulo_y": g["altura"] - 8,
        "grade_fim": g["largura"] - g["dir"], "eixo_y_x": g["esq"] - 8,
    }
