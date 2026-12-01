from django.contrib import admin

from .models import Configuracao, LimiteDiagnostico, Medidor


@admin.register(Medidor)
class MedidorAdmin(admin.ModelAdmin):
    list_display = ("medidor_id", "tipo", "nome_local", "gateway_ip", "ativo")
    list_filter = ("tipo", "ativo")


@admin.register(Configuracao)
class ConfiguracaoAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Configuracao.objects.exists()


@admin.register(LimiteDiagnostico)
class LimiteDiagnosticoAdmin(admin.ModelAdmin):
    list_display = ("medidor_id", "tensao_nominal_fn", "desbal_corrente_max_pct", "fp_min", "transformador_kva_nominal")
