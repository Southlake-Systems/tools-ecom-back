from rest_framework.permissions import BasePermission, SAFE_METHODS

from .models import Profile
from .utils import get_role


class IsAdminOrReadOnly(BasePermission):
    """Read for everyone; write only for authenticated users with the 'admin' role."""

    message = "You need an admin role to perform this action."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and get_role(user) == Profile.Role.ADMIN
        )


class IsAdminRole(BasePermission):
    """Only panel users with the admin role (or superusers)."""

    message = "You need the admin role to manage users."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and get_role(user) == Profile.Role.ADMIN
        )


class IsPanelUser(BasePermission):
    """Any authenticated panel user (admin or viewer)."""

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (request.user.is_staff or request.user.is_superuser)
        )


class IsAdminOrPanelReadOnly(BasePermission):
    """Panel staff can read; only the admin role can write."""

    message = "You need an admin role to perform this action."

    def has_permission(self, request, view):
        user = request.user
        if not (
            user
            and user.is_authenticated
            and (user.is_staff or user.is_superuser)
        ):
            return False

        if request.method in SAFE_METHODS:
            return True

        return get_role(user) == Profile.Role.ADMIN


class IsCustomer(BasePermission):
    """Authenticated customer account (has a CustomerProfile, is not staff)."""

    message = "A customer account is required for this action."

    def has_permission(self, request, view):
        user = request.user
        if not (
            user
            and user.is_authenticated
            and not user.is_staff
            and not user.is_superuser
        ):
            return False

        from customers.models import CustomerProfile

        return CustomerProfile.objects.filter(user_id=user.pk).exists()
