from django.contrib.auth import get_user_model
from django.test import TestCase

DADOS = {
    "medidor_id": "novo", "tipo": "ikron03", "nome_local": "Novo",
    "gateway_ip": "10.0.0.9", "gateway_porta": "502", "slave_id": "1", "ativo": "on",
}


class MedidorSomenteStaffTests(TestCase):
    """Cadastro grava IP/porta que o coletor passa a conectar: só staff."""

    def _login(self, staff):
        self.client.force_login(get_user_model().objects.create_user("u", password="x", is_staff=staff))

    def test_usuario_comum_nao_ve_nem_cadastra(self):
        from apps.medidores.models import Medidor

        self._login(staff=False)

        self.assertEqual(self.client.get("/medidores/").status_code, 403)
        self.assertEqual(self.client.post("/medidores/adicionar/", DADOS).status_code, 403)
        self.assertFalse(Medidor.objects.filter(medidor_id="novo").exists())

    def test_staff_cadastra(self):
        from apps.medidores.models import Medidor

        self._login(staff=True)

        self.assertEqual(self.client.get("/medidores/").status_code, 200)
        self.client.post("/medidores/adicionar/", DADOS)
        self.assertTrue(Medidor.objects.filter(medidor_id="novo").exists())

    def test_anonimo_vai_pro_login(self):
        self.assertEqual(self.client.get("/medidores/").status_code, 302)

    def test_menu_medidor_so_para_staff(self):
        self._login(staff=False)
        self.assertNotContains(self.client.get("/"), "Adicionar medidor")
