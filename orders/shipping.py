from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings

from .services import money


@dataclass(frozen=True)
class ShippingOption:
    type: str
    label: str
    fee: Decimal
    eta: str
    serviceable: bool = True
    note: str = ""


def _local_prefixes():
    raw = getattr(settings, "LOCAL_DELIVERY_PINCODE_PREFIXES", "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def is_local_delivery_serviceable(pincode):
    return any((pincode or "").startswith(prefix) for prefix in _local_prefixes())


def quote_options(address, subtotal):
    """Return the Phase 1 delivery options for an address.

    Courier is a flat provisional rate until Phase 3 adds carrier quotes
    based on weight and dimensions.
    """
    subtotal = Decimal(subtotal or 0)
    options = []

    if is_local_delivery_serviceable(address.pincode):
        fee = (
            Decimal("0.00")
            if subtotal >= settings.LOCAL_DELIVERY_FREE_ABOVE
            else settings.LOCAL_DELIVERY_FEE
        )
        options.append(
            ShippingOption(
                type="local_delivery",
                label="Local delivery",
                fee=money(fee),
                eta="1–2 days",
                note="Delivered by the Yessare team.",
            )
        )

    courier_fee = (
        Decimal("0.00")
        if subtotal >= settings.COURIER_FREE_ABOVE
        else settings.COURIER_FLAT_FEE
    )
    options.append(
        ShippingOption(
            type="courier",
            label="Courier",
            fee=money(courier_fee),
            eta="3–6 days",
            note="Flat estimate until carrier rates are connected.",
        )
    )

    options.append(
        ShippingOption(
            type="pickup",
            label="Store pickup",
            fee=Decimal("0.00"),
            eta="Ready in 2 hours",
            note="Collect from Yessare Tools, Kollam.",
        )
    )

    return options


def get_option(address, subtotal, fulfillment_type):
    for option in quote_options(address, subtotal):
        if option.type == fulfillment_type and option.serviceable:
            return option
    raise ValueError(
        f"{fulfillment_type} is not available for pincode {address.pincode}."
    )
