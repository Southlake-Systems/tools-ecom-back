import re

from rest_framework import serializers

from .models import Address, CustomerProfile


class CustomerProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = CustomerProfile
        fields = [
            "id",
            "email",
            "username",
            "full_name",
            "phone",
            "phone_verified",
            "avatar_url",
            "created_at",
        ]
        read_only_fields = ["id", "phone_verified", "avatar_url", "created_at"]


class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = [
            "id",
            "label",
            "contact_name",
            "phone",
            "line1",
            "line2",
            "landmark",
            "city",
            "state",
            "pincode",
            "country",
            "latitude",
            "longitude",
            "is_default",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_pincode(self, value):
        if not re.fullmatch(r"\d{6}", value or ""):
            raise serializers.ValidationError(
                "Enter a valid 6-digit Indian pincode."
            )
        return value

    def validate_phone(self, value):
        digits = re.sub(r"[^\d]", "", value or "")
        if len(digits) < 10 or len(digits) > 15:
            raise serializers.ValidationError("Enter a valid phone number.")
        return value

    def create(self, validated_data):
        customer = self.context["customer"]
        with_default = validated_data.get("is_default") or not customer.addresses.exists()

        if with_default:
            validated_data["is_default"] = True
            customer.addresses.update(is_default=False)

        return Address.objects.create(customer=customer, **validated_data)

    def update(self, instance, validated_data):
        make_default = validated_data.get("is_default")

        if make_default:
            instance.customer.addresses.exclude(pk=instance.pk).update(
                is_default=False
            )

        for field, value in validated_data.items():
            setattr(instance, field, value)

        instance.save()
        return instance
