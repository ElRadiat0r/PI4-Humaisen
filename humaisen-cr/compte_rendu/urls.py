from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .api import CompteRenduViewSet
from . import views

router = DefaultRouter()
router.register("comptes-rendus", CompteRenduViewSet, basename="compte-rendu")
urlpatterns = [
    path("api/", include(router.urls)),
    path("comptes-rendus/", views.liste, name="cr-liste"),
    path("comptes-rendus/connexion/", LoginView.as_view(template_name="compte_rendu/connexion.html",
          next_page="/comptes-rendus/"), name="cr-connexion"),
    path("comptes-rendus/deconnexion/", LogoutView.as_view(next_page="/comptes-rendus/connexion/")),
    path("comptes-rendus/<int:pk>/", views.detail, name="cr-detail"),
    path("", include("config.urls")),
]
