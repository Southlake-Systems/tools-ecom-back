from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .utils import get_role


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
