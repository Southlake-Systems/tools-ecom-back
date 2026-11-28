from rest_framework.views import APIView
from django.shortcuts import get_object_or_404
from django.db.models import Prefetch
from rest_framework.response import Response


from ..serializers.product_serializer import ProductSerializer
from ..models import Brand
from product.models.product import Product,ProductPrice,ProductImage


class GetProdByBrand(APIView):



    def get(self,request,brand_id):

        brand_obj = get_object_or_404(Brand,id=brand_id)

        product = Product.objects.filter(brand=brand_obj, is_active=True).select_related("price").prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.prefetch_related("variants"))
        )

        serializer = ProductSerializer(product, many=True, context={"request": request})


        return Response({
            "response": serializer.data
        })




