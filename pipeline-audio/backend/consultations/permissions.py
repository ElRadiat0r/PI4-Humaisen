"""Qui voit quoi, qui fait quoi.

Voir une consultation : le client du dossier, le HumAI du rendez-vous et l'admin (is_staff). Pour tout autre
utilisateur, elle n'existe pas (404).

Agir dessus dépend du rôle :
- client : créer la consultation, voir son état, rejoindre l'appel ;
- HumAI et admin : en plus, démarrer / couper / terminer l'appel, déposer un enregistrement, lancer une
  transcription, lire les enregistrements et le transcript brut (le client ne lit que le CR validé, côté P3a).
"""

from django.db.models import Q

from .commun import Appointment
from .models import Consultation

CLIENT, HUMAI, ADMIN = "client", "humai", "admin"
ALL_ROLES = {CLIENT, HUMAI, ADMIN}
STAFF_ROLES = {HUMAI, ADMIN}  # ceux qui pilotent l'appel et lisent les données brutes


class RoleNotAllowed(Exception):
    """L'utilisateur voit la consultation mais son rôle ne permet pas cette action."""


def visible_consultations(user):
    qs = Consultation.objects.select_related("appointment", "appointment__project")
    if user.is_staff:
        return qs
    return qs.filter(Q(appointment__project__owner=user) | Q(appointment__expert=user))


def visible_appointments(user):
    qs = Appointment.objects.select_related("project")
    if user.is_staff:
        return qs
    return qs.filter(Q(project__owner=user) | Q(expert=user))


def role_of(user, consultation) -> str | None:
    """Rôle de l'utilisateur pour cette consultation. Si le HumAI est aussi le client (cas de test), HumAI l'emporte."""
    if user.is_staff:
        return ADMIN
    if consultation.appointment.expert_id == user.pk:
        return HUMAI
    if consultation.appointment.project.owner_id == user.pk:
        return CLIENT
    return None


def require_role(user, consultation, allowed) -> str:
    role = role_of(user, consultation)
    if role not in allowed:
        raise RoleNotAllowed()
    return role
