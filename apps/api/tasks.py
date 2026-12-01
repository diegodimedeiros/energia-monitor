from celery import shared_task

from .models import Token


@shared_task
def podar_tokens_vencidos() -> int:
    """Apaga tokens vencidos de quem não voltou a usar a API (os usados já
    são apagados na hora pelo TokenRequiredMixin)."""
    apagados, _ = Token.vencidos().delete()
    return apagados
