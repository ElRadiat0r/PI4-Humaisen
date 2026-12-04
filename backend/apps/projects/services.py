
"""Règles métier du cycle de vie d'un Dossier Projet.

P3 et P5 doivent utiliser change_status() pour modifier le statut.
"""

from rest_framework.exceptions import ValidationError
from django.db import transaction
from .models import Project

from .choices import ProjectStatus as S


ALLOWED_TRANSITIONS = {
    S.DRAFT: {S.SUBMITTED, S.CANCELLED},
    S.SUBMITTED: {S.MATCHED, S.CANCELLED},
    S.MATCHED: {S.SCHEDULED, S.SUBMITTED, S.CANCELLED},
    S.SCHEDULED: {S.IN_PROGRESS, S.MATCHED, S.CANCELLED},
    S.IN_PROGRESS: {S.DELIVERED, S.CANCELLED},
    S.DELIVERED: {S.CLOSED, S.IN_PROGRESS},
    S.CLOSED: set(),
    S.CANCELLED: set(),
}

EDITABLE_STATUSES = {S.DRAFT}
DELETABLE_STATUSES = {S.DRAFT, S.CANCELLED}
FROZEN_STATUSES = {S.CLOSED, S.CANCELLED}

MIN_DESCRIPTION_LENGTH = 20


def can_transition(current: str, new: str) -> bool:
    """Vérifie si une transition de statut est autorisée."""
    return new in ALLOWED_TRANSITIONS.get(current, set())


def change_status(project, new_status: str):
    """Modifie et enregistre le statut si la transition est autorisée."""
    if not can_transition(project.status, new_status):
        raise ValidationError(
            {"status": f"Transition impossible : {project.status} → {new_status}."}
        )

    project.status = new_status
    project.save(update_fields=["status", "updated_at"])

    return project


def submit_project(project):
    """Soumet un dossier après vérification des prérequis."""

    errors = {}

    if len(project.description.strip()) < MIN_DESCRIPTION_LENGTH:
        errors["description"] = (
            f"La description doit contenir au moins "
            f"{MIN_DESCRIPTION_LENGTH} caractères."
        )

    if not project.consent_data_processing:
        errors["consent_data_processing"] = (
            "Le consentement au traitement des données est obligatoire "
            "pour soumettre le dossier."
        )

    if errors:
        raise ValidationError(errors)

    return change_status(project, S.SUBMITTED)


@transaction.atomic
def cancel_project(project):
    """Annule un dossier si son statut actuel le permet."""
    project = Project.objects.select_for_update().get(pk=project.pk)
    if project.appointments.filter(status="confirmed").exists():
        raise ValidationError({"status": "Cancel the active appointment before cancelling this project."})
    return change_status(project, S.CANCELLED)
