import re

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from .services import get_zone, option_dict, quote_options


class ServiceabilityView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        pincode = (request.query_params.get("pincode") or "").strip()
        if not re.fullmatch(r"\d{6}", pincode):
            return Response(
                {"detail": "Enter a valid 6-digit pincode."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subtotal = request.query_params.get("subtotal") or "0"
        zone = get_zone(pincode)
        options = quote_options(pincode, subtotal)

        return Response(
            {
                "pincode": pincode,
                "serviceable": bool(options),
                "zone": (
                    {
                        "name": zone.name,
                        "eta_min_days": zone.eta_min_days,
                        "eta_max_days": zone.eta_max_days,
                        "cod_available": zone.cod_available,
                    }
                    if zone
                    else None
                ),
                "options": [option_dict(option) for option in options],
            }
        )
