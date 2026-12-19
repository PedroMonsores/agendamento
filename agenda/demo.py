"""
Modo demonstração do portfólio (DEMO_MODE=1).

- `popular()` apaga tudo e recria uma barbearia fictícia com ~3 meses de histórico,
  o dia de hoje em andamento e as próximas duas semanas agendadas (comando `seed_demo`).
- Reset automático sem cron: a primeira visita depois de DEMO_RESET_HORAS horas da última
  recriação recria os dados (`recriar_se_vencida`, chamada pelo DemoMiddleware). Funciona no
  plano gratuito do Render, em que o site dorme e não há cron; com cron, ele só adianta o reset.
- `DemoMiddleware` bloqueia troca e recuperação de senha na demonstração.
- Os logins de demonstração não podem ter e-mail trocado nem ser desativados
  (ver ProfissionalForm), para o próximo visitante sempre conseguir entrar.

Nomes, telefones e e-mails são inventados; os e-mails usam o domínio reservado example.com.
"""

import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import transaction
from django.shortcuts import render
from django.utils import timezone

from contas.models import GRUPO_DONO, GRUPO_FUNCIONARIO, Usuario

from .models import Agendamento, Bloqueio, Cliente, Configuracao, Expediente, Profissional, Servico

EMAIL_DONO = "dono@demo.com"
EMAIL_FUNCIONARIO = "funcionario@demo.com"
SENHA_DEMO = "demo1234"
EMAILS_DEMO = {EMAIL_DONO, EMAIL_FUNCIONARIO}

NOME_ESTABELECIMENTO = "Barbearia Navalha (demonstração)"

# nome, duração (min), preço atual, descrição, peso na escolha
SERVICOS = [
    ("Corte masculino", 30, "45.00", "Tesoura e máquina, com lavagem.", 10),
    ("Corte + barba", 60, "75.00", "Corte completo e barba com toalha quente.", 6),
    ("Barba", 30, "35.00", "Navalha, toalha quente e hidratação.", 5),
    ("Corte infantil", 30, "35.00", "Até 12 anos.", 2),
    ("Pezinho", 15, "15.00", "Acabamento do contorno.", 2),
    ("Sobrancelha", 15, "20.00", "Na navalha ou na pinça.", 2),
    ("Pigmentação de barba", 40, "50.00", "Preenche falhas e uniformiza a cor.", 1),
    ("Hidratação capilar", 30, "40.00", "Tratamento com máscara e massagem.", 1),
]
# Preço do corte subiu neste mês: os meses anteriores mostram o preço antigo congelado.
PRECO_ANTIGO = {"Corte masculino": Decimal("40.00")}

# nome, e-mail de acesso, dias (0 = segunda), início, fim, intervalo, serviços que não faz, ocupação relativa
PROFISSIONAIS = [
    ("Rafael Moura", EMAIL_FUNCIONARIO, range(1, 6), time(9), time(19), (time(12), time(13)), set(), 1.0),
    ("Bruno Teixeira", None, range(0, 5), time(10), time(20), (time(14), time(15)), {"Corte infantil"}, 0.85),
    ("Thiago Lins", None, range(1, 6), time(9), time(18), (time(13), time(14)), {"Pigmentação de barba"}, 0.7),
]

NOMES = [
    "Lucas", "Gabriel", "Matheus", "Pedro", "Guilherme", "Rafael", "Felipe", "Gustavo", "João", "Daniel",
    "Bruno", "Leonardo", "Eduardo", "Vinícius", "Rodrigo", "André", "Carlos", "Diego", "Thiago", "Marcelo",
    "Henrique", "Caio", "Igor", "Renato", "Fábio", "Paulo", "Ricardo", "Samuel", "Otávio", "Murilo",
]
SOBRENOMES = [
    "Silva", "Santos", "Oliveira", "Souza", "Lima", "Pereira", "Costa", "Ferreira", "Almeida", "Ribeiro",
    "Carvalho", "Gomes", "Martins", "Araújo", "Rocha", "Barbosa", "Cardoso", "Teixeira", "Mendes", "Freitas",
]


def e_conta_demo(usuario):
    return bool(usuario) and usuario.email in EMAILS_DEMO


CHAVE_CACHE = "demo:proxima_recriacao"
NAO_RECRIA_EM = {"/saude/"}  # o health check precisa responder rápido


def proximo_reset(config=None):
    """A partir de quando a próxima visita recria os dados (None se nunca foram criados)."""
    config = config or Configuracao.carregar()
    if config.demo_recriada_em is None:
        return None
    return config.demo_recriada_em + timedelta(hours=max(1, settings.DEMO_RESET_HORAS))


