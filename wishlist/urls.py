from django.urls import path

from .views import WishlistItemView, WishlistToggleView, WishlistView

urlpatterns = [
    path("", WishlistView.as_view(), name="wishlist"),
    path("toggle/", WishlistToggleView.as_view(), name="wishlist-toggle"),
    path("items/<int:pk>/", WishlistItemView.as_view(), name="wishlist-item"),
]
