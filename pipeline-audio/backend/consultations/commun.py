"""Seul point d'entrée du module vers le modèle commun (Project, Appointment, Artifact, AuditEvent).

Aujourd'hui ces modèles viennent de `commun_provisoire` (stubs). Quand T3 livre les vrais :
1. changer les imports ci-dessous et APPOINTMENT_MODEL ;
2. adapter `project_allows_recording()` à la forme réelle des consentements ;
3. régénérer les migrations de `consultations` (rien n'est encore en production) ;
4. supprimer l'app `commun_provisoire`.
Le reste du module n'importe que depuis ce fichier.
"""

from commun_provisoire.models import Appointment, Artifact, AuditEvent, Project, record_audit

# Cible de la clé étrangère Consultation.appointment (chaîne « app_label.Model »).
APPOINTMENT_MODEL = "commun_provisoire.Appointment"

__all__ = [
    "APPOINTMENT_MODEL",
    "Appointment",
    "Artifact",
    "AuditEvent",
    "Project",
    "project_allows_recording",
    "record_audit",
]


def project_allows_recording(project) -> bool:
    """Le dossier autorise-t-il l'enregistrement ? Seul endroit qui lit le consentement.

    Aujourd'hui : un booléen sur le dossier (consentement du client). Le consentement du HumAI
    est aussi requis pour enregistrer une conversation à deux : sa forme est à fixer avec T3
    (voir docs/pipeline-audio.md, « Ce qui dépend des autres »).
    """
    return bool(project.recording_consent)
