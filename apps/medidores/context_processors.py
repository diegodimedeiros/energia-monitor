from .models import Medidor


def medidores_ativos(request):
    """Disponibiliza os medidores ativos pra qualquer template -- usado pelo
    dropdown "Dashboards" do menu (templates/base.html)."""
    return {"medidores_ativos": Medidor.objects.filter(ativo=True).order_by("nome_local")}
