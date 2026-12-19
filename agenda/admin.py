from django.contrib import admin

from .models import Agendamento, Bloqueio, Cliente, Configuracao, Expediente, Profissional, Servico


@admin.register(Configuracao)
class ConfiguracaoAdmin(admin.ModelAdmin):
    list_display = ("nome", "intervalo_grade_min", "antecedencia_min_horas", "janela_max_dias")

    def has_add_permission(self, request):
        return not Configuracao.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Servico)
class ServicoAdmin(admin.ModelAdmin):
    list_display = ("nome", "duracao_min", "preco", "ativo")
    list_filter = ("ativo",)
    search_fields = ("nome",)


class ExpedienteInline(admin.TabularInline):
    model = Expediente
    extra = 0


@admin.register(Profissional)
class ProfissionalAdmin(admin.ModelAdmin):
    list_display = ("nome", "usuario", "ativo")
    list_filter = ("ativo",)
    search_fields = ("nome",)
    filter_horizontal = ("servicos",)
    inlines = [ExpedienteInline]


@admin.register(Bloqueio)
class BloqueioAdmin(admin.ModelAdmin):
    list_display = ("profissional", "inicio", "fim", "motivo")
    list_filter = ("profissional",)
    date_hierarchy = "inicio"


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("nome", "telefone", "email", "criado_em")
    search_fields = ("nome", "telefone", "email")


@admin.register(Agendamento)
class AgendamentoAdmin(admin.ModelAdmin):
    list_display = ("inicio", "cliente", "profissional", "servico", "preco", "status", "origem")
    list_filter = ("status", "origem", "profissional")
    date_hierarchy = "inicio"
    search_fields = ("cliente__nome", "cliente__telefone")
    autocomplete_fields = ("cliente",)
    readonly_fields = ("token_cancelamento", "criado_em", "atualizado_em")
