"""Opérations atomiques : état courant, historique et notification enregistrés ensemble."""
from copy import deepcopy
from datetime import timedelta
from datetime import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from consultations import services as audio
from consultations.commun import Project, project_allows_recording, record_audit
from consultations.models import Consultation

from . import adaptateurs, cycle
from .clients import IncidentService
from .generation import generer
from .metier import ErreurMetier, exporter_dossier
from .models import CompteRendu, Evenement, LiaisonDossier
from .schemas import QuestionTraitee, Transcript


def visibles(user):
    if not user.is_authenticated:
        return CompteRendu.objects.none()
    return CompteRendu.objects.filter(
        Q(liaison__expert=user, liaison__consultation__appointment__expert=user)
        | Q(liaison__consultation__appointment__project__owner=user, statut="publie")
    ).select_related("liaison__consultation__appointment__project", "liaison__expert")


def _expert(liaison, user):
    if (not user.is_authenticated or not user.is_active or user.pk != liaison.expert_id
            or user.pk != liaison.consultation.appointment.expert_id):
        raise ErreurMetier("acces_refuse", "Seul le HumAI responsable peut effectuer cette action.", 403)


def _liaison(pk):
    return LiaisonDossier.objects.select_for_update(of=("self",)).select_related(
        "consultation__appointment__project").get(pk=pk)


def _conserver(cr, document, user, action):
    cr.document = deepcopy(document)
    cr.statut, cr.revision = document["statut"], document["revision"]
    cr.save()
    Evenement.objects.create(compte_rendu=cr, acteur=user, action=action, document=deepcopy(document))
    record_audit(user, f"compte_rendu.{action}", cr, version=cr.version, revision=cr.revision)
    return cr


def creer(consultation_id, user):
    # Contrôle avant lecture du transcript et avant tout appel externe.
    consultation = Consultation.objects.select_related("appointment__project").filter(
        pk=consultation_id, appointment__expert=user).first()
    if not consultation:
        raise ErreurMetier("introuvable", "Consultation introuvable.", 404)
    liaison_id = LiaisonDossier.objects.filter(consultation=consultation).values_list("pk", flat=True).first()
    if not liaison_id:
        raise ErreurMetier("liaison_manquante", "La plateforme doit configurer le lien avec le dossier.", 409)
    with transaction.atomic():
        liaison = _liaison(liaison_id)
        _expert(liaison, user)
        existant = liaison.comptes_rendus.order_by("-version").first()
        if existant:
            return existant, False
        project = Project.objects.select_for_update().get(pk=consultation.appointment.project_id)
        if not project_allows_recording(project):
            raise ErreurMetier("consentement_absent", "Le transcript n'est pas accessible sans consentement.", 403)
        try:
            document = audio.load_transcript(consultation)
        except (OSError, ValueError):
            raise IncidentService("audio", "transcript_illisible", 502) from None
        if document is None:
            raise ErreurMetier("transcript_absent", "La transcription de cette consultation n'est pas disponible.", 409)
        try:
            transcript = Transcript.model_validate(document)
        except ValueError:
            raise IncidentService("audio", "transcript_invalide", 502) from None
        if (str(transcript.consultation_id) != str(consultation.pk)
                or str(transcript.project_id) != str(project.pk)
                or str(transcript.appointment_id) != str(consultation.appointment_id)):
            raise IncidentService("audio", "transcript_mauvaise_consultation", 502)
        questions = [QuestionTraitee.model_validate(q).model_dump() for q in liaison.questions_traitees]
        if not questions or len({q["question_id"] for q in questions}) != len(questions):
            raise ErreurMetier("questions_invalides", "La liaison doit contenir des questions distinctes.", 409)
        dossier = adaptateurs.contexte_dossier(liaison, project)
        with adaptateurs.services_generation(liaison) as (kb, ia):
            contenu, sources, trace = generer(document, dossier, liaison.question, connaissances=kb, passerelle=ia)
        record_audit(user, "consultation.transcript_read", consultation, version=transcript.version, usage="compte_rendu")
        cr = CompteRendu.objects.create(liaison=liaison)
        etat = dict(id=cr.pk, dossier_id=liaison.dossier_id, consultation_id=str(consultation.pk),
                    echange_id=liaison.echange_id, version=1, revision=1, remplace_cr_id=None, statut="brouillon",
                    auteur_humai_id=liaison.humai_dossier_id, valide_par=None, valide_le=None, publie_le=None,
                    questions_traitees=questions, contenu=contenu, sources=sources, trace=trace)
        return _conserver(cr, etat, user, "generation"), True


