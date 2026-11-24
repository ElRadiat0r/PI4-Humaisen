"""SQLite pour la démo locale et l'import dans un backend unique."""
import hashlib
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from .fournisseurs import Incident
from .schemas import Etiquettes, Orientation


def maintenant():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Stockage:
    def __init__(self, fichier):
        self.fichier = fichier
        fichier.parent.mkdir(parents=True, exist_ok=True)
        with self.connexion() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS qualifications (
                    dossier TEXT, demande TEXT, empreinte TEXT NOT NULL, jeton TEXT NOT NULL,
                    expire REAL, destination TEXT, resultat TEXT,
                    PRIMARY KEY(dossier, demande)
                );
                CREATE TABLE IF NOT EXISTS appels (
                    appel_id TEXT PRIMARY KEY, date_utc TEXT NOT NULL, operation TEXT NOT NULL,
                    dossier_id TEXT, fournisseur TEXT, modele TEXT, prompt_version TEXT,
                    succes INTEGER NOT NULL, code_erreur TEXT, latence_ms REAL,
                    tokens_entree INTEGER, tokens_sortie INTEGER, secondes_audio REAL,
                    cout_estime_usd REAL
                );
                CREATE INDEX IF NOT EXISTS file_admin ON qualifications(destination);
            """)

    @contextmanager
    def connexion(self):
        db = sqlite3.connect(self.fichier, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def reserver(self, demande):
        empreinte = hashlib.sha256(demande.model_dump_json().encode()).hexdigest()
        cle = (demande.dossier_id, demande.demande_id)
        jeton = uuid.uuid4().hex
        with self.connexion() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM qualifications WHERE dossier=? AND demande=?", cle).fetchone()
            if row:
                if row["empreinte"] != empreinte:
                    raise Incident("identifiant_deja_utilise", 409)
                if row["resultat"]:
                    return None, Orientation.model_validate_json(row["resultat"])
                if row["expire"] > time.time():
                    raise Incident("qualification_en_cours", 409)
            db.execute("""INSERT INTO qualifications(dossier,demande,empreinte,jeton,expire)
                          VALUES(?,?,?,?,?) ON CONFLICT(dossier,demande)
                          DO UPDATE SET jeton=excluded.jeton,expire=excluded.expire""",
                       (*cle, empreinte, jeton, time.time() + 300))
        return jeton, None

    def finaliser(self, proposition, jeton):
        with self.connexion() as db:
            ret = db.execute("""UPDATE qualifications SET resultat=?, destination=?, expire=NULL
                                WHERE dossier=? AND demande=? AND jeton=? AND resultat IS NULL""",
                             (proposition.model_dump_json(), proposition.destination,
                              proposition.dossier_id, proposition.demande_id, jeton))
            if ret.rowcount != 1:
                raise Incident("reservation_expiree", 409)
        return proposition

    def obtenir(self, dossier_id, demande_id):
        with self.connexion() as db:
            row = db.execute("SELECT resultat FROM qualifications WHERE dossier=? AND demande=?",
                             (dossier_id, demande_id)).fetchone()
            if not row:
                raise Incident("demande_inconnue", 404)
            if not row["resultat"]:
                raise Incident("qualification_en_cours", 409)
            return Orientation.model_validate_json(row["resultat"])

    def revues(self, limite, decalage):
        with self.connexion() as db:
            rows = db.execute("""SELECT resultat FROM qualifications WHERE destination='administrateur'
                                 ORDER BY rowid LIMIT ? OFFSET ?""", (limite, decalage))
            return [Orientation.model_validate_json(r["resultat"]) for r in rows]

    def decider(self, dossier_id, demande_id, decision):
        with self.connexion() as db:
            db.execute("BEGIN IMMEDIATE")
            cle = (dossier_id, demande_id)
            row = db.execute("SELECT resultat FROM qualifications WHERE dossier=? AND demande=?", cle).fetchone()
            if not row:
                raise Incident("demande_inconnue", 404)
            if not row["resultat"]:
                raise Incident("qualification_en_cours", 409)
            resultat = Orientation.model_validate_json(row["resultat"])
            if resultat.decision_humaine == decision:
                return resultat
            if resultat.destination != "administrateur":
                raise Incident("revue_deja_close_ou_inutile", 409)
            resultat.decision_humaine, resultat.date_decision = decision, maintenant()
            resultat.criteres_matching = Etiquettes(**decision.model_dump(include=set(Etiquettes.model_fields)))
            resultat.destination, resultat.motif = "matching", "decision_administrateur"
            db.execute("UPDATE qualifications SET destination='matching',resultat=? WHERE dossier=? AND demande=?",
                       (resultat.model_dump_json(), *cle))
            return resultat

    def tracer(self, valeurs):
        with self.connexion() as db:
            db.execute("""INSERT INTO appels VALUES(
                :appel_id,:date_utc,:operation,:dossier_id,:fournisseur,:modele,:prompt_version,
                :succes,:code_erreur,:latence_ms,:tokens_entree,:tokens_sortie,:secondes_audio,:cout_estime_usd
            )""", valeurs)

    def mesure(self, appel_id):
        with self.connexion() as db:
            row = db.execute("SELECT * FROM appels WHERE appel_id=?", (appel_id,)).fetchone()
            if not row:
                raise Incident("appel_inconnu", 404)
            return dict(row)

    def mesures(self):
        with self.connexion() as db:
            return [dict(row) for row in db.execute("""
                SELECT operation,fournisseur,modele,COUNT(*) AS appels,SUM(1-succes) AS echecs,
                       ROUND(1.0*SUM(1-succes)/COUNT(*),4) AS taux_echec,
                       ROUND(AVG(latence_ms),2) AS latence_moyenne_ms,
                       SUM(cout_estime_usd) AS somme_couts_connus_usd,
                       COUNT(*)-COUNT(cout_estime_usd) AS couts_inconnus
                FROM appels GROUP BY operation,fournisseur,modele ORDER BY operation,fournisseur,modele
            """)]
