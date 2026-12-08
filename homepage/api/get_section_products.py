from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import HomeSection
from ..serializers.homepage_serializer import (
    HomeSectionAdminSerializer,
    HomeSectionSerializer,
)


class GetSectionProducts(APIView):
    """Public view of one active section (used by legacy section pages)."""

    def get(self, request, section_id):
        section = HomeSection.objects.filter(
            id=section_id, is_active=True
        ).first()
        if not section:
            return Response({"detail": "Section not found."}, status=404)

        serializer = HomeSectionSerializer(
            section, context={"request": request}
        )
        return Response(serializer.data)


class GetSectionAdmin(APIView):
    """Admin view of one section, including manual-selection ids."""

    def get(self, request, section_id):
        section = HomeSection.objects.filter(id=section_id).first()
        if not section:
            return Response({"detail": "Section not found."}, status=404)

        return Response(
            HomeSectionAdminSerializer(
                section, context={"request": request}
            ).data
        )
