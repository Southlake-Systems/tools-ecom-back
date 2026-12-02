from django.urls import path

from .views import (
    CartItemCreateView,
    CartItemDetailView,
    CartValidateView,
    CartView,
)

urlpatterns = [
    path("", CartView.as_view(), name="cart"),
    path("items/", CartItemCreateView.as_view(), name="cart-item-create"),
    path("items/<int:pk>/", CartItemDetailView.as_view(), name="cart-item-detail"),
    path("validate/", CartValidateView.as_view(), name="cart-validate"),
]
