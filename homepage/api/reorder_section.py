from django.db import transaction
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import HomeSection


class ReorderSections(APIView):
    def patch(self, request):
        items = request.data.get("sections", [])
        if not isinstance(items, list):
            return Response({"detail": "sections must be a list."}, status=400)

        with transaction.atomic():
            for item in items:
                section_id = item.get("id")
                order = item.get("order")
                if section_id is None or order is None:
                    continue
                HomeSection.objects.filter(id=section_id).update(order=order)

        return Response({"message": "updated"})
