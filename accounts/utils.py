from .models import Profile


def get_role(user):
    """Return the RBAC role string for a user: 'admin', 'viewer' or 'customer'.

    Customer accounts live in the same User table as staff accounts, but are
    identified by a CustomerProfile and by never having is_staff set.

    Roles are read with a direct query rather than through the reverse
    one-to-one cache: signal receivers create the related rows after the user
    instance exists, and a cached "missing" relation would otherwise make a
    freshly-created staff or customer look role-less for the rest of the
    request.
    """
    if not user or not user.is_authenticated:
        return None

    if user.is_superuser:
        return Profile.Role.ADMIN

    if user.is_staff:
        role = (
            Profile.objects.filter(user_id=user.pk)
            .values_list("role", flat=True)
            .first()
        )
        return role or Profile.Role.VIEWER

    from customers.models import CustomerProfile

    if CustomerProfile.objects.filter(user_id=user.pk).exists():
        return Profile.Role.CUSTOMER

    role = (
        Profile.objects.filter(user_id=user.pk)
        .values_list("role", flat=True)
        .first()
    )
    return role or Profile.Role.CUSTOMER
