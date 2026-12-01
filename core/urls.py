"""URL configuration for core project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from .views import (
    AlvoView,
    ExportView,
    HomeView,
    MedidorAdicionarView,
    MedidorEditarView,
    MedidorListaView,
    SerieTemporalDataView,
    StatusView,
    WebhookAdicionarView,
    WebhookTestarView,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('login/', auth_views.LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('', HomeView.as_view(), name='home'),
    path('dashboard/', StatusView.as_view(), name='status'),
    path('dashboard/<slug:medidor_id>/', StatusView.as_view(), name='status_medidor'),
    path('dashboard/<slug:medidor_id>/serie/', SerieTemporalDataView.as_view(), name='serie_temporal_data'),
    path('export/', ExportView.as_view(), name='export'),
    path('export/alvo/', AlvoView.as_view(), name='export_alvo'),
    path('medidores/', MedidorListaView.as_view(), name='medidor_lista'),
    path('medidores/adicionar/', MedidorAdicionarView.as_view(), name='medidor_adicionar'),
    path('medidores/<int:pk>/editar/', MedidorEditarView.as_view(), name='medidor_editar'),
    path('webhook/adicionar/', WebhookAdicionarView.as_view(), name='webhook_adicionar'),
    path('webhook/testar/', WebhookTestarView.as_view(), name='webhook_testar'),
    path('api/v1/', include('apps.api.urls')),
]
