from django.shortcuts import get_object_or_404
from pydantic import Field, ValidationError as ErreurValidation
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from uuid import UUID

from . import services
from .metier import ErreurMetier
from .schemas import Contenu, QuestionTraitee, Strict


class Creation(Strict):
    consultation_id: str


class Revision(Strict):
    revision: int = Field(ge=1)


class Validation(Revision):
    confirme: bool


class Correction(Revision):
    contenu: Contenu
    questions_traitees: list[QuestionTraitee] | None = None


class CompteRenduViewSet(viewsets.GenericViewSet):
    def get_queryset(self):
        return services.visibles(self.request.user)

    def handle_exception(self, exc):
        if isinstance(exc, ErreurMetier):
            return Response({"code": exc.code, "detail": exc.detail}, status=exc.http)
        if isinstance(exc, ErreurValidation):
            return Response({"code": "donnees_invalides", "detail": "Vérifiez les champs du compte rendu."}, status=400)
        return super().handle_exception(exc)

    def list(self, request):
        return Response([{"id": c.pk, "version": c.version, "statut": c.statut,
                          "question": c.document["contenu"]["question"]} for c in self.get_queryset()[:100]])

    def retrieve(self, request, pk=None):
        return Response(services.lecture(self.get_object(), request.user))

    def _reponse(self, cr, status=200):
        services.synchroniser(cr.liaison_id)
        cr.refresh_from_db()
        return Response(services.lecture(cr, self.request.user), status=status)

    def create(self, request):
        entree = Creation.model_validate(request.data)
        try:
            cid = UUID(entree.consultation_id)
        except ValueError:
            raise ErreurMetier("identifiant_invalide", "Identifiant de consultation invalide.", 400)
        cr, cree = services.creer(cid, request.user)
        return self._reponse(cr, 201 if cree else 200)

    def partial_update(self, request, pk=None):
        self.get_object()
        entree = Correction.model_validate(request.data)
        return self._reponse(services.agir(pk, request.user, "correction", entree.revision,
                            contenu=entree.contenu.model_dump(),
                            questions=[q.model_dump() for q in entree.questions_traitees]
                            if entree.questions_traitees is not None else None))

    @action(detail=True, methods=["post"])
    def valider(self, request, pk=None):
        self.get_object()
        entree = Validation.model_validate(request.data)
        return self._reponse(services.agir(pk, request.user, "validation", entree.revision, confirme=entree.confirme))

    @action(detail=True, methods=["post"])
    def publier(self, request, pk=None):
        self.get_object()
        entree = Revision.model_validate(request.data)
        return self._reponse(services.agir(pk, request.user, "publication", entree.revision))

    @action(detail=True, methods=["post"], url_path="nouvelle-version")
    def nouvelle_version(self, request, pk=None):
        self.get_object()
        entree = Revision.model_validate(request.data)
        return self._reponse(services.agir(pk, request.user, "nouvelle_version", entree.revision), 201)

    @action(detail=True, methods=["get"])
    def historique(self, request, pk=None):
        cr = self.get_object()
        services._expert(cr.liaison, request.user)
        return Response(list(cr.evenements.values("id", "action", "document", "cree_le", "acteur_id", "envoi")))

    @action(detail=True, methods=["post"])
    def synchroniser(self, request, pk=None):
        cr = self.get_object()
        services._expert(cr.liaison, request.user)
        return self._reponse(cr)
