"""Opérations sur le dossier en base (PostgreSQL).

C'est le point d'entrée pour les autres modules :
- le backend (autre équipe) crée le dossier, ajoute intervenants, échanges et pièces ;
- le client pose une question → `poser_question` la rattache (ou la propose au HumAI) ;
- le module CR (personne 3a) appelle `ranger_cr` à chaque changement de statut d'un CR ;
- le 2e HumAI ouvre le dossier → `vue_reprise`.

Toutes les fonctions prennent une connexion (dossier.db.connexion()) et valident.
"""
from __future__ import annotations

from datetime import datetime, timezone

import psycopg
from psycopg.types.json import Jsonb

from . import droits as R
from .modeles import DonneesDossier
from .rattachement import Decision, decider, scorer, texte_pour_rattachement
from .reprise import construire_vue_reprise
from .resume import Resumeur, ResumeurExtractif
from .similarite import Encodeur, get_encodeur


class Introuvable(Exception):
    pass


class Invalide(Exception):
    pass


# --- dossier et intervenants -------------------------------------------------

def creer_dossier(conn: psycopg.Connection, id: str, client_id: str, titre: str, description: str,
                  referent: str, nom_referent: str | None = None, domaine: str | None = None,
                  consentement_reprise: bool = False, cree_le: datetime | None = None) -> dict:
    """Crée le dossier et inscrit le HumAI référent."""
    cree_le = cree_le or datetime.now(timezone.utc)
    conn.execute(
        "INSERT INTO dossier (id, client_id, titre, description, domaine, consentement_reprise, cree_le) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)", (id, client_id, titre, description, domaine, consentement_reprise, cree_le))
    ajouter_intervenant(conn, id, referent, "referent", ajoute_par="systeme", nom_affiche=nom_referent,
                        debut=cree_le, commit=False)
    conn.commit()
    return {"id": id}


def ajouter_intervenant(conn: psycopg.Connection, dossier_id: str, humai_id: str, role: str, ajoute_par: str,
                        nom_affiche: str | None = None, branches: list[int] | None = None,
                        voir_transcripts: bool = False, debut: datetime | None = None,
                        fin: datetime | None = None, commit: bool = True) -> dict:
    """Inscrit (ou met à jour) un HumAI sur le dossier avec ses droits."""
    d = _dossier(conn, dossier_id)
    if role != "referent" and not d["consentement_reprise"]:
        raise R.AccesRefuse("Le client n'a pas autorisé la reprise de son dossier par un autre HumAI.")
    if branches:
        connues = {r["id"] for r in conn.execute("SELECT id FROM branche WHERE dossier_id=%s", (dossier_id,))}
        if set(branches) - connues:
            raise Invalide(f"Branches inconnues dans ce dossier : {sorted(set(branches) - connues)}")
    row = conn.execute(
        "INSERT INTO intervenant (dossier_id, humai_id, nom_affiche, role, branches, voir_transcripts, debut, fin, ajoute_par) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (dossier_id, humai_id) DO UPDATE SET role=EXCLUDED.role, branches=EXCLUDED.branches, "
        "voir_transcripts=EXCLUDED.voir_transcripts, fin=EXCLUDED.fin, "
        "nom_affiche=COALESCE(EXCLUDED.nom_affiche, intervenant.nom_affiche) RETURNING id",
        (dossier_id, humai_id, nom_affiche, role, branches, voir_transcripts,
         debut or datetime.now(timezone.utc), fin, ajoute_par)).fetchone()
    if commit:
        conn.commit()
    return {"intervenant_id": row["id"]}


# --- questions, branches et rattachement --------------------------------------

def creer_branche(conn: psycopg.Connection, dossier_id: str, titre: str, creee_le: datetime | None = None) -> int:
    return conn.execute("INSERT INTO branche (dossier_id, titre, creee_le) VALUES (%s,%s,%s) RETURNING id",
                        (dossier_id, titre, creee_le or datetime.now(timezone.utc))).fetchone()["id"]


def renommer_branche(conn: psycopg.Connection, branche_id: int, titre: str) -> None:
    if not conn.execute("UPDATE branche SET titre=%s WHERE id=%s", (titre, branche_id)).rowcount:
        raise Introuvable(f"Branche {branche_id} introuvable.")
    conn.commit()


