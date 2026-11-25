"""Réaction au retrait du consentement, où qu'il soit fait (code de T3, admin Django, script) : dès qu'un dossier
sans consentement est enregistré, ses enregistrements et transcripts sont effacés et l'enregistrement en cours
est arrêté. Le module ne dépend donc pas d'un appel explicite de T3 pour respecter le retrait."""

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .commun import Project, project_allows_recording


@receiver(post_save, sender=Project, dispatch_uid="consultations.consent_withdrawn")
def project_saved(sender, instance, raw=False, **kwargs):
    if raw or project_allows_recording(instance):
        return
    from . import services

    # Après validation : le retrait est alors définitif (et relu sous verrou consultation par consultation).
    transaction.on_commit(lambda: services.on_consent_withdrawn(instance), robust=True)
