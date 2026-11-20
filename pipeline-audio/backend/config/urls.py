from django.contrib import admin
from django.urls import include, path

from consultations.views import test_call_page

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("consultations.urls")),
    path("test-appel/", test_call_page, name="test-call"),  # 404 hors DEBUG
]