def poser_question(conn: psycopg.Connection, dossier_id: str, texte: str, posee_par: str,
                   titre_branche: str | None = None, encodeur: Encodeur | None = None,
                   posee_le: datetime | None = None) -> dict:
    """Enregistre une nouvelle question et la rattache, ou propose le rattachement au HumAI.

    Renvoie {"question_id", "branche_id", "decision": {...}} où decision.mode vaut
    'auto', 'a_valider' ou 'nouvelle_branche' (voir rattachement.py).
    """
    encodeur = encodeur or get_encodeur()
    posee_le = posee_le or datetime.now(timezone.utc)
    d = charger(conn, dossier_id)
    caches = {r["id"]: r["embedding"] for r in conn.execute(
        "SELECT id, embedding FROM question WHERE dossier_id=%s", (dossier_id,))}
    # Chaque question déjà rangée est représentée par son texte + l'essentiel de ses CR publiés.
    existantes = [{"id": q["id"], "branche_id": q["branche_id"], "texte": q["texte"],
                   "texte_rattachement": texte_pour_rattachement(d, q), "embedding": caches.get(q["id"])}
                  for q in d.questions if q["branche_id"] is not None]
    vecteur = encodeur.embed([texte])[0]
    candidats = scorer(texte, existantes, encodeur, vecteur)
    for q in existantes:  # mettre en cache les embeddings calculés
        conn.execute("UPDATE question SET embedding=%s WHERE id=%s AND embedding IS NULL", (q["embedding"], q["id"]))
    dec: Decision = decider(candidats)

    if dec.mode == "nouvelle_branche":
        dec.branche_id = creer_branche(conn, dossier_id, titre_branche or titre_par_defaut(texte), posee_le)
    etat = "a_rattacher" if dec.mode == "a_valider" else "rattachee"
    qid = conn.execute(
        "INSERT INTO question (dossier_id, branche_id, texte, posee_par, posee_le, etat_rattachement, embedding) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (dossier_id, dec.branche_id, texte, posee_par, posee_le, etat, vecteur)).fetchone()["id"]
    for l in dec.liens:
        conn.execute(
            "INSERT INTO lien_question (question_id, question_liee_id, type, score, statut, origine, cree_le) "
            "VALUES (%s,%s,%s,%s,%s,'auto',%s)", (qid, l.question_liee_id, l.type, l.score, l.statut, posee_le))
    conn.commit()
    return {"question_id": qid, "branche_id": dec.branche_id, "decision": dec.en_dict()}


def decider_rattachement(conn: psycopg.Connection, question_id: int, par: str,
                         question_liee_id: int | None = None, titre_nouvelle_branche: str | None = None,
                         le: datetime | None = None) -> dict:
    """Décision du HumAI sur une question : la rattacher à `question_liee_id`, ou ouvrir une nouvelle branche.

    Fonctionne aussi pour corriger un rattachement automatique.
    """
    le = le or datetime.now(timezone.utc)
    q = conn.execute("SELECT * FROM question WHERE id=%s", (question_id,)).fetchone()
    if not q:
        raise Introuvable(f"Question {question_id} introuvable.")
    _verifier_humai(conn, q["dossier_id"], par)
    if question_liee_id is not None:
        cible = conn.execute("SELECT * FROM question WHERE id=%s", (question_liee_id,)).fetchone()
        if not cible or cible["dossier_id"] != q["dossier_id"] or cible["id"] == question_id:
            raise Invalide("La question cible doit être une autre question du même dossier.")
        if cible["branche_id"] is None:
            raise Invalide("La question cible n'est pas encore rattachée elle-même.")
        branche_id = cible["branche_id"]
    else:
        branche_id = creer_branche(conn, q["dossier_id"], titre_nouvelle_branche or titre_par_defaut(q["texte"]), le)

    # Les autres « suite » (proposées ou acceptées) sont refusées ; la choisie est acceptée.
    conn.execute("UPDATE lien_question SET statut='refuse', origine='humai', decide_par=%s, decide_le=%s "
                 "WHERE question_id=%s AND type='suite' AND statut<>'refuse' "
                 "AND question_liee_id IS DISTINCT FROM %s", (par, le, question_id, question_liee_id))
    if question_liee_id is not None:
        conn.execute(
            "INSERT INTO lien_question (question_id, question_liee_id, type, statut, origine, decide_par, decide_le, cree_le) "
            "VALUES (%s,%s,'suite','accepte','humai',%s,%s,%s) "
            "ON CONFLICT (question_id, question_liee_id) DO UPDATE SET type='suite', statut='accepte', "
            "origine='humai', decide_par=EXCLUDED.decide_par, decide_le=EXCLUDED.decide_le",
            (question_id, question_liee_id, par, le, le))
    conn.execute("UPDATE question SET branche_id=%s, etat_rattachement='rattachee' WHERE id=%s", (branche_id, question_id))
    conn.commit()
    return {"question_id": question_id, "branche_id": branche_id}


def decider_lien(conn: psycopg.Connection, lien_id: int, par: str, accepter: bool, le: datetime | None = None) -> None:
    """Accepter ou refuser un lien « voir aussi » proposé."""
    l = conn.execute("SELECT l.*, q.dossier_id FROM lien_question l JOIN question q ON q.id=l.question_id "
                     "WHERE l.id=%s", (lien_id,)).fetchone()
    if not l:
        raise Introuvable(f"Lien {lien_id} introuvable.")
    _verifier_humai(conn, l["dossier_id"], par)
    conn.execute("UPDATE lien_question SET statut=%s, origine='humai', decide_par=%s, decide_le=%s WHERE id=%s",
                 ("accepte" if accepter else "refuse", par, le or datetime.now(timezone.utc), lien_id))
    conn.commit()


def cloturer_question(conn: psycopg.Connection, question_id: int, par: str, motif: str,
                      le: datetime | None = None) -> None:
    q = conn.execute("SELECT dossier_id FROM question WHERE id=%s", (question_id,)).fetchone()
    if not q:
        raise Introuvable(f"Question {question_id} introuvable.")
    _verifier_humai(conn, q["dossier_id"], par)
    conn.execute("UPDATE question SET close_par=%s, close_le=%s, motif_cloture=%s WHERE id=%s",
                 (par, le or datetime.now(timezone.utc), motif, question_id))
    conn.commit()


def titre_par_defaut(texte: str, n_mots: int = 7) -> str:
    mots = texte.rstrip(" ?!.").split()
    return " ".join(mots[:n_mots]) + ("…" if len(mots) > n_mots else "")


# --- échanges, pièces et CR ---------------------------------------------------

def ajouter_echange(conn: psycopg.Connection, dossier_id: str, humai_id: str, debut: datetime,
                    question_ids: list[int], fin: datetime | None = None, rendez_vous_id: str | None = None,
                    transcript_ref: str | None = None, statut: str = "termine") -> int:
    _verifier_humai(conn, dossier_id, humai_id)
    _verifier_questions(conn, dossier_id, question_ids)
    eid = conn.execute(
        "INSERT INTO echange (dossier_id, humai_id, rendez_vous_id, debut, fin, transcript_ref, statut) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (dossier_id, humai_id, rendez_vous_id, debut, fin, transcript_ref, statut)).fetchone()["id"]
    for qid in question_ids:
        conn.execute("INSERT INTO echange_question VALUES (%s,%s)", (eid, qid))
    conn.commit()
    return eid


def ajouter_piece(conn: psycopg.Connection, dossier_id: str, nom: str, stockage_ref: str, ajoutee_par: str,
                  type_piece: str | None = None, question_id: int | None = None, echange_id: int | None = None,
                  visibilite: str = "dossier", partagee_avec: list[str] | None = None,
                  ajoutee_le: datetime | None = None) -> int:
    _dossier(conn, dossier_id)
    if question_id:
        _verifier_questions(conn, dossier_id, [question_id])
    if echange_id and not conn.execute("SELECT 1 FROM echange WHERE id=%s AND dossier_id=%s",
                                       (echange_id, dossier_id)).fetchone():
        raise Invalide(f"Échange {echange_id} absent du dossier {dossier_id}.")
    pid = conn.execute(
        "INSERT INTO piece (dossier_id, nom, type_piece, stockage_ref, ajoutee_par, ajoutee_le, question_id, "
        "echange_id, visibilite, partagee_avec) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (dossier_id, nom, type_piece, stockage_ref, ajoutee_par, ajoutee_le or datetime.now(timezone.utc),
         question_id, echange_id, visibilite, partagee_avec or [])).fetchone()["id"]
    conn.commit()
    return pid


def ranger_cr(conn: psycopg.Connection, cr: dict, resumeur: Resumeur | None = None) -> dict:
    """Range (ou met à jour) un CR envoyé par le module CR (personne 3a).

    Format attendu : voir docs/contrat_cr.md. À appeler à chaque changement de statut.
    Quand le CR passe « publie », le résumé du dossier est recalculé.
    """
    for champ in ("dossier_id", "echange_id", "statut", "auteur_humai_id", "questions_traitees", "contenu"):
        if cr.get(champ) in (None, "", []):
            raise Invalide(f"Champ obligatoire manquant dans le CR : {champ}")
    did = cr["dossier_id"]
    e = conn.execute("SELECT * FROM echange WHERE id=%s", (cr["echange_id"],)).fetchone()
    if not e or e["dossier_id"] != did:
        raise Invalide(f"L'échange {cr['echange_id']} n'appartient pas au dossier {did}.")
    qids = [q["question_id"] for q in cr["questions_traitees"]]
    _verifier_questions(conn, did, qids)
    if cr["statut"] in ("valide", "publie") and not (cr.get("valide_par") and cr.get("valide_le")):
        raise Invalide("Un CR validé ou publié doit indiquer qui l'a validé et quand.")
    if cr.get("remplace_cr_id"):
        ancien = conn.execute("SELECT * FROM compte_rendu WHERE id=%s", (cr["remplace_cr_id"],)).fetchone()
        if not ancien or ancien["dossier_id"] != did:
            raise Invalide("Le CR remplacé doit exister dans le même dossier.")
    if cr.get("id"):
        existant = conn.execute("SELECT statut, dossier_id FROM compte_rendu WHERE id=%s", (cr["id"],)).fetchone()
        if existant and existant["dossier_id"] != did:
            raise Invalide("Ce CR appartient à un autre dossier.")
        if existant and existant["statut"] == "publie" and cr["statut"] != "publie":
            raise Invalide("Un CR publié ne se modifie pas : créer une nouvelle version (remplace_cr_id).")

    valeurs = (did, cr["echange_id"], cr.get("version", 1), cr.get("remplace_cr_id"), cr["statut"],
               Jsonb(cr["contenu"]), cr["auteur_humai_id"], cr.get("valide_par"), cr.get("valide_le"),
               cr.get("publie_le") or (datetime.now(timezone.utc) if cr["statut"] == "publie" else None))
    colonnes = "dossier_id, echange_id, version, remplace_cr_id, statut, contenu, auteur_humai_id, valide_par, valide_le, publie_le"
    if cr.get("id"):
        cid = conn.execute(
            f"INSERT INTO compte_rendu (id, {colonnes}) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (id) DO UPDATE SET " + ", ".join(f"{c.strip()}=EXCLUDED.{c.strip()}" for c in colonnes.split(","))
            + " RETURNING id", (cr["id"], *valeurs)).fetchone()["id"]
    else:
        cid = conn.execute(f"INSERT INTO compte_rendu ({colonnes}) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                           valeurs).fetchone()["id"]
    conn.execute("DELETE FROM cr_question WHERE cr_id=%s", (cid,))
    for q in cr["questions_traitees"]:
        conn.execute("INSERT INTO cr_question VALUES (%s,%s,%s)", (cid, q["question_id"], q.get("reponse", "complete")))
    if cr["statut"] == "publie":
        # Le CR enrichit la représentation de ses questions pour les rattachements suivants.
        conn.execute("UPDATE question SET embedding=NULL WHERE id = ANY(%s)", (qids,))
    conn.commit()
    if cr["statut"] == "publie":
        mettre_a_jour_resume(conn, did, resumeur)
    return {"cr_id": cid, "statut": cr["statut"]}


def mettre_a_jour_resume(conn: psycopg.Connection, dossier_id: str, resumeur: Resumeur | None = None) -> dict:
    """Recalcule le résumé (bonus « résumé mis à jour à chaque nouveau CR ») et garde l'historique."""
    resumeur = resumeur or ResumeurExtractif()
    parties = resumeur.resumer(charger(conn, dossier_id))
    version = conn.execute("SELECT COALESCE(max(version), 0) + 1 AS v FROM resume_dossier WHERE dossier_id=%s",
                           (dossier_id,)).fetchone()["v"]
    conn.execute("INSERT INTO resume_dossier (dossier_id, version, parties, methode) VALUES (%s,%s,%s,%s)",
                 (dossier_id, version, Jsonb(parties), resumeur.methode))
    conn.commit()
    return {"version": version, "parties": parties}


# --- lecture -------------------------------------------------------------------

def charger(conn: psycopg.Connection, dossier_id: str) -> DonneesDossier:
    """Charge tout le dossier en mémoire (un dossier reste petit : quelques dizaines de lignes)."""
    d = _dossier(conn, dossier_id)
    p = (dossier_id,)

    def lignes(sql: str) -> list[dict]:
        return [dict(r) for r in conn.execute(sql, p)]

    resume = conn.execute("SELECT * FROM resume_dossier WHERE dossier_id=%s ORDER BY version DESC LIMIT 1", p).fetchone()
    return DonneesDossier(
        dossier=dict(d),
        intervenants=lignes("SELECT * FROM intervenant WHERE dossier_id=%s ORDER BY debut"),
        branches=lignes("SELECT * FROM branche WHERE dossier_id=%s ORDER BY creee_le, id"),
        questions=lignes("SELECT id, dossier_id, branche_id, texte, posee_par, posee_le, etat_rattachement, "
                         "close_par, close_le, motif_cloture FROM question WHERE dossier_id=%s ORDER BY posee_le, id"),
        liens=lignes("SELECT l.* FROM lien_question l JOIN question q ON q.id=l.question_id WHERE q.dossier_id=%s"),
        echanges=lignes("SELECT * FROM echange WHERE dossier_id=%s ORDER BY debut"),
        echange_questions=lignes("SELECT eq.* FROM echange_question eq JOIN echange e ON e.id=eq.echange_id "
                                 "WHERE e.dossier_id=%s"),
        pieces=lignes("SELECT * FROM piece WHERE dossier_id=%s ORDER BY ajoutee_le"),
        crs=lignes("SELECT * FROM compte_rendu WHERE dossier_id=%s ORDER BY cree_le, id"),
        cr_questions=lignes("SELECT cq.* FROM cr_question cq JOIN compte_rendu c ON c.id=cq.cr_id WHERE c.dossier_id=%s"),
        resume=dict(resume) if resume else None,
    )


def vue_reprise(conn: psycopg.Connection, dossier_id: str, humai_id: str, maintenant: datetime | None = None) -> dict:
    """Vue de reprise pour ce HumAI (lève AccesRefuse s'il n'a pas accès). L'accès est journalisé."""
    d = charger(conn, dossier_id)
    dr = R.droits_de(d, humai_id, maintenant)
    vue = construire_vue_reprise(d, dr, maintenant)
    journaliser(conn, dossier_id, humai_id, "reprise")
    return vue


def journaliser(conn: psycopg.Connection, dossier_id: str, humai_id: str, vue: str) -> None:
    conn.execute("INSERT INTO journal_acces (dossier_id, humai_id, vue) VALUES (%s,%s,%s)", (dossier_id, humai_id, vue))
    conn.commit()


# --- vérifications ------------------------------------------------------------

def _dossier(conn: psycopg.Connection, dossier_id: str) -> dict:
    d = conn.execute("SELECT * FROM dossier WHERE id=%s", (dossier_id,)).fetchone()
    if not d:
        raise Introuvable(f"Dossier {dossier_id} introuvable.")
    return d


def _verifier_humai(conn: psycopg.Connection, dossier_id: str, humai_id: str) -> None:
    if not conn.execute("SELECT 1 FROM intervenant WHERE dossier_id=%s AND humai_id=%s",
                        (dossier_id, humai_id)).fetchone():
        raise R.AccesRefuse(f"{humai_id} n'intervient pas sur le dossier {dossier_id}.")


def _verifier_questions(conn: psycopg.Connection, dossier_id: str, question_ids: list[int]) -> None:
    if not question_ids:
        return
    trouvees = {r["id"] for r in conn.execute("SELECT id FROM question WHERE dossier_id=%s AND id = ANY(%s)",
                                              (dossier_id, question_ids))}
    if set(question_ids) - trouvees:
        raise Invalide(f"Questions absentes du dossier {dossier_id} : {sorted(set(question_ids) - trouvees)}")
