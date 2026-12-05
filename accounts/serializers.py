from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import Profile
from .utils import get_role

User = get_user_model()


class PanelTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Staff-only login.

    Customers authenticate through /customer/auth/google/ and must never be
    able to obtain an admin-panel token from this endpoint.
    """

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = get_role(user)
        token["is_staff"] = bool(user.is_staff)
        token["username"] = user.username
        return token

    def validate(self, attrs):
        data = super().validate(attrs)

        if not (self.user.is_staff or self.user.is_superuser):
            raise AuthenticationFailed("Staff access only.")

        data["username"] = self.user.username
        data["role"] = get_role(self.user)
        data["is_staff"] = bool(self.user.is_staff)
        data["is_superuser"] = self.user.is_superuser
        return data


class PanelUserSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "is_active",
            "is_staff",
            "is_superuser",
            "role",
            "last_login",
            "date_joined",
        ]

    def get_role(self, obj):
        return get_role(obj)

    def get_full_name(self, obj):
        name = f"{obj.first_name} {obj.last_name}".strip()
        return name or obj.username


class PanelUserCreateSerializer(serializers.Serializer):
    """Create a panel user, or grant panel access to an existing customer.

    If the email already belongs to a non-staff user (for example a Google
    customer), that account is promoted to staff and gets a panel password
    instead of creating a duplicate account.
    """

    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_blank=True)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True)
    role = serializers.ChoiceField(
        choices=[Profile.Role.ADMIN, Profile.Role.VIEWER],
        default=Profile.Role.VIEWER,
    )

    def validate_password(self, value):
        try:
            password_validation.validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value

    def validate(self, attrs):
        email = (attrs.get("email") or "").strip()
        username = attrs["username"].strip()

        if not username:
            raise serializers.ValidationError(
                {"username": "A username is required."}
            )

        existing_by_email = None
        if email:
            existing_by_email = User.objects.filter(email__iexact=email).first()
            if existing_by_email and existing_by_email.is_staff:
                raise serializers.ValidationError(
                    {
                        "email": (
                            "This email already has panel access. "
                            "Edit that user's role instead."
                        )
                    }
                )

        existing_by_username = User.objects.filter(
            username__iexact=username
        ).first()
        if (
            existing_by_username
            and existing_by_username.is_staff
            and existing_by_username is not existing_by_email
        ):
            raise serializers.ValidationError(
                {"username": "This username is already in use."}
            )

        return attrs

    def create(self, validated_data):
        email = (validated_data.get("email") or "").strip()
        username = validated_data["username"].strip()
        password = validated_data["password"]
        role = validated_data.get("role", Profile.Role.VIEWER)

        user = None
        if email:
            user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User.objects.filter(username__iexact=username).first()

        if user is not None:
            # Promote an existing customer account rather than duplicating it.
            user.is_staff = True
            user.is_active = True
            user.set_password(password)
            if email and not user.email:
                user.email = email
            if validated_data.get("first_name"):
                user.first_name = validated_data["first_name"]
            if validated_data.get("last_name"):
                user.last_name = validated_data["last_name"]
            user.save()
        else:
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=validated_data.get("first_name", ""),
                last_name=validated_data.get("last_name", ""),
                is_staff=True,
            )

        profile, _created = Profile.objects.get_or_create(user=user)
        profile.role = role
        profile.save(update_fields=["role"])
        return user


class PanelUserUpdateSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False, allow_blank=True)
    first_name = serializers.CharField(
        max_length=150, required=False, allow_blank=True
    )
    last_name = serializers.CharField(
        max_length=150, required=False, allow_blank=True
    )
    role = serializers.ChoiceField(
        choices=[Profile.Role.ADMIN, Profile.Role.VIEWER],
        required=False,
    )
    is_active = serializers.BooleanField(required=False)

    def validate_email(self, value):
        value = (value or "").strip()
        if not value:
            return value
        duplicate = User.objects.filter(email__iexact=value).exclude(
            pk=self.instance.pk
        )
        if duplicate.exists():
            raise serializers.ValidationError(
                "Another account already uses this email."
            )
        return value


class PanelUserPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)

    def validate_password(self, value):
        try:
            password_validation.validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value
