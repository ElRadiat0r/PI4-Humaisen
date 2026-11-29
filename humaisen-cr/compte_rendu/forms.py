from django import forms


class EditionForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    contexte = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), max_length=16000)
    question = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), max_length=1200)
    reponse_expert = forms.CharField(label="Réponse de l'expert", widget=forms.Textarea(attrs={"rows": 5}), max_length=16000)
    recommandations = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}),
                                      help_text="Une recommandation par ligne.")
    points_en_suspens = forms.CharField(label="Points en suspens", required=False,
                                       widget=forms.Textarea(attrs={"rows": 3}), help_text="Un point par ligne.")
    sources = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, document, **kwargs):
        initial = {**document["contenu"], "revision": document["revision"]}
        for cle in ("recommandations", "points_en_suspens"):
            initial[cle] = "\n".join(initial[cle])
        super().__init__(*args, initial=initial, **kwargs)
        self.fields["sources"].choices = [(cle, f"{cle} — {s.get('source', s).get('titre') or s.get('source', s).get('element', '')}")
                                          for cle, s in document["sources"].items()]
        for q in document["questions_traitees"]:
            nom = f"question_{q['question_id']}"
            self.fields[nom] = forms.ChoiceField(label=f"Réponse à la question {q['question_id']}",
                                                choices=[("partielle", "Partielle"), ("complete", "Complète")],
                                                initial=q["reponse"])


class EtapeForm(forms.Form):
    action = forms.CharField(required=False, max_length=1200, label="Action")
    qui = forms.CharField(required=False, max_length=1200, label="Responsable (facultatif)")
    echeance = forms.CharField(required=False, max_length=1200, label="Échéance (facultative)")

    def clean(self):
        donnees = super().clean()
        if (donnees.get("qui") or donnees.get("echeance")) and not donnees.get("action"):
            raise forms.ValidationError("Indiquez l'action de cette étape.")
        return donnees


EtapesFormSet = forms.formset_factory(EtapeForm, extra=2, max_num=16, validate_max=True, absolute_max=20)
