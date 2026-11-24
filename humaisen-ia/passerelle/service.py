"""API Python commune à la qualification, au CR, à l'audio et aux embeddings."""
import io
import json
import struct
import time
import uuid
import wave
from pathlib import Path

from pydantic import ValidationError

from .config import Config
from .demo import Demonstration
from .fournisseurs import FournisseurHTTP, Incident
from .schemas import Brouillon, Etiquettes, Orientation, Qualification, Trace, Transcript, Vecteurs
from .stockage import Stockage, maintenant

MAX_AUDIO = 20 * 1024 * 1024
PROMPTS = Path(__file__).with_name("prompts")


def duree_wav(audio):
    if len(audio) > MAX_AUDIO:
        raise Incident("audio_trop_volumineux", 413)
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav:
            n, hz = wav.getnframes(), wav.getframerate()
            taille = n * wav.getsampwidth() * wav.getnchannels()
            if (wav.getcomptype() != "NONE" or hz <= 0 or n <= 0 or taille > len(audio)
                    or len(wav.readframes(n)) != taille):
                raise ValueError("WAV incomplet")
            return n / hz
    except (EOFError, wave.Error, ValueError, struct.error, OverflowError) as exc:
        raise Incident("wav_pcm_invalide", 422) from exc


class Passerelle:
    def __init__(self, config: Config, fournisseur=None):
        self.config = config
        self.fournisseur = fournisseur or (Demonstration() if config.fournisseur == "demo" else FournisseurHTTP(config))
        self.stock = Stockage(config.db)

    def fermer(self):
        fermer = getattr(self.fournisseur, "close", None)
        if fermer:
            fermer()

    def _cout(self, op, reponse, secondes):
        if self.config.fournisseur == "demo":
            return 0.0
        if reponse is None:
            return None
        entree, sortie, audio, embed = self.config.prix
        if op == "transcription":
            return secondes * audio / 60 if audio is not None else None
        if op == "embeddings":
            return reponse.entree * embed / 1e6 if embed is not None and reponse.entree is not None else None
        if None in (entree, sortie, reponse.entree, reponse.sortie):
            return None
        return (reponse.entree * entree + reponse.sortie * sortie) / 1e6

    def _appeler(self, operation, modele, schema, appel, *, dossier_id=None, version=None,
                 secondes=None, verifier=None):
        trace = Trace(appel_id=uuid.uuid4().hex, fournisseur=self.config.fournisseur, modele=modele,
                      prompt_version=version)
        debut = time.perf_counter()
        reponse, erreur = None, None
        try:
            reponse = appel()
            brut = reponse.valeur
            valeur = schema.model_validate_json(brut) if isinstance(brut, str) else schema.model_validate(brut)
            if verifier:
                verifier(valeur)
            return valeur, trace
        except ValidationError as exc:
            erreur = Incident("reponse_invalide")
            erreur.trace = trace
            raise erreur from exc
        except Incident as exc:
            erreur = exc
            exc.trace = trace
            raise
        except Exception:
            erreur = Incident("erreur_interne", 500)
            raise
        finally:
            self.stock.tracer(dict(**trace.model_dump(), date_utc=maintenant(), dossier_id=dossier_id,
                                   operation=operation, succes=int(erreur is None),
                                   code_erreur=erreur.code if erreur else None,
                                   latence_ms=round((time.perf_counter()-debut)*1000, 3),
                                   tokens_entree=reponse.entree if reponse else None,
                                   tokens_sortie=reponse.sortie if reponse else None, secondes_audio=secondes,
                                   cout_estime_usd=self._cout(operation, reponse, secondes)))

    def _generer(self, tache, schema, donnees, dossier_id, verifier=None):
        version = tache + ".v1"
        regles = (PROMPTS / (version + ".txt")).read_text(encoding="utf-8")
        systeme = regles + "\nSchéma JSON attendu : " + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        return self._appeler(tache, self.config.llm, schema,
                             lambda: self.fournisseur.generer(tache, self.config.llm, systeme, donnees),
                             dossier_id=dossier_id, version=version, verifier=verifier)

    def qualifier(self, demande):
        jeton, precedent = self.stock.reserver(demande)
        if precedent is not None:
            return precedent
        q = None
        try:
            q, trace = self._generer("qualification", Qualification,
                                     {"description": demande.description, "contexte": demande.contexte},
                                     demande.dossier_id)
            if q.confiance < self.config.seuil:
                motif = "confiance_insuffisante"
            elif q.incompletes():
                motif = "champs_indetermines"
            else:
                motif = "qualification_complete"
        except Incident as exc:
            trace, motif = exc.trace, exc.code
        pret = motif == "qualification_complete"
        criteres = Etiquettes(**q.model_dump(include=set(Etiquettes.model_fields))) if pret else None
        resultat = Orientation(dossier_id=demande.dossier_id, demande_id=demande.demande_id,
                               destination="matching" if pret else "administrateur", motif=motif,
                               seuil=self.config.seuil, qualification=q, trace=trace, criteres_matching=criteres)
        return self.stock.finaliser(resultat, jeton)

    def transcrire(self, dossier_id, consultation_id, consentement, audio, langue="fr"):
        if consentement is not True:
            raise Incident("consentement_requis", 403)
        secondes = duree_wav(audio)
        valeur, trace = self._appeler("transcription", self.config.stt, Transcript,
                                     lambda: self.fournisseur.transcrire(self.config.stt, audio, langue),
                                     dossier_id=dossier_id, secondes=secondes)
        return dict(dossier_id=dossier_id, consultation_id=consultation_id, texte=valeur.texte,
                    secondes_audio=round(secondes, 3), trace=trace.model_dump())

    def brouillon(self, demande):
        extraits = [{"id": "T1", "texte": demande.transcript}]
        refs = {"T1": {"origine": "dossier", "dossier_id": demande.dossier_id,
                       "consultation_id": demande.consultation_id, "element": "transcript"}}
        for prefixe, elements in (("D", demande.dossier), ("C", demande.corpus)):
            for numero, elt in enumerate(elements, start=1):
                ref = f"{prefixe}{numero}"
                extraits.append({"id": ref, "texte": elt.extrait})
                refs[ref] = {"origine": elt.origine, "source": elt.source}

        def verifier(cr):
            if (not set(cr.sources) <= refs.keys() or len(set(cr.sources)) != len(cr.sources)
                    or "T1" not in cr.sources):
                raise Incident("source_invalide")

        valeur, trace = self._generer("brouillon_cr", Brouillon, {"question": demande.question,
                                      "extraits": extraits}, demande.dossier_id, verifier)
        return dict(dossier_id=demande.dossier_id, consultation_id=demande.consultation_id,
                    statut="brouillon_ia", brouillon=valeur.model_dump(), trace=trace.model_dump(),
                    references={ref: refs[ref] for ref in valeur.sources})

    def encoder(self, textes):
        def verifier(res):
            if len(res.vecteurs) != len(textes) or any(len(v) != self.config.dimension for v in res.vecteurs):
                raise Incident("dimension_invalide")
        resultat, trace = self._appeler("embeddings", self.config.embedding, Vecteurs,
                                       lambda: self.fournisseur.encoder(self.config.embedding, textes),
                                       verifier=verifier)
        return {"vecteurs": resultat.vecteurs, "dimension": self.config.dimension, "trace": trace.model_dump()}
