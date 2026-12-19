import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q


class Configuracao(models.Model):
    """Configuração do estabelecimento. Tabela de linha única (pk=1)."""

    nome = models.CharField("nome do estabelecimento", max_length=120, default="Meu estabelecimento")
    intervalo_grade_min = models.PositiveSmallIntegerField(
        "intervalo da grade (min)", default=15, validators=[MinValueValidator(5)],
        help_text="Horários oferecidos começam em múltiplos deste valor.",
    )
    antecedencia_min_horas = models.PositiveSmallIntegerField("antecedência mínima (h)", default=1)
    janela_max_dias = models.PositiveSmallIntegerField(
        "janela máxima (dias)", default=30, validators=[MinValueValidator(1)]
    )
    cancelamento_limite_horas = models.PositiveSmallIntegerField(
        "cliente cancela até (h antes)", default=2
    )
    # Só no modo demonstração: quando os dados de exemplo foram recriados pela última vez.
    demo_recriada_em = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "configuração"
        verbose_name_plural = "configuração"
        constraints = [
            models.CheckConstraint(condition=Q(pk=1), name="configuracao_linha_unica"),
            models.CheckConstraint(condition=Q(intervalo_grade_min__gte=5), name="configuracao_grade_minima"),
        ]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def carregar(cls):
        config, _ = cls.objects.get_or_create(pk=1)
        return config


class Servico(models.Model):
    nome = models.CharField(max_length=120)
    descricao = models.TextField("descrição", blank=True)
    duracao_min = models.PositiveSmallIntegerField("duração (min)", validators=[MinValueValidator(5)])
    preco = models.DecimalField("preço (R$)", max_digits=8, decimal_places=2, validators=[MinValueValidator(0)])
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "serviço"
        verbose_name_plural = "serviços"
        ordering = ["nome"]
        constraints = [
            models.CheckConstraint(condition=Q(duracao_min__gt=0), name="servico_duracao_positiva"),
            models.CheckConstraint(condition=Q(preco__gte=0), name="servico_preco_nao_negativo"),
        ]

    def __str__(self):
        return self.nome


