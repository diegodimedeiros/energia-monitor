import logging

from django.apps import AppConfig

logger = logging.getLogger("apps.api.middleware")


def _registrar_login_recusado(sender, credentials, request=None, **kwargs):
    """Trilha de auditoria: todo login recusado (painel interno e API pública)
    com usuário tentado e IP real. A senha nunca chega aqui (o Django a
    remove de `credentials`)."""
    from .middleware import _ip_cliente

    ip = _ip_cliente(request) if request is not None else "desconhecido"
    logger.warning("login recusado: usuario=%r ip=%s", credentials.get("username"), ip)


def _marcar_hora_do_login(sender, request, user, **kwargs):
    """Base do limite de SESSAO_MAX_HORAS do painel interno."""
    from django.utils import timezone

    if request is not None and hasattr(request, "session"):
        request.session["login_em"] = timezone.now().timestamp()


class ApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.api"
    verbose_name = "API"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_login_failed

        user_logged_in.connect(_marcar_hora_do_login, dispatch_uid="marcar_hora_do_login")

        user_login_failed.connect(_registrar_login_recusado, dispatch_uid="registrar_login_recusado")