def recriar_se_vencida(agora=None):
    """Recria a demonstração se já passou do prazo. Devolve True se recriou."""
    agora = agora or timezone.now()
    proxima = cache.get(CHAVE_CACHE)
    if proxima is not None and agora < proxima:
        return False  # caminho comum: nenhuma consulta ao banco
    with transaction.atomic():
        # A trava garante uma única recriação mesmo com várias visitas chegando juntas.
        config = Configuracao.objects.select_for_update().filter(pk=1).first() or Configuracao.carregar()
        proxima = proximo_reset(config)
        if proxima is not None and agora < proxima:
            cache.set(CHAVE_CACHE, proxima, timeout=None)
            return False
        popular()
    return True


# Bloqueadas na demonstração: o visitante não troca nem recupera a senha das contas públicas.
ROTAS_BLOQUEADAS = {
    "password_change", "password_change_done",
    "password_reset", "password_reset_done", "password_reset_confirm", "password_reset_complete",
}


class DemoMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Antes de qualquer view tocar na sessão ou no usuário: depois da recriação,
        # quem estava logado volta à tela de login com os dados novos.
        if settings.DEMO_MODE and request.path not in NAO_RECRIA_EM:
            recriar_se_vencida()
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if settings.DEMO_MODE and request.resolver_match and request.resolver_match.url_name in ROTAS_BLOQUEADAS:
            return render(request, "demo/bloqueado.html", status=403)
        return None


# ---------------------------------------------------------------- dados de exemplo


def _clientes(sorteio, quantidade=160):
    vistos, clientes = set(), []
    while len(clientes) < quantidade:
        nome = f"{sorteio.choice(NOMES)} {sorteio.choice(SOBRENOMES)}"
        if nome in vistos:
            continue
        vistos.add(nome)
        usuario = nome.lower().replace(" ", ".")
        for de, para in zip("áâãéêíóôõúç", "aaaeeiooouc"):
            usuario = usuario.replace(de, para)
        i = len(clientes) + 1
        clientes.append(Cliente(nome=nome, telefone=f"2190000{i:04d}", email=f"{usuario}@example.com"))
    return Cliente.objects.bulk_create(clientes)


def _ocupacao(dia, hoje):
    """Fração de horários preenchidos: sábado lota, o movimento cresce mês a mês, o futuro vai enchendo."""
    base = 0.72 if dia.weekday() == 5 else 0.5
    meses_atras = (hoje.year - dia.year) * 12 + hoje.month - dia.month
    base *= 1 - 0.07 * max(0, meses_atras)
    if dia > hoje:
        base *= max(0.25, 1 - (dia - hoje).days / 16)
    return base


