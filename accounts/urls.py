from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    MeView,
    PanelLoginView,
    PanelUserDetailView,
    PanelUserListCreateView,
    PanelUserPasswordView,
)

urlpatterns = [
    path("login/", PanelLoginView.as_view(), name="panel-login"),
    path("refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("me/", MeView.as_view(), name="panel-me"),
    path("users/", PanelUserListCreateView.as_view(), name="panel-users"),
    path("users/<int:pk>/", PanelUserDetailView.as_view(), name="panel-user-detail"),
    path(
        "users/<int:pk>/password/",
        PanelUserPasswordView.as_view(),
        name="panel-user-password",
    ),
]
