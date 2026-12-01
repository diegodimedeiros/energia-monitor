from django.contrib import admin

from .models import EventoMedidor


@admin.register(EventoMedidor)
class EventoMedidorAdmin(admin.ModelAdmin):
    """Só leitura -- eventos são gerados pelas tasks de coleta, não cadastrados
    à mão."""
    list_display = ("medidor_id", "codigo", "severidade", "ativo", "timestamp_inicio")
    list_filter = ("severidade", "ativo")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
