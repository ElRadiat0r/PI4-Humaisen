
from rest_framework.permissions import BasePermission


class IsClient(BasePermission):
    """Autorise uniquement les utilisateurs ayant le rôle Client."""

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role == "client"
        )


class IsHumai(BasePermission):
    """Autorise uniquement les utilisateurs ayant le rôle HumAI."""

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role == "humai"
        )


class IsAdmin(BasePermission):
    """Autorise uniquement les administrateurs."""

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role == "admin"
        )


class IsClientOrHumai(BasePermission):
    """Autorise les Clients et les HumAI."""

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role in ["client", "humai"]
        )
