import secrets

from django.utils import timezone


def generate_order_number():
    """Human-readable, collision-resistant order number.

    Phase 0 uses a random suffix. A sequential invoice counter will be added
    with the GST invoice work in a later phase.
    """
    date = timezone.now().strftime("%Y%m%d")
    return f"YS-{date}-{secrets.token_hex(4).upper()}"
