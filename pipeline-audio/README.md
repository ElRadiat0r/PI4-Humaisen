# HUMAISEN – Pipeline audio et consultation (personne 1, T4)

Ce module couvre la partie « consultation audio » du cahier des charges P127 : **appel audio dans le navigateur**
entre le client et le HumAI, **enregistrement seulement si le consentement est donné**, **transcription** en tâche
de fond, et **transcript JSON versionné** que le compte rendu (P3a) consomme.

## Ce que fait le module

| Socle MVP | Où |
|---|---|
| Démarrer un appel lié à un rendez-vous et à un dossier | `POST /api/consultations/`, `/start/`, `/join/` (LiveKit) |
| Enregistrer seulement avec consentement | `consultations/services.py` (consentement relu à chaque étape, retrait = effacement) |
| Transcrire en tâche asynchrone, fournisseur interchangeable | `consultations/tasks.py` (Celery + Redis), `consultations/stt/` |
| Stocker enregistrements et transcripts, versionnés | `Artifact` `audio_recording` / `transcript`, checksum sha256 |
| Gérer une coupure sans perdre l'audio | `/interrupt/` + reprise, une piste par connexion, morceaux conservés |
| API testée | 149 tests (SQLite et PostgreSQL), doc : `docs/api-consultation.md` |

Bonus déjà présents : **qui parle** (une piste enregistrée par participant : `client` / `humai`), **horodatage**
de chaque segment avec le morceau et la seconde d'origine (pour réécouter l'extrait cité par le CR), **détection de
la langue** (`STT_LANGUAGE` vide).

## Règles appliquées

- Rien au client sans validation humaine : le client voit l'état de la consultation et rejoint l'appel, mais ne lit
  ni l'audio ni le transcript brut (réservés au HumAI et à l'admin). Il lira le CR publié.
- Pas de consentement : appel possible, aucun enregistrement, aucun transcript. Consentement retiré : enregistrements
  arrêtés, audio et transcripts effacés, détecté tout seul à chaque enregistrement du dossier (code de T3, admin)
  et revérifié à chaque requête.
- Aucun nom réel envoyé à LiveKit (identités `client-12`, `humai-7`).
- Chaque lecture du transcript et chaque téléchargement d'audio est journalisé (`AuditEvent`).
- Uniquement des données fictives (`samples/`).

## Installation

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-lock.txt
python manage.py migrate
python manage.py test                       # 149 tests, ~20 s
python manage.py runserver
```

Appel en direct en local (LiveKit + enregistrement par participant, dans Docker) et vraie transcription
(faster-whisper) : voir `docs/pipeline-audio.md`.

## Contrats avec les autres

- **P3a** : `docs/contrats/transcript.schema.json` (contrat v1) + 3 transcripts fictifs dans `samples/transcripts/`.
- **P2** : interface `TranscriptionProvider` dans `backend/consultations/stt/base.py`.
- **T3** : modèles communs provisoires dans `backend/commun_provisoire/`, accessibles par un seul fichier
  (`backend/consultations/commun.py`) pour être remplacés par les vrais.
- Détails et questions ouvertes : `docs/pipeline-audio.md`, section « Ce qui dépend des autres ».
