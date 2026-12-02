from django.urls import path

from .views import (
    ProductReviewCreateView,
    ProductReviewEligibilityView,
    ProductReviewListView,
)

urlpatterns = [
    path(
        "products/<int:product_id>/",
        ProductReviewListView.as_view(),
        name="product-reviews",
    ),
    path(
        "products/<int:product_id>/eligibility/",
        ProductReviewEligibilityView.as_view(),
        name="product-review-eligibility",
    ),
    path(
        "products/<int:product_id>/create/",
        ProductReviewCreateView.as_view(),
        name="product-review-create",
    ),
]
