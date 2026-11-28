from django.urls import path

from .views import OrderCancelView, OrderDetailView, OrderListView

urlpatterns = [
    path("", OrderListView.as_view(), name="order-list"),
    path("<str:number>/", OrderDetailView.as_view(), name="order-detail"),
    path("<str:number>/cancel/", OrderCancelView.as_view(), name="order-cancel"),
]
