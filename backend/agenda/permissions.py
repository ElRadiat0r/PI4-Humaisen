from rest_framework.exceptions import PermissionDenied


def is_admin(user):
    return user.role == "admin"


def own_expert(user, expert):
    return user.role == "humai" and expert.user_id == user.pk


def require_expert(user, expert):
    if not (is_admin(user) or own_expert(user, expert)):
        raise PermissionDenied("Only the expert owner or an administrator can manage this availability.")


def require_booking(user, project):
    if not (is_admin(user) or (user.role == "client" and project.owner_id == user.pk)):
        raise PermissionDenied("Only the project owner or an administrator can book this project.")
