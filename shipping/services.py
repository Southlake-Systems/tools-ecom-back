from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings

from .models import DeliveryZone

TWOPLACES = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ShippingOption:
    type: str
    label: str
    fee: Decimal
    eta: str
    note: str = ""
    zone_name: str = ""
    cod_available: bool = True
    serviceable: bool = True


def option_dict(option: ShippingOption):
    return {
        "type": option.type,
        "label": option.label,
        "fee": f"{option.fee:.2f}",
        "eta": option.eta,
        "note": option.note,
        "zone_name": option.zone_name,
        "cod_available": option.cod_available,
    }


def format_eta(zone):
    if zone.eta_min_days == zone.eta_max_days:
        return f"{zone.eta_min_days} day{'s' if zone.eta_min_days != 1 else ''}"
    return f"{zone.eta_min_days}–{zone.eta_max_days} days"


def get_zone(pincode):
    for zone in DeliveryZone.objects.filter(is_active=True).order_by(
        "-priority", "name"
    ):
        if zone.matches(pincode):
            return zone
    return None


def _fee(zone, base_fee, subtotal):
    if zone.free_above and subtotal >= zone.free_above:
        return Decimal("0.00")
    return money(base_fee)


def quote_options(pincode, subtotal):
    zone = get_zone(pincode)
    if not zone:
        return []

    subtotal = Decimal(subtotal or 0)
    options = []

    if zone.local_delivery:
        options.append(
            ShippingOption(
                type="local_delivery",
                label="Local delivery",
                fee=_fee(zone, zone.local_fee, subtotal),
                eta=format_eta(zone),
                note="Delivered by the Yessare team.",
                zone_name=zone.name,
                cod_available=zone.cod_available,
            )
        )

    if zone.courier:
        options.append(
            ShippingOption(
                type="courier",
                label="Courier",
                fee=_fee(zone, zone.courier_fee, subtotal),
                eta=format_eta(zone),
                note="Courier delivery to your pincode.",
                zone_name=zone.name,
                cod_available=zone.cod_available,
            )
        )

    if zone.pickup:
        options.append(
            ShippingOption(
                type="pickup",
                label="Store pickup",
                fee=Decimal("0.00"),
                eta="Ready in 2 hours",
                note=f"Collect from {settings.STORE_NAME}, Kollam.",
                zone_name=zone.name,
                cod_available=True,
            )
        )

    return options


def get_option(pincode, subtotal, fulfillment_type):
    for option in quote_options(pincode, subtotal):
        if option.type == fulfillment_type and option.serviceable:
            return option
    raise ValueError(f"{fulfillment_type} is not available for pincode {pincode}.")
