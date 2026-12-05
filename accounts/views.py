from django.contrib.auth import get_user_model
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import Profile
from .permissions import IsAdminRole
from .serializers import (
    PanelTokenObtainPairSerializer,
    PanelUserCreateSerializer,
    PanelUserPasswordSerializer,
    PanelUserSerializer,
    PanelUserUpdateSerializer,
)
from .utils import get_role

User = get_user_model()


def _active_admin_count(exclude_pk=None):
    admins = User.objects.filter(is_active=True, is_staff=True)
    if exclude_pk:
        admins = admins.exclude(pk=exclude_pk)
    return (
        admins.filter(
            Q(is_superuser=True) | Q(profile__role=Profile.Role.ADMIN)
        )
        .distinct()
        .count()
    )


class PanelLoginView(TokenObtainPairView):
    serializer_class = PanelTokenObtainPairSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "staff_login"


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        return Response(
            {
                "username": user.username,
                "email": user.email,
                "role": get_role(user),
                "is_staff": bool(user.is_staff),
                "is_superuser": user.is_superuser,
            }
        )


class PanelUserListCreateView(APIView):
    """List panel users and grant panel access to a new or existing user."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        users = (
            User.objects.filter(is_staff=True)
            .select_related("profile")
            .order_by("username")
        )
        return Response(PanelUserSerializer(users, many=True).data)

    def post(self, request):
        serializer = PanelUserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            PanelUserSerializer(user).data,
            status=status.HTTP_201_CREATED,
        )


class PanelUserDetailView(APIView):
    """Change a panel user's role, profile details or active status."""

    permission_classes = [IsAdminRole]

    def patch(self, request, pk):
        user = get_object_or_404(User, pk=pk, is_staff=True)

        changing_role = "role" in request.data
        changing_active = "is_active" in request.data

        if user.pk == request.user.pk and (changing_role or changing_active):
            return Response(
                {
                    "detail": (
                        "You cannot change your own role or deactivate "
                        "your own account."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if user.is_superuser and (changing_role or changing_active):
            return Response(
                {
                    "detail": (
                        "Superuser access must be changed in Django admin, "
                        "not from this panel."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = PanelUserUpdateSerializer(user, data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        current_role = get_role(user)
        new_role = data.get("role", current_role)
        new_active = data.get("is_active", user.is_active)

        removing_admin = current_role == Profile.Role.ADMIN and (
            new_role != Profile.Role.ADMIN or not new_active
        )
        if removing_admin and _active_admin_count(exclude_pk=user.pk) == 0:
            return Response(
                {
                    "detail": (
                        "At least one active admin must remain. Promote "
                        "another user first."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "email" in data:
            user.email = data["email"]
        if "first_name" in data:
            user.first_name = data["first_name"]
        if "last_name" in data:
            user.last_name = data["last_name"]
        if changing_active:
            user.is_active = new_active
        user.save()

        if changing_role:
            profile, _created = Profile.objects.get_or_create(user=user)
            profile.role = new_role
            profile.save(update_fields=["role"])

        return Response(PanelUserSerializer(user).data)


class PanelUserPasswordView(APIView):
    """Set a new password for a panel user (including yourself)."""

    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk, is_staff=True)
        serializer = PanelUserPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["password"])
        user.save(update_fields=["password"])
        return Response({"success": True, "username": user.username})
