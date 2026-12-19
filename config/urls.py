from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.db import connection
from django.http import HttpResponse
from django.urls import include, path

from contas.forms import RecuperarSenhaForm
from contas.views import LoginView


def saude(request):
    """Health check do provedor: responde 200 se o banco responde."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


admin.site.site_header = "Agendamento · administração"
admin.site.site_title = "Agendamento"

urlpatterns = [
    path("saude/", saude, name="saude"),
    path("admin/", admin.site.urls),
    path("conta/login/", LoginView.as_view(), name="login"),
    path(
        "conta/password_reset/",
        auth_views.PasswordResetView.as_view(form_class=RecuperarSenhaForm),
        name="password_reset",
    ),
    path("conta/", include("django.contrib.auth.urls")),
    path("", include("agenda.urls")),
]
