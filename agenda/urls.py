from django.urls import path

from . import publico, views

urlpatterns = [
    # Página pública de agendamento (sem login)
    path("", publico.inicio, name="inicio"),
    path("agendar/<int:servico_id>/", publico.escolher_profissional, name="agendar_profissional"),
    path("agendar/<int:servico_id>/qualquer/", publico.escolher_horario, name="agendar_horario_qualquer"),
    path("agendar/<int:servico_id>/qualquer/confirmar/", publico.confirmar, name="agendar_confirmar_qualquer"),
    path("agendar/<int:servico_id>/<int:prof_id>/", publico.escolher_horario, name="agendar_horario"),
    path("agendar/<int:servico_id>/<int:prof_id>/confirmar/", publico.confirmar, name="agendar_confirmar"),
    path("agendamento/<uuid:token>/", publico.agendamento_detalhe, name="agendamento_detalhe"),
    path("agendamento/<uuid:token>/cancelar/", publico.agendamento_cancelar, name="agendamento_cancelar"),
    path("privacidade/", publico.privacidade, name="privacidade"),
    # Equipe
    path("painel/", views.painel, name="painel"),
    # Gestão (somente Dono)
    path("gestao/servicos/", views.servicos, name="servicos"),
    path("gestao/servicos/novo/", views.servico_form, name="servico_novo"),
    path("gestao/servicos/<int:pk>/", views.servico_form, name="servico_editar"),
    path("gestao/servicos/<int:pk>/alternar/", views.servico_alternar, name="servico_alternar"),
    path("gestao/profissionais/", views.profissionais, name="profissionais"),
    path("gestao/profissionais/novo/", views.profissional_form, name="profissional_novo"),
    path("gestao/profissionais/<int:pk>/", views.profissional_form, name="profissional_editar"),
    path("gestao/profissionais/<int:pk>/expediente/", views.profissional_expediente, name="profissional_expediente"),
    path("gestao/profissionais/<int:pk>/convite/", views.profissional_convite, name="profissional_convite"),
    path("gestao/configuracao/", views.configuracao, name="configuracao"),
]
