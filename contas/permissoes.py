"""Controle de acesso por papel. Toda checagem acontece no backend."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied


def tem_acesso_interno(usuario):
    """Dono ou Funcionário ativo."""
    return usuario.is_authenticated and usuario.papel is not None


def dono_obrigatorio(view):
    @login_required
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not request.user.e_dono:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return _view


def equipe_obrigatoria(view):
    @login_required
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not tem_acesso_interno(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return _view


class DonoObrigatorioMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.e_dono:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class EquipeObrigatoriaMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not tem_acesso_interno(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
