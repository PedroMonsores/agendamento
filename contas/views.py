from django.conf import settings
from django.contrib.auth import views as auth_views

from agenda.limites import limite_atingido, registrar_tentativa

JANELA_LOGIN = 15 * 60


class LoginView(auth_views.LoginView):
    """Login com limite de tentativas erradas por IP (PRD: proteção contra abuso)."""

    def post(self, request, *args, **kwargs):
        if limite_atingido(request, "login", settings.LIMITE_LOGIN_FALHAS):
            contexto = self.get_context_data(form=self.get_form(), bloqueado=True)
            return self.render_to_response(contexto, status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        registrar_tentativa(self.request, "login", JANELA_LOGIN)
        return super().form_invalid(form)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        if settings.DEMO_MODE:
            from agenda.demo import EMAIL_DONO, EMAIL_FUNCIONARIO, SENHA_DEMO

            contexto["logins_demo"] = [
                ("Entrar como dono", "vê todas as agendas, cadastros e relatório", EMAIL_DONO, SENHA_DEMO),
                ("Entrar como funcionário", "vê só a própria agenda e bloqueios", EMAIL_FUNCIONARIO, SENHA_DEMO),
            ]
        return contexto
