from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminRole

from ..serializers.homepage_serializer import (
    HomeSectionAdminSerializer,
    HomeSectionWriteSerializer,
)


class CreateHomeSectionView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request):
        serializer = HomeSectionWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        section = serializer.save()

        return Response(
            HomeSectionAdminSerializer(
                section, context={"request": request}
            ).data,
            status=status.HTTP_201_CREATED,
        )
