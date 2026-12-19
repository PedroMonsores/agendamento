from django.urls import path

from . import views

urlpatterns = [
    path("", views.inicio, name="inicio"),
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
