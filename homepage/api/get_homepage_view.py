from rest_framework.views import APIView
from rest_framework.response import Response

from ..models import HomeSection
from ..serializers.homepage_serializer import (
    HomeSectionAdminSerializer,
    HomeSectionSerializer,
)


class HomePageView(APIView):
    """Public homepage sections, or the full admin view for staff."""

    def get(self, request):
        count = int(request.query_params.get("count", 0) or 0)

        include_inactive = request.query_params.get("include_inactive") == "true"
        is_staff = bool(
            request.user
            and request.user.is_authenticated
            and (request.user.is_staff or request.user.is_superuser)
        )
        admin_view = include_inactive and is_staff

        sections = HomeSection.objects.all()
        if not admin_view:
            sections = sections.filter(is_active=True)
        sections = sections.order_by("order", "id")

        serializer_class = (
            HomeSectionAdminSerializer if admin_view else HomeSectionSerializer
        )
        serializer = serializer_class(
            sections,
            many=True,
            context={"count": count, "request": request},
        )
        return Response(serializer.data)
