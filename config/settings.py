"""
Configurações do projeto Agendamento.

Valores sensíveis e de ambiente vêm de variáveis de ambiente (ou do arquivo
.env no desenvolvimento). Veja .env.example.
"""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def env_bool(nome, padrao=False):
    valor = os.environ.get(nome)
    if valor is None:
        return padrao
    return valor.strip().lower() in {"1", "true", "sim", "yes", "on"}


def env_lista(nome, padrao=""):
    return [item.strip() for item in os.environ.get(nome, padrao).split(",") if item.strip()]


DEBUG = env_bool("DEBUG", False)

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Defina SECRET_KEY no ambiente (obrigatório com DEBUG desligado).")
    SECRET_KEY = "dev-inseguro-somente-para-desenvolvimento-local"

ALLOWED_HOSTS = env_lista("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_lista("CSRF_TRUSTED_ORIGINS")

# No Render, o domínio .onrender.com do serviço vem nesta variável.
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")

# Modo demonstração (portfólio): dados de exemplo, reset periódico, e-mails não saem.
DEMO_MODE = env_bool("DEMO_MODE", False)
# Horas até a demonstração ser recriada na primeira visita seguinte (agenda/demo.py).
DEMO_RESET_HORAS = int(os.environ.get("DEMO_RESET_HORAS", "6"))

# Quantos proxies reversos do provedor ficam na frente do Django (0 = acesso direto).
# Define qual entrada do X-Forwarded-For é o IP real do cliente.
PROXIES_CONFIAVEIS = int(os.environ.get("PROXIES_CONFIAVEIS", "0"))

# Limite de agendamentos enviados pela página pública, por IP, a cada hora.
LIMITE_AGENDAMENTOS_POR_HORA = int(os.environ.get("LIMITE_AGENDAMENTOS_POR_HORA", "10"))
# Limite de tentativas de login com erro, por IP, a cada 15 minutos.
LIMITE_LOGIN_FALHAS = int(os.environ.get("LIMITE_LOGIN_FALHAS", "10"))


# Aplicações

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "contas",
    "agenda",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "agenda.demo.DemoMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "agenda.context_processors.estabelecimento",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Banco de dados
# Sistema de verdade: PostgreSQL via DATABASE_URL (ex.: postgres://usuario:senha@host:5432/agendamento).
# Sem DATABASE_URL: SQLite (desenvolvimento local e a demonstração publicada, que se recria sozinha).

DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
        conn_health_checks=True,
    )
}

if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    # SQLite com mais de um processo (a demo publicada usa SQLite):
    # WAL deixa as leituras seguirem durante uma escrita; IMMEDIATE pega a trava de escrita
    # no início da transação, então duas recriações da demo nunca rodam juntas.
    DATABASES["default"].setdefault("OPTIONS", {}).update({
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        "transaction_mode": "IMMEDIATE",
        "timeout": 30,
    })


# Autenticação: login por e-mail, papéis Dono e Funcionário (grupos).

AUTH_USER_MODEL = "contas.Usuario"
AUTHENTICATION_BACKENDS = ["contas.backends.EmailBackend"]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "painel"
LOGOUT_REDIRECT_URL = "login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Sessão expira após 8 h sem uso (PRD, requisitos não funcionais).
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True


# Internacionalização: datas gravadas em UTC, exibidas em America/Sao_Paulo.

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True


# Arquivos estáticos

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Em produção, o WhiteNoise serve os estáticos com nome versionado e compressão.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}


# Logs no console (o provedor de hospedagem guarda a saída do processo).

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {"agenda": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}


# E-mail
# Sem RESEND_API_KEY (ou em modo demo): e-mails vão para o console.
# Com RESEND_API_KEY: envio real pelo SMTP do Resend.

DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "Agendamento <nao-responda@localhost>")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")

if RESEND_API_KEY and not DEMO_MODE:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": "smtp.resend.com",
                "port": 465,
                "username": "resend",
                "password": RESEND_API_KEY,
                "use_ssl": True,
                "timeout": 10,
            },
        },
    }
else:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.console.EmailBackend",
        },
    }
    if DEMO_MODE:
        # Na demo pública, o console é intencional: nenhum e-mail real sai.
        SILENCED_SYSTEM_CHECKS = ["mail.E001"]


# Segurança em produção

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_REDIRECT_EXEMPT = [r"^saude/$"]  # o health check do provedor chega por HTTP interno
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
