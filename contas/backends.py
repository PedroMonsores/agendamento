from django.contrib.auth.backends import ModelBackend


class EmailBackend(ModelBackend):
    """Autentica pelo e-mail sem diferenciar maiúsculas/minúsculas.

    O ModelBackend padrão já usa USERNAME_FIELD (email) e o get_by_natural_key
    do manager, que faz a busca case-insensitive. A classe existe para deixar
    a escolha explícita nas configurações e receber regras futuras (ex.: modo demo).
    """
