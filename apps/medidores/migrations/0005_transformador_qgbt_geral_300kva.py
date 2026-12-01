"""Cadastra o transformador de 300 kVA que alimenta o QGBT Geral (confirmado
pelo cliente por e-mail em 2026-09-19) -- referências de carregamento ficam
150/210 kVA no total e 50/70 kVA por fase (carga equilibrada)."""
from django.db import migrations


def cadastrar(apps, schema_editor):
    LimiteDiagnostico = apps.get_model("medidores", "LimiteDiagnostico")
    Medidor = apps.get_model("medidores", "Medidor")
    if not Medidor.objects.filter(medidor_id="qgbt-geral").exists():
        return
    LimiteDiagnostico.objects.update_or_create(
        medidor_id="qgbt-geral", defaults={"transformador_kva_nominal": 300.0},
    )


def reverter(apps, schema_editor):
    LimiteDiagnostico = apps.get_model("medidores", "LimiteDiagnostico")
    LimiteDiagnostico.objects.filter(medidor_id="qgbt-geral").update(transformador_kva_nominal=None)


class Migration(migrations.Migration):

    dependencies = [
        ("medidores", "0004_limitediagnostico_carregamento_alerta_pu_and_more"),
    ]

    operations = [
        migrations.RunPython(cadastrar, reverter),
    ]
