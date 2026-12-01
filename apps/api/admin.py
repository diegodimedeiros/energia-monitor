from django.contrib import admin

from .models import Token


@admin.register(Token)
class TokenAdmin(admin.ModelAdmin):
    """Só leitura -- token é gerado por LoginAPIView (get_or_create), não
    cadastrado à mão. Existe aqui só pra poder revogar (deletar) um token
    comprometido sem precisar de shell."""
    list_display = ("user", "key", "criado_em")
    readonly_fields = ("key", "criado_em")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