class Profissional(models.Model):
    nome = models.CharField(max_length=120)
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name="usuário",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="profissional",
        help_text="Login do profissional. Opcional: um profissional pode existir sem acesso ao sistema.",
    )
    servicos = models.ManyToManyField(Servico, verbose_name="serviços que faz", related_name="profissionais", blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "profissional"
        verbose_name_plural = "profissionais"
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class DiaSemana(models.IntegerChoices):
    # Mesmo número de date.weekday(): segunda = 0.
    SEGUNDA = 0, "Segunda-feira"
    TERCA = 1, "Terça-feira"
    QUARTA = 2, "Quarta-feira"
    QUINTA = 3, "Quinta-feira"
    SEXTA = 4, "Sexta-feira"
    SABADO = 5, "Sábado"
    DOMINGO = 6, "Domingo"


class Expediente(models.Model):
    """Horário de trabalho semanal: um registro por profissional e dia da semana."""

    profissional = models.ForeignKey(Profissional, on_delete=models.CASCADE, related_name="expedientes")
    dia_semana = models.PositiveSmallIntegerField("dia da semana", choices=DiaSemana.choices)
    inicio = models.TimeField("início")
    fim = models.TimeField()
    intervalo_inicio = models.TimeField("início do intervalo", null=True, blank=True)
    intervalo_fim = models.TimeField("fim do intervalo", null=True, blank=True)

    class Meta:
        verbose_name = "expediente"
        verbose_name_plural = "expedientes"
        ordering = ["profissional", "dia_semana"]
        constraints = [
            models.UniqueConstraint(fields=["profissional", "dia_semana"], name="expediente_um_por_dia"),
            models.CheckConstraint(condition=Q(fim__gt=F("inicio")), name="expediente_fim_apos_inicio"),
            models.CheckConstraint(
                condition=Q(intervalo_inicio__isnull=True, intervalo_fim__isnull=True)
                | Q(
                    intervalo_inicio__isnull=False,
                    intervalo_fim__isnull=False,
                    intervalo_inicio__gte=F("inicio"),
                    intervalo_fim__gt=F("intervalo_inicio"),
                    intervalo_fim__lte=F("fim"),
                ),
                name="expediente_intervalo_valido",
            ),
        ]

    def __str__(self):
        return f"{self.profissional} · {self.get_dia_semana_display()} {self.inicio:%H:%M}–{self.fim:%H:%M}"

    def clean(self):
        if self.inicio and self.fim and self.fim <= self.inicio:
            raise ValidationError({"fim": "O fim precisa ser depois do início."})
        if bool(self.intervalo_inicio) != bool(self.intervalo_fim):
            raise ValidationError("Preencha início e fim do intervalo, ou deixe os dois vazios.")
        if self.intervalo_inicio and self.intervalo_fim and self.inicio and self.fim:
            if not (self.inicio <= self.intervalo_inicio < self.intervalo_fim <= self.fim):
                raise ValidationError("O intervalo precisa ficar dentro do expediente.")


class Bloqueio(models.Model):
    """Período em que o profissional não atende (folga, almoço, compromisso)."""

    profissional = models.ForeignKey(Profissional, on_delete=models.CASCADE, related_name="bloqueios")
    inicio = models.DateTimeField("início")
    fim = models.DateTimeField()
    motivo = models.CharField(max_length=200, blank=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "bloqueio"
        verbose_name_plural = "bloqueios"
        ordering = ["inicio"]
        indexes = [models.Index(fields=["profissional", "inicio"])]
        constraints = [
            models.CheckConstraint(condition=Q(fim__gt=F("inicio")), name="bloqueio_fim_apos_inicio"),
        ]

    def __str__(self):
        return f"{self.profissional} · {self.inicio:%d/%m %H:%M}–{self.fim:%H:%M}"

    def clean(self):
        if self.inicio and self.fim and self.fim <= self.inicio:
            raise ValidationError({"fim": "O fim precisa ser depois do início."})


class Cliente(models.Model):
    """
    Cliente final. Não tem login: agenda com nome, telefone e e-mail.

    Telefone e e-mail são obrigatórios na página pública; no agendamento manual
    (cliente que chegou sem marcar) a equipe pode deixá-los em branco.
    """

    nome = models.CharField(max_length=120)
    telefone = models.CharField(max_length=20, blank=True)
    email = models.EmailField("e-mail", blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "cliente"
        verbose_name_plural = "clientes"
        ordering = ["nome"]
        indexes = [models.Index(fields=["telefone"]), models.Index(fields=["email"])]

    def __str__(self):
        return f"{self.nome} ({self.telefone})" if self.telefone else self.nome


class Agendamento(models.Model):
    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        CONFIRMADO = "confirmado", "Confirmado"
        CONCLUIDO = "concluido", "Concluído"
        FALTA = "falta", "Falta"
        CANCELADO = "cancelado", "Cancelado"

    class Origem(models.TextChoices):
        CLIENTE = "cliente", "Cliente (página pública)"
        EQUIPE = "equipe", "Equipe (agendamento manual)"

    # Status que ocupam o horário do profissional.
    STATUS_ATIVOS = (Status.PENDENTE, Status.CONFIRMADO, Status.CONCLUIDO)

    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="agendamentos")
    profissional = models.ForeignKey(Profissional, on_delete=models.PROTECT, related_name="agendamentos")
    servico = models.ForeignKey(Servico, verbose_name="serviço", on_delete=models.PROTECT, related_name="agendamentos")
    inicio = models.DateTimeField("início")
    fim = models.DateTimeField()

    # Cópia do serviço no momento do agendamento: mudar o preço não altera relatórios passados.
    preco = models.DecimalField("preço (R$)", max_digits=8, decimal_places=2, validators=[MinValueValidator(0)])
    duracao_min = models.PositiveSmallIntegerField("duração (min)")

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CONFIRMADO)
    origem = models.CharField(max_length=10, choices=Origem.choices, default=Origem.CLIENTE)
    observacoes = models.TextField("observações", blank=True)
    token_cancelamento = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "agendamento"
        verbose_name_plural = "agendamentos"
        ordering = ["inicio"]
        indexes = [
            models.Index(fields=["profissional", "inicio"]),
            models.Index(fields=["status", "inicio"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(fim__gt=F("inicio")), name="agendamento_fim_apos_inicio"),
            models.CheckConstraint(condition=Q(preco__gte=0), name="agendamento_preco_nao_negativo"),
        ]

    def __str__(self):
        return f"{self.cliente.nome} · {self.servico} · {self.inicio:%d/%m %H:%M}"

    @property
    def ativo(self):
        return self.status in self.STATUS_ATIVOS

    def save(self, *args, **kwargs):
        # Congela preço e duração do serviço na criação.
        if self._state.adding and self.servico_id:
            if self.preco is None:
                self.preco = self.servico.preco
            if self.duracao_min is None:
                self.duracao_min = self.servico.duracao_min
        if self.inicio and self.duracao_min and not self.fim:
            self.fim = self.inicio + timedelta(minutes=self.duracao_min)
        super().save(*args, **kwargs)