def agir(cr_id, user, action, revision, *, contenu=None, questions=None, confirme=False):
    accessible = visibles(user).filter(pk=cr_id).first()
    if not accessible:
        raise ErreurMetier("introuvable", "Compte rendu introuvable.", 404)
    with transaction.atomic():
        liaison = _liaison(accessible.liaison_id)
        _expert(liaison, user)
        cr = CompteRendu.objects.get(pk=cr_id)
        acteur = liaison.humai_dossier_id
        if action == "correction":
            etat = cycle.corriger(cr.document, acteur, revision, contenu, questions)
        elif action == "validation":
            etat = cycle.valider(cr.document, acteur, revision, confirme=confirme)
        elif action == "publication":
            etat = cycle.publier(cr.document, acteur, revision)
        elif action == "nouvelle_version":
            if liaison.comptes_rendus.filter(version__gt=cr.version).exists():
                raise ErreurMetier("version_existe", "Une version plus récente existe déjà.")
            # Vérifier avant d'allouer une ligne ; tout reste dans la même transaction.
            etat = cycle.nouvelle_version(cr.document, acteur, revision, 0)
            cr = CompteRendu.objects.create(liaison=liaison, version=cr.version + 1, remplace=cr)
            etat["id"] = cr.pk
        else:
            raise ErreurMetier("action_inconnue", "Action inconnue.", 400)
        return _conserver(cr, etat, user, action)


def lecture(cr, user):
    expert = user.pk == cr.liaison.expert_id
    identite = cr.liaison.humai_dossier_id if expert else cr.liaison.client_dossier_id
    resultat = cycle.lire(cr.document, identite, client_id=cr.liaison.client_dossier_id)
    if expert:
        resultat["envois"] = list(cr.evenements.values("id", "envoi", "erreur", "tentatives"))
        resultat["demonstration"] = cr.liaison.demonstration
    record_audit(user, "compte_rendu.consulte", cr)
    return resultat


