from django.http import JsonResponse
from django.utils import timezone

from .models import Token


class TokenRequiredMixin:
    """Substitui LoginRequiredMixin (sessão/cookie) nas views de /api/v1/ --
    consumidas cross-origin pelo dashboard no Cloudflare Pages, onde cookie
    de sessão exige lidar com SameSite/CORS-com-credenciais sem necessidade.
    Cliente manda `Authorization: Bearer <token>` (token obtido em
    LoginAPIView). 401 JSON em vez de redirect pro /login/ -- não faz
    sentido "redirecionar" um fetch()."""

    def dispatch(self, request, *args, **kwargs):
        cabecalho = request.headers.get("Authorization", "")
        if not cabecalho.startswith("Bearer "):
            return JsonResponse({"erro": "token ausente"}, status=401)
        chave = cabecalho.removeprefix("Bearer ").strip()
        try:
            token = Token.objects.select_related("user").get(key=chave)
        except Token.DoesNotExist:
            return JsonResponse({"erro": "token inválido"}, status=401)
        if token.vencido:
            token.delete()
            return JsonResponse({"erro": "token expirado"}, status=401)
        if not token.user.is_active:
            return JsonResponse({"erro": "token inválido"}, status=401)
        agora = timezone.now()
        if agora - token.usado_em > timezone.timedelta(minutes=1):  # 1 escrita/min, não 1 por requisição
            Token.objects.filter(pk=token.pk).update(usado_em=agora)
        request.user = token.user
        return super().dispatch(request, *args, **kwargs)
