from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import HomeSection
from ..serializers.create_homepage_serializer import HomeSectionWriteSerializer
from ..serializers.homepage_serializer import HomeSectionAdminSerializer


class UpdateSection(APIView):
    def patch(self, request, section_id):
        section = get_object_or_404(HomeSection, id=section_id)
        serializer = HomeSectionWriteSerializer(
            section, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(
            HomeSectionAdminSerializer(
                section, context={"request": request}
            ).data
        )
