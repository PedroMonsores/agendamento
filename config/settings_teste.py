"""Configurações para a suíte de testes (pytest)."""

import os

os.environ.setdefault("SECRET_KEY", "chave-somente-para-testes")
os.environ.setdefault("DEBUG", "0")
os.environ.setdefault("SECURE_SSL_REDIRECT", "0")
os.environ.setdefault("DEMO_MODE", "0")
os.environ.pop("RESEND_API_KEY", None)

from .settings import *  # noqa: E402,F403

MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
