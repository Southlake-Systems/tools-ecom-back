# homepage/api/get_section_products.py
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import HomeSection
from ..serializers.homepage_serializer import HomeSectionSerializer


class GetSectionProducts(APIView):

    def get(self, request, section_id):
        section = get_object_or_404(HomeSection, id=section_id, is_active=True)

        serializer = HomeSectionSerializer(
            section,
            context={"request": request}
        )

        return Response(serializer.data)
