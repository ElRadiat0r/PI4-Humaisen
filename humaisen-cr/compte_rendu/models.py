from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from pydantic import TypeAdapter
from .schemas import Identifiant, QuestionTraitee


class LiaisonDossier(models.Model):
    """Correspondances configurées par la plateforme, jamais déduites d'un nom."""
    consultation = models.OneToOneField("consultations.Consultation", on_delete=models.PROTECT,
                                        related_name="liaison_cr")
    dossier_id = models.CharField(max_length=100)
    client_dossier_id = models.CharField(max_length=100)
    humai_dossier_id = models.CharField(max_length=100)
    expert = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    echange_id = models.PositiveIntegerField()
    question = models.CharField(max_length=1200)
    questions_traitees = models.JSONField(default=list)
    demonstration = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["dossier_id", "echange_id"], name="cr_liaison_echange_unique")]

    def clean(self):
        if self.client_dossier_id == self.humai_dossier_id:
            raise ValidationError("Le client et le HumAI doivent avoir des identifiants distincts.")
        try:
            for valeur in (self.dossier_id, self.client_dossier_id, self.humai_dossier_id):
                TypeAdapter(Identifiant).validate_python(valeur)
            questions = [QuestionTraitee.model_validate(q) for q in self.questions_traitees]
            if not questions or len({q.question_id for q in questions}) != len(questions):
                raise ValueError("Questions manquantes ou répétées")
        except (TypeError, ValueError):
            raise ValidationError("Les identifiants ou les questions de la liaison sont invalides.") from None
        if not self.echange_id or not self.question.strip():
            raise ValidationError("Le numéro d'échange et la question sont obligatoires.")

    def save(self, *args, **kwargs):
        self.clean()
        if self.pk and self.comptes_rendus.exists():
            ancien = type(self).objects.get(pk=self.pk)
            if any(getattr(ancien, f.attname) != getattr(self, f.attname) for f in self._meta.concrete_fields):
                raise ValidationError("Une liaison déjà utilisée ne se modifie pas.")
        super().save(*args, **kwargs)


class CompteRendu(models.Model):
    liaison = models.ForeignKey(LiaisonDossier, on_delete=models.PROTECT, related_name="comptes_rendus")
    version = models.PositiveIntegerField(default=1)
    statut = models.CharField(max_length=20, default="brouillon")
    revision = models.PositiveIntegerField(default=1)
    document = models.JSONField(default=dict)
    remplace = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="successeur")
    dossier_cr_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["liaison", "version"], name="cr_version_unique"),
            models.CheckConstraint(condition=models.Q(statut__in=["brouillon", "en_correction", "valide", "publie"]),
                                   name="cr_statut_valide"),
            models.CheckConstraint(condition=models.Q(version__gte=1, revision__gte=1), name="cr_numeros_positifs"),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            ancien = type(self).objects.filter(pk=self.pk, statut="publie").first()
            if ancien and any(getattr(ancien, champ) != getattr(self, champ) for champ in
                              ("document", "statut", "version", "revision", "liaison_id", "remplace_id")):
                raise ValidationError("Un compte rendu publié est immuable.")
        super().save(*args, **kwargs)


class Evenement(models.Model):
    """Historique et file d'envoi : le document reste figé, seul l'état d'envoi évolue."""
    compte_rendu = models.ForeignKey(CompteRendu, on_delete=models.PROTECT, related_name="evenements")
    acteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=30)
    document = models.JSONField()
    cree_le = models.DateTimeField(auto_now_add=True)
    envoi = models.CharField(max_length=20, default="en_attente")
    tentatives = models.PositiveIntegerField(default=0)
    erreur = models.CharField(max_length=100, blank=True)
    envoye_le = models.DateTimeField(null=True, blank=True)
    commence_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]

    def save(self, *args, **kwargs):
        if self.pk:
            ancien = type(self).objects.get(pk=self.pk)
            if any(getattr(ancien, champ) != getattr(self, champ) for champ in
                   ("compte_rendu_id", "acteur_id", "action", "document")):
                raise ValidationError("L'historique métier est immuable.")
        super().save(*args, **kwargs)
