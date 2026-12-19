from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Agendamento · administração"
admin.site.site_title = "Agendamento"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("conta/", include("django.contrib.auth.urls")),
    path("", include("agenda.urls")),
]
