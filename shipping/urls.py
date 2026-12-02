from django.urls import path

from .views import ServiceabilityView

urlpatterns = [
    path("serviceability/", ServiceabilityView.as_view(), name="serviceability"),
]
