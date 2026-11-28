from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import CustomerProfile

User = get_user_model()


@receiver(post_save, sender=User)
def ensure_customer_profile(sender, instance, created, **kwargs):
    """Every non-staff account gets a customer profile.

    Staff accounts use the panel Profile/RBAC model and must not be treated as
    storefront customers.
    """
    if instance.is_staff or instance.is_superuser:
        return

    if CustomerProfile.objects.filter(user_id=instance.pk).exists():
        return

    full_name = f"{instance.first_name} {instance.last_name}".strip()
    CustomerProfile.objects.create(
        user=instance,
        full_name=full_name,
        avatar_url="",
    )
