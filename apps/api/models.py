import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone


class Token(models.Model):
    """Token de acesso à API pública (/api/v1/) -- consumida cross-origin
    pelo dashboard hospedado no Cloudflare Pages, onde sessão/cookie do
    Django dá dor de cabeça de CORS/SameSite (ver apps.api.auth). 1 token
    por usuário. Vence em TOKEN_VALIDADE_HORAS desde o login ou em
    TOKEN_INATIVIDADE_MINUTOS sem uso, o que vier primeiro. Dentro da validade,
    LoginAPIView reaproveita o token (logar de novo não derruba uma sessão
    aberta em outro dispositivo/aba); vencido, ele é apagado e o login seguinte
    gera chave nova -- a rotação acontece sozinha."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_token")
    key = models.CharField(max_length=64, unique=True, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)
    usado_em = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "api_tokens"

    def save(self, *args, **kwargs):
        if not self.key:
            self.key = secrets.token_hex(32)
        super().save(*args, **kwargs)

    @staticmethod
    def _limites():
        agora = timezone.now()
        return (agora - timezone.timedelta(hours=settings.TOKEN_VALIDADE_HORAS),
                agora - timezone.timedelta(minutes=settings.TOKEN_INATIVIDADE_MINUTOS))

    @classmethod
    def vencidos(cls):
        criado_antes, usado_antes = cls._limites()
        return cls.objects.filter(models.Q(criado_em__lt=criado_antes) | models.Q(usado_em__lt=usado_antes))

    @property
    def vencido(self):
        criado_antes, usado_antes = self._limites()
        return self.criado_em < criado_antes or self.usado_em < usado_antes

    def __str__(self):
        return f"token de {self.user}"
