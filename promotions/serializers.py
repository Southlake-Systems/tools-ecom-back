from rest_framework import serializers

from orders.models import Order


class CouponValidateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=50)
    payment_method = serializers.ChoiceField(
        choices=Order.PaymentMethod.choices,
        default=Order.PaymentMethod.COD,
    )
