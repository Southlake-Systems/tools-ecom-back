from shipping.services import (  # noqa: F401
    ShippingOption,
    get_option as _get_option,
    option_dict,
    quote_options as _quote_options,
)


def quote_options(address, subtotal):
    """Return delivery options for a saved Address."""
    return _quote_options(address.pincode, subtotal)


def get_option(address, subtotal, fulfillment_type):
    return _get_option(address.pincode, subtotal, fulfillment_type)
