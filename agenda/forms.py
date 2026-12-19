from datetime import datetime, time, timedelta

from django import forms
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from contas.models import Usuario, normalizar_email

from .models import Configuracao, DiaSemana, Profissional, Servico

HORA = forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
DATA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
TELEFONE = forms.TextInput(
    attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel", "placeholder": "(21) 99999-0000"}
)


def normalizar_telefone(valor):
    """Só os dígitos, sem o +55; levanta ValidationError se não tiver DDD + número."""
    digitos = "".join(c for c in valor if c.isdigit())
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11):
        raise forms.ValidationError("Informe o telefone com DDD, por exemplo (21) 99999-0000.")
    return digitos


def _no_fuso(dia, hora):
    return datetime.combine(dia, hora, tzinfo=timezone.get_current_timezone())


class ServicoForm(forms.ModelForm):
    preco = forms.DecimalField(
        label="Preço (R$)", max_digits=8, decimal_places=2, min_value=0, localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "45,00"}),
    )

    class Meta:
        model = Servico
        fields = ["nome", "descricao", "duracao_min", "preco", "ativo"]
        widgets = {
            "descricao": forms.Textarea(attrs={"rows": 3}),
            "duracao_min": forms.NumberInput(attrs={"min": 5, "step": 5}),
        }
        help_texts = {"duracao_min": "Tempo que o serviço ocupa na agenda."}


