from django.urls import path

from .views import (
    AddressDetailView,
    AddressListCreateView,
    AddressSetDefaultView,
    CustomerMeView,
    CustomerProfileUpdateView,
    CustomerRefreshView,
    GoogleLoginView,
)

urlpatterns = [
    path("auth/google/", GoogleLoginView.as_view(), name="customer-google-login"),
    path("auth/refresh/", CustomerRefreshView.as_view(), name="customer-refresh"),
    path("me/", CustomerMeView.as_view(), name="customer-me"),
    path(
        "me/update/",
        CustomerProfileUpdateView.as_view(),
        name="customer-me-update",
    ),
    path(
        "addresses/",
        AddressListCreateView.as_view(),
        name="customer-addresses",
    ),
    path(
        "addresses/<int:pk>/",
        AddressDetailView.as_view(),
        name="customer-address-detail",
    ),
    path(
        "addresses/<int:pk>/default/",
        AddressSetDefaultView.as_view(),
        name="customer-address-default",
    ),
]