@transaction.atomic
def popular(semente=2026, agora=None):
    """Apaga os dados e recria a demonstração. Mantém só os superusuários."""
    agora = agora or timezone.now()
    tz = timezone.get_current_timezone()
    hoje = timezone.localtime(agora).date()
    sorteio = random.Random(semente)

    Agendamento.objects.all().delete()
    Bloqueio.objects.all().delete()
    Cliente.objects.all().delete()
    Profissional.objects.all().delete()
    Servico.objects.all().delete()
    Usuario.objects.filter(is_superuser=False).delete()
    Session.objects.all().delete()

    config = Configuracao.carregar()
    config.nome = NOME_ESTABELECIMENTO
    config.intervalo_grade_min, config.antecedencia_min_horas = 15, 1
    config.janela_max_dias, config.cancelamento_limite_horas = 30, 2
    config.demo_recriada_em = timezone.now()  # hora real, mesmo quando `agora` é simulado (testes)
    config.save()
    cache.set(CHAVE_CACHE, proximo_reset(config), timeout=None)

    dono = Usuario.objects.create_user(email=EMAIL_DONO, password=SENHA_DEMO, first_name="Marcos", last_name="Vieira")
    dono.groups.add(Group.objects.get(name=GRUPO_DONO))
    funcionario = Usuario.objects.create_user(
        email=EMAIL_FUNCIONARIO, password=SENHA_DEMO, first_name="Rafael", last_name="Moura"
    )
    funcionario.groups.add(Group.objects.get(name=GRUPO_FUNCIONARIO))

    servicos = {}
    pesos = {}
    for nome, duracao, preco, descricao, peso in SERVICOS:
        servicos[nome] = Servico.objects.create(nome=nome, duracao_min=duracao, preco=Decimal(preco), descricao=descricao)
        pesos[nome] = peso

    profissionais = []
    for nome, email, dias, inicio, fim, intervalo, nao_faz, ritmo in PROFISSIONAIS:
        prof = Profissional.objects.create(nome=nome, usuario=funcionario if email == EMAIL_FUNCIONARIO else None)
        prof.servicos.add(*[s for n, s in servicos.items() if n not in nao_faz])
        for dia in dias:
            Expediente.objects.create(
                profissional=prof, dia_semana=dia, inicio=inicio, fim=fim,
                intervalo_inicio=intervalo[0], intervalo_fim=intervalo[1],
            )
        profissionais.append((prof, dias, inicio, fim, intervalo, nao_faz, ritmo))

    def em(dia, hora):
        return datetime.combine(dia, hora, tzinfo=tz)

    # Bloqueios futuros (os horários deles ficam livres de agendamento)
    bloqueios = {}
    rafael, bruno, thiago = (p[0] for p in profissionais)
    for prof, dia, de, ate, motivo in [
        (thiago, _proximo_dia_util(hoje + timedelta(days=5), range(1, 6)), time.min, None, "Curso de visagismo"),
        (rafael, _proximo_dia_util(hoje + timedelta(days=2), range(1, 6)), time(15), time(16, 30), "Consulta médica"),
    ]:
        inicio_b = em(dia, de)
        fim_b = em(dia + timedelta(days=1), time.min) if ate is None else em(dia, ate)
        bloqueios.setdefault(prof.pk, []).append((inicio_b, fim_b))
        Bloqueio.objects.create(profissional=prof, inicio=inicio_b, fim=fim_b, motivo=motivo, criado_por=dono)

    clientes = _clientes(sorteio)
    mes = hoje.month - 3  # histórico desde o dia 1º de três meses atrás
    inicio_historico = date(hoje.year + (mes - 1) // 12, (mes - 1) % 12 + 1, 1)
    ultimo_dia = hoje + timedelta(days=14)
    primeiro_do_mes = em(hoje.replace(day=1), time.min)

    novos = []
    dia = inicio_historico
    while dia <= ultimo_dia:
        for prof, dias, ini, fim, intervalo, nao_faz, ritmo in profissionais:
            if dia.weekday() not in dias:
                continue
            ocupacao = _ocupacao(dia, hoje) * ritmo
            nomes = [n for n in servicos if n not in nao_faz]
            for janela_ini, janela_fim in ((ini, intervalo[0]), (intervalo[1], fim)):
                t, limite = em(dia, janela_ini), em(dia, janela_fim)
                while t < limite:
                    nome = sorteio.choices(nomes, weights=[pesos[n] for n in nomes])[0]
                    servico = servicos[nome]
                    fim_ag = t + timedelta(minutes=servico.duracao_min)
                    livre = fim_ag <= limite and not any(t < bf and bi < fim_ag for bi, bf in bloqueios.get(prof.pk, []))
                    if livre and sorteio.random() < ocupacao:
                        novos.append(_agendamento(sorteio, prof, servico, clientes, t, fim_ag, agora, primeiro_do_mes, dono))
                        t = fim_ag
                    else:
                        t += timedelta(minutes=sorteio.choice((15, 15, 30)))
        dia += timedelta(days=1)

    Agendamento.objects.bulk_create(novos, batch_size=500)
    return {"agendamentos": len(novos), "clientes": len(clientes), "profissionais": len(profissionais)}


def _proximo_dia_util(dia, dias):
    while dia.weekday() not in dias:
        dia += timedelta(days=1)
    return dia


def _agendamento(sorteio, prof, servico, clientes, inicio, fim, agora, primeiro_do_mes, dono):
    S = Agendamento.Status
    if fim <= agora:
        status = sorteio.choices([S.CONCLUIDO, S.FALTA, S.CANCELADO], weights=[87, 6, 7])[0]
    elif inicio <= agora:
        status = S.CONFIRMADO  # em andamento agora
    else:
        status = sorteio.choices([S.CONFIRMADO, S.CANCELADO], weights=[93, 7])[0]
    preco = servico.preco
    if inicio < primeiro_do_mes and servico.nome in PRECO_ANTIGO:
        preco = PRECO_ANTIGO[servico.nome]
    pela_equipe = sorteio.random() < 0.3
    return Agendamento(
        cliente=sorteio.choice(clientes),
        profissional=prof,
        servico=servico,
        inicio=inicio,
        fim=fim,
        preco=preco,
        duracao_min=servico.duracao_min,
        status=status,
        origem=Agendamento.Origem.EQUIPE if pela_equipe else Agendamento.Origem.CLIENTE,
        criado_por=dono if pela_equipe else None,
    )
