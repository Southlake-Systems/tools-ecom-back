from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Profile

User = get_user_model()


@receiver(post_save, sender=User)
def ensure_profile(sender, instance, created, **kwargs):
    # Use a DB check rather than hasattr(): accessing the reverse relation on
    # an unsaved/new instance caches "missing" and would hide the profile we
    # create immediately afterwards.
    if Profile.objects.filter(user_id=instance.pk).exists():
        return

    if instance.is_superuser:
        role = Profile.Role.ADMIN
    elif instance.is_staff:
        role = Profile.Role.VIEWER
    else:
        role = Profile.Role.CUSTOMER

    Profile.objects.create(user=instance, role=role)
