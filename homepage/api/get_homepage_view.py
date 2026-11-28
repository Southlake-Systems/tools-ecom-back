from rest_framework.views import APIView
from rest_framework.response import Response
from ..models import HomeSection
from ..serializers.homepage_serializer import HomeSectionSerializer


class HomePageView(APIView):

    def get(self, request):
        count = int(request.query_params.get('count', 0))  # FIX

        sections = HomeSection.objects.all()
        include_inactive = request.query_params.get("include_inactive") == "true"
        if not (
            include_inactive
            and request.user.is_authenticated
            and request.user.is_staff
        ):
            sections = sections.filter(is_active=True)
        sections = sections.order_by("order")

        serializer = HomeSectionSerializer(
            sections,
            many=True,
            context={"count": count,"request": request}  # PASS count  
        )

        return Response(serializer.data)