class ProfissionalForm(forms.ModelForm):
    email_acesso = forms.EmailField(
        label="E-mail de acesso",
        required=False,
        help_text="Opcional. Com e-mail, o profissional recebe um convite para criar a senha e ver a própria agenda. "
        "Deixe vazio para tirar o acesso.",
    )

    class Meta:
        model = Profissional
        fields = ["nome", "servicos", "ativo"]
        widgets = {"servicos": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        filtro = Q(ativo=True)
        if self.instance.pk:
            filtro |= Q(pk__in=self.instance.servicos.values("pk"))
        self.fields["servicos"].queryset = Servico.objects.filter(filtro)
        self.fields["servicos"].help_text = "Só os serviços marcados podem ser agendados com este profissional."
        if self.instance.usuario_id:
            self.fields["email_acesso"].initial = self.instance.usuario.email
        self.usuario_existente = None

    def clean_email_acesso(self):
        email = normalizar_email(self.cleaned_data.get("email_acesso"))
        if not email:
            return ""
        atual = self.instance.usuario if self.instance.usuario_id else None
        existente = Usuario.objects.filter(email__iexact=email).first()
        if existente and existente != atual:
            if atual:
                raise forms.ValidationError("Já existe outro usuário com este e-mail.")
            outro = Profissional.objects.filter(usuario=existente).first()
            if outro:
                raise forms.ValidationError(f"Este e-mail já é o acesso de {outro.nome}.")
            if not existente.is_active:
                raise forms.ValidationError("Este e-mail pertence a um usuário desativado.")
            # Usuário sem profissional (ex.: o dono que também atende): será vinculado.
            self.usuario_existente = existente
        return email

    def clean(self):
        dados = super().clean()
        from .demo import e_conta_demo

        atual = self.instance.usuario if self.instance.pk and self.instance.usuario_id else None
        if settings.DEMO_MODE and e_conta_demo(atual):
            # O próximo visitante precisa conseguir entrar com o login de demonstração.
            if "email_acesso" in dados and dados["email_acesso"] != atual.email:
                self.add_error("email_acesso", "Na demonstração, o login de demonstração não pode ser trocado nem removido.")
            if dados.get("ativo") is False:
                self.add_error("ativo", "Na demonstração, o profissional do login de demonstração não pode ser desativado.")
        return dados


class DiaExpedienteForm(forms.Form):
    trabalha = forms.BooleanField(label="Trabalha", required=False)
    inicio = forms.TimeField(label="Início", required=False, widget=HORA)
    fim = forms.TimeField(label="Fim", required=False, widget=HORA)
    intervalo_inicio = forms.TimeField(label="Intervalo de", required=False, widget=HORA)
    intervalo_fim = forms.TimeField(label="até", required=False, widget=HORA)

    def clean(self):
        dados = super().clean()
        if not dados.get("trabalha"):
            return dados
        inicio, fim = dados.get("inicio"), dados.get("fim")
        int_ini, int_fim = dados.get("intervalo_inicio"), dados.get("intervalo_fim")
        if not inicio or not fim:
            raise forms.ValidationError("Informe início e fim.")
        if fim <= inicio:
            raise forms.ValidationError("O fim precisa ser depois do início.")
        if bool(int_ini) != bool(int_fim):
            raise forms.ValidationError("Preencha os dois horários do intervalo, ou deixe os dois vazios.")
        if int_ini and not (inicio <= int_ini < int_fim <= fim):
            raise forms.ValidationError("O intervalo precisa ficar dentro do expediente.")
        return dados


class BaseExpedienteFormSet(forms.BaseFormSet):
    def dias(self):
        """Pares (rótulo do dia, formulário), de segunda a domingo."""
        return list(zip(DiaSemana.labels, self.forms))


ExpedienteFormSet = forms.formset_factory(
    DiaExpedienteForm, formset=BaseExpedienteFormSet, extra=0, min_num=7, max_num=7, validate_min=True, validate_max=True
)


def expediente_inicial(profissional):
    existentes = {e.dia_semana: e for e in profissional.expedientes.all()}
    inicial = []
    for dia in DiaSemana.values:
        exp = existentes.get(dia)
        if exp:
            inicial.append({
                "trabalha": True, "inicio": exp.inicio, "fim": exp.fim,
                "intervalo_inicio": exp.intervalo_inicio, "intervalo_fim": exp.intervalo_fim,
            })
        else:
            inicial.append({"trabalha": False})
    return inicial


GRADE_OPCOES = [(5, "5 min"), (10, "10 min"), (15, "15 min"), (20, "20 min"), (30, "30 min"), (60, "60 min")]


class ConfiguracaoForm(forms.ModelForm):
    intervalo_grade_min = forms.TypedChoiceField(
        label="Intervalo da grade", choices=GRADE_OPCOES, coerce=int,
        help_text="Os horários oferecidos ao cliente começam em múltiplos deste valor.",
    )

    class Meta:
        model = Configuracao
        fields = ["nome", "intervalo_grade_min", "antecedencia_min_horas", "janela_max_dias", "cancelamento_limite_horas"]
        help_texts = {
            "antecedencia_min_horas": "Com 1 h, às 14:00 o primeiro horário oferecido é 15:00.",
            "janela_max_dias": "Até quantos dias à frente o cliente pode marcar.",
            "cancelamento_limite_horas": "Depois disso, só o estabelecimento cancela.",
        }


class DadosClienteForm(forms.Form):
    """Dados do cliente na página pública: só o necessário para o atendimento (LGPD)."""

    nome = forms.CharField(label="Seu nome", max_length=120, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    telefone = forms.CharField(label="Telefone (com DDD)", max_length=20, widget=TELEFONE)
    email = forms.EmailField(
        label="E-mail",
        help_text="A confirmação e o link para cancelar chegam aqui.",
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )

    def clean_nome(self):
        nome = " ".join(self.cleaned_data["nome"].split())
        if len(nome) < 2:
            raise forms.ValidationError("Informe seu nome.")
        return nome

    def clean_telefone(self):
        return normalizar_telefone(self.cleaned_data["telefone"])

    def clean_email(self):
        return normalizar_email(self.cleaned_data["email"])


class _DataHoraMixin:
    """Junta os campos `data` e `hora` em `inicio` (com fuso)."""

    def _inicio(self):
        dia, hora = self.cleaned_data.get("data"), self.cleaned_data.get("hora")
        if dia and hora:
            self.cleaned_data["inicio"] = _no_fuso(dia, hora)


class AgendamentoManualForm(_DataHoraMixin, forms.Form):
    """Agendamento feito pela equipe (cliente que ligou ou chegou sem marcar)."""

    profissional = forms.ModelChoiceField(Profissional.objects.none(), empty_label=None)
    servico = forms.ModelChoiceField(Servico.objects.none(), label="Serviço", empty_label=None)
    data = forms.DateField(widget=DATA)
    hora = forms.TimeField(label="Horário", widget=HORA)
    nome = forms.CharField(label="Nome do cliente", max_length=120)
    telefone = forms.CharField(label="Telefone", max_length=20, required=False, widget=TELEFONE)
    email = forms.EmailField(
        label="E-mail", required=False, help_text="Opcional. Com e-mail, o cliente recebe a confirmação."
    )
    observacoes = forms.CharField(label="Observações", required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["profissional"].queryset = Profissional.objects.filter(ativo=True).order_by("nome")
        self.fields["servico"].queryset = Servico.objects.filter(ativo=True).order_by("nome")
        self.fields["servico"].label_from_instance = lambda s: f"{s.nome} · {s.duracao_min} min · R$ {s.preco}"

    def clean_nome(self):
        return " ".join(self.cleaned_data["nome"].split())

    def clean_telefone(self):
        valor = self.cleaned_data["telefone"]
        return normalizar_telefone(valor) if valor.strip() else ""

    def clean_email(self):
        return normalizar_email(self.cleaned_data["email"])

    def clean(self):
        dados = super().clean()
        prof, servico = dados.get("profissional"), dados.get("servico")
        if prof and servico and not prof.servicos.filter(pk=servico.pk).exists():
            self.add_error("servico", f"{prof.nome} não faz este serviço.")
        self._inicio()
        return dados


class RemarcarForm(_DataHoraMixin, forms.Form):
    profissional = forms.ModelChoiceField(Profissional.objects.none(), empty_label=None)
    data = forms.DateField(widget=DATA)
    hora = forms.TimeField(label="Horário", widget=HORA)

    def __init__(self, *args, agendamento, **kwargs):
        local = timezone.localtime(agendamento.inicio)
        kwargs.setdefault(
            "initial", {"profissional": agendamento.profissional_id, "data": local.date(), "hora": local.time()}
        )
        super().__init__(*args, **kwargs)
        self.fields["profissional"].queryset = (
            Profissional.objects.filter(Q(ativo=True, servicos=agendamento.servico_id) | Q(pk=agendamento.profissional_id))
            .distinct()
            .order_by("nome")
        )

    def clean(self):
        dados = super().clean()
        self._inicio()
        return dados


class BloqueioForm(forms.Form):
    """Folga, almoço fora do padrão, compromisso. O dono escolhe o profissional; o funcionário bloqueia a própria agenda."""

    profissional = forms.ModelChoiceField(Profissional.objects.none(), empty_label=None)
    de = forms.DateField(label="Data", widget=DATA)
    ate = forms.DateField(
        label="Até a data", required=False, widget=DATA, help_text="Para vários dias seguidos (férias, por exemplo)."
    )
    dia_inteiro = forms.BooleanField(label="Dia inteiro", required=False)
    das = forms.TimeField(label="Das", required=False, widget=HORA)
    as_ = forms.TimeField(label="Às", required=False, widget=HORA)
    motivo = forms.CharField(max_length=200, required=False, widget=forms.TextInput(attrs={"placeholder": "Médico, folga, curso..."}))

    def __init__(self, *args, profissionais, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["profissional"].queryset = profissionais
        if profissionais.count() == 1:
            self.fields["profissional"].initial = profissionais.first()
            self.fields["profissional"].widget = forms.HiddenInput()

    def clean(self):
        dados = super().clean()
        de = dados.get("de")
        if not de:
            return dados
        ate = dados.get("ate") or de
        if ate < de:
            self.add_error("ate", "A data final precisa ser igual ou depois da inicial.")
            return dados
        if dados.get("dia_inteiro"):
            dados["inicio"] = _no_fuso(de, time.min)
            dados["fim"] = _no_fuso(ate + timedelta(days=1), time.min)
            return dados
        das, as_ = dados.get("das"), dados.get("as_")
        if not das or not as_:
            raise forms.ValidationError("Informe o horário inicial e final, ou marque “Dia inteiro”.")
        dados["inicio"], dados["fim"] = _no_fuso(de, das), _no_fuso(ate, as_)
        if dados["fim"] <= dados["inicio"]:
            raise forms.ValidationError("O fim precisa ser depois do início.")
        return dados
