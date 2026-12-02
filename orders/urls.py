from django.urls import path

from .views import (
    AdminOrderDetailView,
    AdminOrderListView,
    AdminOrderShipmentView,
    AdminOrderStatusView,
    AdminReturnDetailView,
    AdminReturnListView,
    AdminShipmentEventView,
    CheckoutOptionsView,
    CheckoutQuoteView,
    OrderCancelView,
    OrderDetailView,
    OrderInvoiceView,
    OrderListCreateView,
    OrderReturnListCreateView,
)

urlpatterns = [
    path("", OrderListCreateView.as_view(), name="order-list-create"),
    path(
        "checkout/options/",
        CheckoutOptionsView.as_view(),
        name="checkout-options",
    ),
    path("checkout/quote/", CheckoutQuoteView.as_view(), name="checkout-quote"),
    path("admin/", AdminOrderListView.as_view(), name="admin-order-list"),
    path(
        "admin/returns/",
        AdminReturnListView.as_view(),
        name="admin-return-list",
    ),
    path(
        "admin/returns/<int:pk>/",
        AdminReturnDetailView.as_view(),
        name="admin-return-detail",
    ),
    path(
        "admin/<int:pk>/",
        AdminOrderDetailView.as_view(),
        name="admin-order-detail",
    ),
    path(
        "admin/<int:pk>/status/",
        AdminOrderStatusView.as_view(),
        name="admin-order-status",
    ),
    path(
        "admin/<int:pk>/shipment/",
        AdminOrderShipmentView.as_view(),
        name="admin-order-shipment",
    ),
    path(
        "admin/<int:pk>/shipment/events/",
        AdminShipmentEventView.as_view(),
        name="admin-order-shipment-events",
    ),
    path("<str:number>/", OrderDetailView.as_view(), name="order-detail"),
    path(
        "<str:number>/cancel/",
        OrderCancelView.as_view(),
        name="order-cancel",
    ),
    path(
        "<str:number>/returns/",
        OrderReturnListCreateView.as_view(),
        name="order-returns",
    ),
    path(
        "<str:number>/invoice/",
        OrderInvoiceView.as_view(),
        name="order-invoice",
    ),
]
