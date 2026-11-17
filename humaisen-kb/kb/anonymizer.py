"""Anonymisation des données avant toute réutilisation d'un cas (Microsoft Presidio, français).

Principes :
- pas de consentement de réutilisation → pas d'anonymisation, pas de cas ;
- les noms déjà connus (client, HumAI, entreprise du dossier) sont toujours masqués,
  même si le modèle de reconnaissance les rate ;
- pseudonymes cohérents dans un même texte (<PERSONNE_1> reste <PERSONNE_1>) ;
- un cas anonymisé entre en base au statut 'propose' : un humain le relit et l'approuve
  avant qu'il soit cherchable (l'anonymisation automatique n'est jamais parfaite).
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer, EmailRecognizer, IbanRecognizer, IpRecognizer, SpacyRecognizer, UrlRecognizer,
)
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

from . import config

LANGUE = "fr"

# Nom affiché dans le texte anonymisé pour chaque type d'entité
ETIQUETTES = {
    "PERSON": "PERSONNE", "LOCATION": "LIEU", "ORGANIZATION": "ORGANISATION",
    "EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "TELEPHONE", "IBAN_CODE": "IBAN",
    "CREDIT_CARD": "CARTE_BANCAIRE", "FR_NIR": "NUMERO_SECU", "FR_SIRET": "SIRET",
    "FR_SIREN": "SIREN", "FR_ADRESSE": "ADRESSE", "FR_CODE_POSTAL": "CODE_POSTAL",
    "IP_ADDRESS": "IP", "URL": "URL", "NOM_CONNU": "PERSONNE", "DATE_NAISSANCE": "DATE_NAISSANCE",
}


class ConsentementManquant(Exception):
    pass


def _recognizers_fr() -> list:
    def pr(entite, regex, score=0.85, contexte=None, nom=None):
        return PatternRecognizer(
            supported_entity=entite, supported_language=LANGUE, name=nom or entite,
            patterns=[Pattern(entite, regex, score)], context=contexte or [],
        )

    return [
        EmailRecognizer(supported_language=LANGUE),
        IbanRecognizer(supported_language=LANGUE),
        CreditCardRecognizer(supported_language=LANGUE),
        IpRecognizer(supported_language=LANGUE),
        UrlRecognizer(supported_language=LANGUE),
        # Téléphones français : 06 12 34 56 78, 06.12.34.56.78, +33 6 12 34 56 78, 0612345678
        pr("PHONE_NUMBER", r"(?<!\d)(?:\+33\s?|0033\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)", 0.9),
        # Numéro de sécurité sociale (NIR) : 1 85 05 75 112 345 67
        pr("FR_NIR", r"(?<!\d)[12]\s?\d{2}\s?(?:0[1-9]|1[0-2]|[2-9]\d)\s?(?:\d{2}|2[AB])\s?\d{3}\s?\d{3}(?:\s?\d{2})?(?!\d)", 0.9),
        pr("FR_SIRET", r"(?<!\d)\d{3}\s?\d{3}\s?\d{3}\s?\d{5}(?!\d)", 0.6, ["siret"]),
        pr("FR_SIREN", r"(?<!\d)\d{3}\s?\d{3}\s?\d{3}(?!\d)", 0.4, ["siren", "rcs", "immatricul"]),
        pr("FR_ADRESSE",
           r"\b\d{1,4}(?:\s?(?:bis|ter))?,?\s+(?:rue|avenue|av\.|boulevard|bd|place|allée|allee|chemin|impasse|"
           r"quai|route|cours|square|passage)\s+[A-Za-zÀ-ÿ'’\- ]{2,40}?(?=[,.\n]|\s\d{5}|$)", 0.85),
        pr("FR_CODE_POSTAL", r"(?<!\d)(?:0[1-9]|[1-8]\d|9[0-8])\d{3}(?!\d)", 0.3,
           ["code postal", "cedex", "habite", "domicil", "adresse"]),
        # code postal suivi d'un nom de ville : « 69003 Lyon »
        pr("FR_CODE_POSTAL", r"(?<!\d)(?:0[1-9]|[1-8]\d|9[0-8])\d{3}(?=\s+[A-ZÀ-Ý][a-zà-ÿ])", 0.7,
           nom="FR_CODE_POSTAL_VILLE"),
        pr("DATE_NAISSANCE", r"(?i)(?<=né le )\d{1,2}[/ .\-](?:\d{1,2}|[a-zéû]+)[/ .\-]\d{2,4}", 0.85),
        pr("DATE_NAISSANCE", r"(?i)(?<=née le )\d{1,2}[/ .\-](?:\d{1,2}|[a-zéû]+)[/ .\-]\d{2,4}", 0.85,
           nom="DATE_NAISSANCE_F"),
    ]


@lru_cache(maxsize=1)
def _moteurs() -> tuple[AnalyzerEngine, AnonymizerEngine]:
    nlp = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": LANGUE, "model_name": "fr_core_news_md"}],
        "ner_model_configuration": {
            "model_to_presidio_entity_mapping": {
                "PER": "PERSON", "LOC": "LOCATION", "ORG": "ORGANIZATION",
            },
            "labels_to_ignore": ["MISC"],
        },
    }).create_engine()
    registre = RecognizerRegistry(supported_languages=[LANGUE])
    registre.add_recognizer(SpacyRecognizer(
        supported_language=LANGUE, supported_entities=["PERSON", "LOCATION", "ORGANIZATION"]))
    for r in _recognizers_fr():
        registre.add_recognizer(r)
    return AnalyzerEngine(nlp_engine=nlp, registry=registre, supported_languages=[LANGUE]), AnonymizerEngine()


@dataclass
class ResultatAnonymisation:
    texte: str
    entites: Counter = field(default_factory=Counter)   # nb d'occurrences masquées par type
    correspondances: dict = field(default_factory=dict)  # pseudonyme → valeur d'origine (NE PAS STOCKER)

    def rapport(self) -> dict:
        return {"texte": self.texte, "entites_masquees": dict(self.entites)}


def anonymiser(
    texte: str,
    noms_connus: list[str] | None = None,
    seuil: float = 0.4,
    garder_lieux: bool = False,
) -> ResultatAnonymisation:
    """Remplace les données personnelles par des pseudonymes cohérents.

    noms_connus : noms du client, du HumAI, de l'entreprise… issus du dossier.
    garder_lieux : True pour conserver les villes/régions (utile si le lieu compte pour le cas).
    """
    analyzer, anonymizer = _moteurs()
    ad_hoc = []
    noms = [n for n in (noms_connus or []) if n and n.strip()]
    if noms:
        # on ajoute aussi chaque mot du nom (prénom seul, nom seul) de plus de 2 lettres
        variantes = sorted({v for n in noms for v in [n, *n.split()] if len(v) > 2}, key=len, reverse=True)
        ad_hoc.append(PatternRecognizer(supported_entity="NOM_CONNU", supported_language=LANGUE,
                                        deny_list=variantes, name="noms_connus"))

    resultats = analyzer.analyze(text=texte, language=LANGUE, ad_hoc_recognizers=ad_hoc, score_threshold=seuil)
    if garder_lieux:
        resultats = [r for r in resultats if r.entity_type != "LOCATION"]

    pseudos: dict[tuple[str, str], str] = {}
    compteurs: Counter = Counter()
    res = ResultatAnonymisation(texte="")

    def operateur(entite: str):
        etiquette = ETIQUETTES.get(entite, entite)

        def remplacer(valeur: str) -> str:
            cle = (etiquette, valeur.strip().lower())
            if cle not in pseudos:
                compteurs[etiquette] += 1
                pseudos[cle] = f"<{etiquette}_{compteurs[etiquette]}>"
                res.correspondances[pseudos[cle]] = valeur
            res.entites[etiquette] += 1
            return pseudos[cle]
        return remplacer

    operateurs = {r.entity_type: OperatorConfig("custom", {"lambda": operateur(r.entity_type)}) for r in resultats}
    brut = anonymizer.anonymize(text=texte, analyzer_results=resultats, operators=operateurs).text

    # Presidio remplace de la fin vers le début : on renumérote dans l'ordre de lecture.
    nouveaux: dict[str, str] = {}
    par_etiquette: Counter = Counter()

    def renumeroter(m: re.Match) -> str:
        ancien = m.group(0)
        if ancien not in nouveaux:
            par_etiquette[m.group(1)] += 1
            nouveaux[ancien] = f"<{m.group(1)}_{par_etiquette[m.group(1)]}>"
        return nouveaux[ancien]

    res.texte = re.sub(r"<([A-Z_]+?)_(\d+)>", renumeroter, brut)
    res.correspondances = {nouveaux.get(k, k): v for k, v in res.correspondances.items()}
    return res


def empreinte_dossier(dossier_id: str) -> str:
    """Hash salé de l'id du dossier : permet de retirer un cas sans stocker l'id en clair."""
    return hashlib.sha256(f"{config.EMPREINTE_SEL}:{dossier_id}".encode()).hexdigest()


def preparer_cas(dossier: dict) -> dict:
    """Transforme un dossier clôturé en cas anonymisé prêt à être proposé à la base.

    dossier = {
        "id": "...", "domaine": "...", "consentement_reutilisation": true,
        "noms_connus": ["Jeanne Martin", "Garage Martin SARL"],
        "titre": "...", "texte": "description + CR validé (sans données inutiles)"
    }
    """
    if not dossier.get("consentement_reutilisation"):
        raise ConsentementManquant(f"Dossier {dossier.get('id')} : pas de consentement de réutilisation.")
    noms = dossier.get("noms_connus", [])
    corps = anonymiser(dossier["texte"], noms_connus=noms)
    titre = anonymiser(dossier.get("titre", "Cas"), noms_connus=noms).texte
    return {
        "type": "cas_anonymise",
        "titre": titre,
        "domaine": dossier["domaine"],
        "source": "Cas HUMAISEN anonymisé (avec consentement)",
        "texte": corps.texte,
        "origine_empreinte": empreinte_dossier(dossier["id"]),
        "entites_masquees": dict(corps.entites),
    }
