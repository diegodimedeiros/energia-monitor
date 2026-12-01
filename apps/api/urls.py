from django.urls import path

from . import views

urlpatterns = [
    path("login/", views.LoginAPIView.as_view(), name="api_login"),
    path("home/", views.HomeAPIView.as_view(), name="api_home"),
    path("medidores/<slug:medidor_id>/status/", views.StatusAPIView.as_view(), name="api_status"),
    path("export/opcoes/", views.ExportOpcoesAPIView.as_view(), name="api_export_opcoes"),
    path("export/", views.ExportAPIView.as_view(), name="api_export"),
    path("alvo/", views.AlvoAPIView.as_view(), name="api_alvo"),
    path("medidores/<slug:medidor_id>/serie/", views.SerieTemporalAPIView.as_view(), name="api_serie"),
]
