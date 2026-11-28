from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from accounts.permissions import IsCustomer

from .models import Address, CustomerProfile
from .serializers import AddressSerializer, CustomerProfileSerializer

User = get_user_model()


def _issue_customer_tokens(user):
    refresh = RefreshToken.for_user(user)
    refresh["role"] = "customer"
    refresh["is_staff"] = False
    refresh["email"] = user.email
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
    }


def _unique_username(email):
    base = email[:150]
    candidate = base
    suffix = 1
    while User.objects.filter(username=candidate).exists():
        suffix += 1
        suffix_text = f"-{suffix}"
        candidate = f"{base[: 150 - len(suffix_text)]}{suffix_text}"
    return candidate


class GoogleLoginView(APIView):
    """Exchange a Google ID token for a customer JWT pair.

    The storefront uses Google Identity Services and posts the resulting
    credential here. Customer accounts are always non-staff.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "customer_login"

    def post(self, request):
        credential = request.data.get("credential")
        if not credential:
            return Response(
                {"detail": "Google credential is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        client_id = getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "")
        if not client_id:
            return Response(
                {"detail": "Google login is not configured on the server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        try:
            payload = id_token.verify_oauth2_token(
                credential,
                google_requests.Request(),
                audience=client_id,
            )
        except Exception:
            return Response(
                {"detail": "Invalid Google credential."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if payload.get("iss") not in (
            "accounts.google.com",
            "https://accounts.google.com",
        ):
            return Response(
                {"detail": "Invalid Google token issuer."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        email = (payload.get("email") or "").strip().lower()
        if not email or not payload.get("email_verified"):
            return Response(
                {"detail": "A verified Google email is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            # Prefer the stable Google subject id: a customer may change their
            # Google email without losing their order history.
            existing_profile = (
                CustomerProfile.objects.select_related("user")
                .filter(google_sub=payload.get("sub"))
                .first()
                if payload.get("sub")
                else None
            )
            user = (
                existing_profile.user
                if existing_profile
                else User.objects.filter(email__iexact=email).first()
            )

            if user and (user.is_staff or user.is_superuser):
                return Response(
                    {
                        "detail": (
                            "This email belongs to a staff account. "
                            "Use the admin login instead."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            if not user:
                user = User.objects.create(
                    username=_unique_username(email),
                    email=email,
                    first_name=(payload.get("given_name") or "")[:150],
                    last_name=(payload.get("family_name") or "")[:150],
                    is_staff=False,
                    is_active=True,
                )
                user.set_unusable_password()
                user.save(update_fields=["password"])

            profile, _ = CustomerProfile.objects.get_or_create(user=user)
            profile.google_sub = payload.get("sub") or profile.google_sub
            profile.full_name = payload.get("name") or profile.full_name
            profile.avatar_url = payload.get("picture") or profile.avatar_url
            profile.save(
                update_fields=["google_sub", "full_name", "avatar_url", "updated_at"]
            )

        tokens = _issue_customer_tokens(user)
        return Response(
            {
                **tokens,
                "customer": CustomerProfileSerializer(profile).data,
            },
            status=status.HTTP_200_OK,
        )


class CustomerRefreshView(TokenRefreshView):
    """Refresh a customer access token."""


class CustomerMeView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        profile = request.user.customer_profile
        return Response(CustomerProfileSerializer(profile).data)


class CustomerProfileUpdateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def patch(self, request):
        profile = request.user.customer_profile
        serializer = CustomerProfileSerializer(
            profile, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class AddressListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        profile = request.user.customer_profile
        serializer = AddressSerializer(
            profile.addresses.all(), many=True
        )
        return Response({"response": serializer.data})

    def post(self, request):
        profile = request.user.customer_profile
        serializer = AddressSerializer(
            data=request.data, context={"customer": profile}
        )
        serializer.is_valid(raise_exception=True)
        address = serializer.save()
        return Response(
            AddressSerializer(address).data, status=status.HTTP_201_CREATED
        )


class AddressDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def _get_address(self, request, pk):
        profile = request.user.customer_profile
        return Address.objects.filter(pk=pk, customer=profile).first()

    def get(self, request, pk):
        address = self._get_address(request, pk)
        if not address:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(AddressSerializer(address).data)

    def patch(self, request, pk):
        address = self._get_address(request, pk)
        if not address:
            return Response(status=status.HTTP_404_NOT_FOUND)

        serializer = AddressSerializer(
            address,
            data=request.data,
            partial=True,
            context={"customer": request.user.customer_profile},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        address = self._get_address(request, pk)
        if not address:
            return Response(status=status.HTTP_404_NOT_FOUND)

        was_default = address.is_default
        address.delete()

        if was_default:
            replacement = (
                request.user.customer_profile.addresses.order_by("-updated_at").first()
            )
            if replacement:
                replacement.is_default = True
                replacement.save(update_fields=["is_default"])

        return Response(status=status.HTTP_204_NO_CONTENT)


class AddressSetDefaultView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request, pk):
        address = Address.objects.filter(
            pk=pk, customer=request.user.customer_profile
        ).first()
        if not address:
            return Response(status=status.HTTP_404_NOT_FOUND)

        address.is_default = True
        address.save(update_fields=["is_default"])
        return Response(AddressSerializer(address).data)
