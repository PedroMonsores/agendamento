from django.contrib.auth.forms import PasswordResetForm

from .models import Usuario, normalizar_email


class RecuperarSenhaForm(PasswordResetForm):
    """Recuperação de senha que também atende quem ainda não criou senha.

    O padrão do Django ignora usuários com senha inutilizável. Aqui, um
    funcionário convidado (ainda sem senha) também recebe o link, desde
    que esteja ativo.
    """

    def get_users(self, email):
        return Usuario.objects.filter(email__iexact=normalizar_email(email), is_active=True)


def enviar_convite(usuario, request, nome_estabelecimento):
    """Envia ao usuário um link para criar a própria senha."""
    form = RecuperarSenhaForm({"email": usuario.email})
    if not form.is_valid():
        return False
    form.save(
        request=request,
        use_https=request.is_secure(),
        subject_template_name="registration/convite_subject.txt",
        email_template_name="registration/convite_email.html",
        extra_email_context={"nome": usuario.first_name or usuario.email, "estabelecimento": nome_estabelecimento},
    )
    return True