def synchroniser(liaison_id):
    """Envoie dans l'ordre. Une création distante ambiguë exige une réconciliation.

    Une réservation est validée en base AVANT l'appel HTTP. Une réservation abandonnée
    bloque les suivants : sans clé d'idempotence côté P3b, on ne peut pas deviner si
    le premier envoi a créé une ligne. Pas de rejeu automatique dans ce cas.
    """
    envoyes = 0
    for _ in range(100):
        with transaction.atomic():
            liaison = _liaison(liaison_id)
            evenement = Evenement.objects.filter(compte_rendu__liaison=liaison).exclude(envoi="envoye").first()
            if evenement is None or evenement.envoi == "a_reconcilier":
                return envoyes
            if evenement.envoi == "en_cours":
                if evenement.commence_le < timezone.now() - timedelta(minutes=2):
                    evenement.envoi, evenement.erreur = "a_reconcilier", "envoi_interrompu"
                    evenement.save()
                return envoyes
            cr = CompteRendu.objects.get(pk=evenement.compte_rendu_id)
            payload = exporter_dossier(evenement.document)
            payload["id"] = cr.dossier_cr_id
            if cr.remplace_id:
                ancien = CompteRendu.objects.get(pk=cr.remplace_id)
                if ancien.dossier_cr_id is None:
                    return envoyes
                payload["remplace_cr_id"] = ancien.dossier_cr_id
            # Vérifie la configuration avant de considérer un appel comme commencé.
            try:
                adaptateurs.verifier_mode(liaison)
            except ErreurMetier as exc:
                evenement.erreur = exc.code
                evenement.save()
                return envoyes
            evenement.tentatives += 1
            evenement.envoi, evenement.commence_le = "en_cours", timezone.now()
            evenement.save()
        erreur = None
        try:
            with adaptateurs.service_dossier(liaison) as client:
                resultat = client.ranger(payload)
        except ErreurMetier as exc:
            erreur = exc
        with transaction.atomic():
            _liaison(liaison_id)
            evenement = Evenement.objects.get(pk=evenement.pk)
            cr = CompteRendu.objects.get(pk=evenement.compte_rendu_id)
            if evenement.envoi != "en_cours":
                return envoyes
            if erreur is not None:
                evenement.envoi = ("a_reconcilier" if cr.dossier_cr_id is None and isinstance(erreur, IncidentService)
                                    and erreur.code != "service_refus" else "en_attente")
                evenement.erreur = erreur.code
                evenement.save()
                return envoyes
            if cr.dossier_cr_id is None:
                if CompteRendu.objects.filter(dossier_cr_id=resultat["cr_id"]).exclude(pk=cr.pk).exists():
                    evenement.envoi, evenement.erreur = "a_reconcilier", "identifiant_distant_deja_lie"
                    evenement.save()
                    return envoyes
                cr.dossier_cr_id = resultat["cr_id"]
                cr.save(update_fields=["dossier_cr_id"])
            evenement.envoi, evenement.erreur = "envoye", ""
            evenement.envoye_le = timezone.now()
            evenement.save()
            envoyes += 1
    return envoyes


def reconcilier(evenement_id, distant_id):
    """Confirme un envoi ambigu uniquement après lecture et comparaison du CR distant."""
    evenement = Evenement.objects.select_related("compte_rendu__liaison").get(pk=evenement_id)
    liaison = evenement.compte_rendu.liaison
    with transaction.atomic():
        _liaison(liaison.pk)
        evenement.refresh_from_db()
        if evenement.envoi != "a_reconcilier":
            raise ErreurMetier("reconciliation_interdite", "Cet envoi n'attend pas de réconciliation.")
        with adaptateurs.service_dossier(liaison) as client:
            distant = client.lire_cr(liaison.dossier_id, distant_id, liaison.humai_dossier_id)
        attendu = exporter_dossier(evenement.document)
        cr = CompteRendu.objects.get(pk=evenement.compte_rendu_id)
        if cr.remplace_id:
            attendu["remplace_cr_id"] = CompteRendu.objects.get(pk=cr.remplace_id).dossier_cr_id
        cles = ("dossier_id", "echange_id", "version", "remplace_cr_id", "statut", "contenu", "auteur_humai_id", "valide_par")
        correct = distant.get("id") == distant_id and all(distant.get(c) == attendu[c] for c in cles)
        for c in ("valide_le", "publie_le"):
            try:
                correct &= ((datetime.fromisoformat(distant[c]) if distant.get(c) else None)
                            == (datetime.fromisoformat(attendu[c]) if attendu.get(c) else None))
            except (TypeError, ValueError):
                correct = False
        correct &= distant.get("questions") == {str(q["question_id"]): q["reponse"] for q in attendu["questions_traitees"]}
        if not correct or cr.dossier_cr_id not in (None, distant_id):
            raise ErreurMetier("reconciliation_incoherente", "Le compte rendu distant ne correspond pas à cet envoi.")
        if CompteRendu.objects.filter(dossier_cr_id=distant_id).exclude(pk=cr.pk).exists():
            raise ErreurMetier("identifiant_deja_lie", "Cet identifiant distant appartient à un autre compte rendu.")
        cr.dossier_cr_id = distant_id
        cr.save(update_fields=["dossier_cr_id"])
        evenement.envoi, evenement.erreur, evenement.envoye_le = "envoye", "", timezone.now()
        evenement.save()
