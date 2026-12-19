from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from contas.forms import RecuperarSenhaForm

admin.site.site_header = "Agendamento · administração"
admin.site.site_title = "Agendamento"

urlpatterns = [
    path("admin/", admin.site.urls),
    path(
        "conta/password_reset/",
        auth_views.PasswordResetView.as_view(form_class=RecuperarSenhaForm),
        name="password_reset",
    ),
    path("conta/", include("django.contrib.auth.urls")),
    path("", include("agenda.urls")),
]
