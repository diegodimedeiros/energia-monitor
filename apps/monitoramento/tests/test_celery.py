from django.test import SimpleTestCase

from core.celery import app


class CeleryAppTests(SimpleTestCase):
    def test_app_esta_configurado_com_broker_do_settings(self):
        from django.conf import settings
        self.assertEqual(app.conf.broker_url, settings.CELERY_BROKER_URL)

    def test_task_always_eager_habilitado_em_testes(self):
        self.assertTrue(app.conf.task_always_eager)
