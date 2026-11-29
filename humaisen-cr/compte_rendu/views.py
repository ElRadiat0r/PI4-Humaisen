from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from pydantic import ValidationError

from . import services
from .forms import EditionForm, EtapesFormSet
from .metier import ErreurMetier
from .models import LiaisonDossier


@login_required(login_url="/comptes-rendus/connexion/")
def liste(request):
    erreur = None
    if request.method == "POST":
        liaison = get_object_or_404(LiaisonDossier, pk=request.POST.get("liaison"), expert=request.user,
                                    consultation__appointment__expert=request.user)
        try:
            cr, _ = services.creer(liaison.consultation_id, request.user)
            services.synchroniser(liaison.pk)
            return redirect("cr-detail", pk=cr.pk)
        except (ErreurMetier, ValidationError) as exc:
            erreur = exc.detail if isinstance(exc, ErreurMetier) else "Les données reçues sont invalides."
    liaisons = LiaisonDossier.objects.filter(expert=request.user, consultation__appointment__expert=request.user)
    return render(request, "compte_rendu/liste.html", {"comptes": services.visibles(request.user),
                  "liaisons": liaisons, "erreur": erreur})


@login_required(login_url="/comptes-rendus/connexion/")
def detail(request, pk):
    cr = get_object_or_404(services.visibles(request.user), pk=pk)
    expert = request.user.pk == cr.liaison.expert_id
    document = services.lecture(cr, request.user)
    erreur, statut_http = None, 200
    editer = request.method == "POST" and request.POST.get("action") == "correction"
    form = EditionForm(request.POST if editer else None, document=cr.document) if expert else None
    etapes = EtapesFormSet(request.POST if editer else None,
                           initial=cr.document["contenu"]["prochaines_etapes"], prefix="etapes") if expert else None
    if request.method == "POST":
        try:
            services._expert(cr.liaison, request.user)
            action = request.POST.get("action")
            if action == "synchroniser":
                services.synchroniser(cr.liaison_id)
                return redirect("cr-detail", pk=cr.pk)
            try:
                revision = int(request.POST.get("revision", ""))
            except ValueError:
                raise ErreurMetier("revision_invalide", "Rechargez la page avant de continuer.", 400)
            kwargs = {}
            if action == "correction":
                if not (form.is_valid() and etapes.is_valid()):
                    raise ErreurMetier("champs_invalides", "Vérifiez les champs signalés ci-dessous.", 400)
                contenu = {cle: form.cleaned_data[cle] for cle in cr.document["contenu"] if cle != "prochaines_etapes"}
                for cle in ("recommandations", "points_en_suspens"):
                    contenu[cle] = [s.strip() for s in contenu[cle].splitlines() if s.strip()]
                contenu["prochaines_etapes"] = [{"action": e["action"], "qui": e.get("qui") or None,
                                                 "echeance": e.get("echeance") or None}
                                                for e in etapes.cleaned_data if e.get("action")]
                kwargs = {"contenu": contenu, "questions": [
                    {"question_id": q["question_id"], "reponse": form.cleaned_data[f"question_{q['question_id']}"]}
                    for q in cr.document["questions_traitees"]]}
            nouveau = services.agir(cr.pk, request.user, action, revision,
                                    confirme=request.POST.get("confirme") == "on", **kwargs)
            services.synchroniser(nouveau.liaison_id)
            messages.success(request, "Compte rendu enregistré.")
            return redirect("cr-detail", pk=nouveau.pk)
        except (ErreurMetier, ValidationError) as exc:
            erreur = exc.detail if isinstance(exc, ErreurMetier) else "Vérifiez les sections et les sources."
            statut_http = exc.http if isinstance(exc, ErreurMetier) else 400
    versions = services.visibles(request.user).filter(liaison=cr.liaison).order_by("version")
    return render(request, "compte_rendu/detail.html", {"cr": cr, "document": document, "expert": expert,
                  "form": form, "etapes": etapes, "versions": versions, "erreur": erreur,
                  "historique": cr.evenements.all() if expert else []}, status=statut_http)
