from django import forms

from .models import Medidor


class MedidorForm(forms.ModelForm):
    class Meta:
        model = Medidor
        fields = ["medidor_id", "tipo", "nome_local", "gateway_ip", "gateway_porta", "slave_id", "tl", "ativo"]
