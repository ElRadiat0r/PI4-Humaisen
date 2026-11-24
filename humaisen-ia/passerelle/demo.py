"""Double de démonstration local. Règles de texte et transcription témoin uniquement."""
import hashlib
import json
import math
import re
import unicodedata

from .fournisseurs import Incident, Reponse

EMPREINTE_AUDIO = "b3f2d19bf6b0241678c8572836f3549c4aa9af705e69d23ed2d1fd56323d69d2"
PAROLE_TEMOIN = "We need to review our cash flow before Friday."
INDICES = {
    "finance_pme": r"\b(tresorerie|bilan|decouvert|liquidite|liquidites|impayes?|encaissements?|compte (?:bancaire )?(?:passe |est )?dans le rouge)\b",
    "creation_entreprise": r"\b(creer mon entreprise|creation d.entreprise|lancer mon activite|statut juridique|business plan|immatriculation|micro.entreprise)\b",
    "rh_management": r"\b(recruter|embauche|conflit|mediation|salaries?|recrutement|management)\b",
}


def normaliser(texte):
    return "".join(c for c in unicodedata.normalize("NFKD", texte.lower()) if not unicodedata.combining(c))


def urgence_demo(texte):
    if re.search(r"\b(aujourd.hui|demain|bloque|bloquee)\b", texte):
        return "immediate"
    duree = re.search(r"\b(?:dans|sous|d.ici)\s+(\d+|un|une|deux|trois|quatre|cinq|six|sept)\s*(heures?|h|jours?|semaines?)\b", texte)
    if duree:
        quantite, unite = duree.groups()
        mots = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7}
        nombre = int(quantite) if quantite.isdigit() and len(quantite) < 6 else mots.get(quantite, 100000)
        heures = nombre * (168 if unite.startswith("semaine") else 24 if unite.startswith("jour") else 1)
        if heures <= 48:
            return "immediate"
        if heures <= 168:
            return "prioritaire"
    return "prioritaire" if "cette semaine" in texte else "normale"


def qualifier(texte):
    texte = normaliser(texte)
    indices = {dom: m.group() for dom, pattern in INDICES.items() if (m := re.search(pattern, texte))}
    if len(indices) != 1:
        raison = "Plusieurs domaines sont évoqués." if indices else "Le besoin et le domaine restent à préciser."
        return dict(domaine="indetermine", urgence="indeterminee", niveau_expert="indetermine",
                    confiance=0.45 if indices else 0.25, justification=raison)
    domaine, indice = next(iter(indices.items()))
    urgence = urgence_demo(texte)
    niveau = "confirme"
    if re.search(r"\b(restructuration|multi.?sites|collectif complexe)\b", texte):
        niveau = "specialiste"
    elif re.search(r"\b(comprendre|decouvrir|premiers pas|premieres etapes|expliquer)\b", texte):
        niveau = "generaliste"
    return dict(domaine=domaine, urgence=urgence, niveau_expert=niveau, confiance=0.90,
                justification=f"Indice métier dans la demande : {indice}.")


class Demonstration:
    def generer(self, tache, modele, systeme, donnees):
        if tache == "qualification":
            valeur = qualifier(donnees["description"] + " " + donnees["contexte"])
        elif tache == "brouillon_cr":
            pieces = donnees["extraits"]
            transcript = next(x["texte"] for x in pieces if x["id"] == "T1")
            parole = re.search(r"(?im)^(?:HumAI|Expert)\s*:\s*(.+)$", transcript)
            contexte = next((x for x in pieces if x["id"] == "D1"), None)
            valeur = {
                "contexte": contexte["texte"] if contexte else "Contexte limité à la question et à l’échange.",
                "question": donnees["question"],
                "reponse_expert": parole.group(1)[:16000] if parole else "Aucune réponse attribuable à l’expert dans cet extrait.",
                "recommandations": [], "prochaines_etapes": [],
                "sources": ["T1", "D1"] if contexte else ["T1"],
            }
        else:
            raise Incident("tache_inconnue")
        return Reponse(json.dumps(valeur, ensure_ascii=False))

    def transcrire(self, modele, audio, langue):
        if hashlib.sha256(audio).hexdigest() != EMPREINTE_AUDIO or langue != "en":
            raise Incident("demo_audio_temoin_uniquement", 422)
        return Reponse({"texte": PAROLE_TEMOIN})

    def encoder(self, modele, textes):
        valeurs = []
        for texte in textes:
            vecteur = [0.0] * 384
            for mot in re.findall(r"\w+", normaliser(texte)):
                h = int.from_bytes(hashlib.sha256(mot.encode()).digest()[:8], "big")
                vecteur[h % len(vecteur)] += 1
            norme = math.sqrt(sum(x*x for x in vecteur)) or 1
            valeurs.append([x / norme for x in vecteur])
        return Reponse({"vecteurs": valeurs})
