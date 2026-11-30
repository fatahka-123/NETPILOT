from importlib import import_module

from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from apps.core.metrics import metrics
from apps.core.views import health

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("health/", health, name="health"),
    path("metrics/", metrics, name="metrics"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]

# Every NetPilot module exposes its API under /api/v1/<module>/
for app in settings.NETPILOT_APPS:
    label = app.split(".")[-1]
    try:
        import_module(f"{app}.urls")
    except ModuleNotFoundError:
        continue
    urlpatterns.append(path(f"api/v1/{label}/", include(f"{app}.urls")))
