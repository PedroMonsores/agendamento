from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower

GRUPO_DONO = "Dono"
GRUPO_FUNCIONARIO = "Funcionário"


def normalizar_email(email):
    return (email or "").strip().lower()


class UsuarioManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("O e-mail é obrigatório.")
        usuario = self.model(email=normalizar_email(email), **extra)
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra.get("is_staff") is not True or extra.get("is_superuser") is not True:
            raise ValueError("Superusuário precisa de is_staff=True e is_superuser=True.")
        return self._create_user(email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email__iexact=normalizar_email(email))


class Usuario(AbstractUser):
    """Login por e-mail. O papel (Dono ou Funcionário) vem do grupo."""

    username = None
    email = models.EmailField("e-mail", unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UsuarioManager()

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
        ordering = ["first_name", "email"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="usuario_email_unico_sem_caixa"),
        ]

    def __str__(self):
        return self.get_full_name() or self.email

    def save(self, *args, **kwargs):
        self.email = normalizar_email(self.email)
        super().save(*args, **kwargs)

    def _no_grupo(self, nome):
        cache = getattr(self, "_grupos_cache", None)
        if cache is None:
            cache = set(self.groups.values_list("name", flat=True)) if self.pk else set()
            self._grupos_cache = cache
        return nome in cache

    @property
    def e_dono(self):
        """Dono vê tudo. Superusuário conta como dono."""
        return self.is_active and (self.is_superuser or self._no_grupo(GRUPO_DONO))

    @property
    def e_funcionario(self):
        """Funcionário vê só a própria agenda."""
        return self.is_active and not self.e_dono and self._no_grupo(GRUPO_FUNCIONARIO)

    @property
    def papel(self):
        if self.e_dono:
            return GRUPO_DONO
        if self.e_funcionario:
            return GRUPO_FUNCIONARIO
        return None
