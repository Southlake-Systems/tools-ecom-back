from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination

from product.models.product import Product
from ..serializers.product_page_serializer import ProductPageSerializer


class ProductPagination(PageNumberPagination):
    page_size = 15


class ProductListView(ListAPIView):
    serializer_class = ProductPageSerializer
    pagination_class = ProductPagination

    def get_queryset(self):
        qs = (
            Product.objects
            .select_related("brand", "price", "thumbnail")
            .prefetch_related("images", "categories")
            .order_by("-id")
        )

        # Storefront sees active products only. Staff can request inactive
        # rows for the admin table with ?include_inactive=true.
        user = self.request.user
        is_staff = bool(
            user
            and user.is_authenticated
            and (user.is_staff or user.is_superuser)
        )
        include_inactive = (
            self.request.query_params.get("include_inactive") == "true"
            and is_staff
        )
        if not include_inactive:
            qs = qs.filter(is_active=True)

        return qs
