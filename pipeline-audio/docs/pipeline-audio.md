# Module P1 — Pipeline audio et consultation

Appel audio entre le client et le HumAI dans le navigateur (LiveKit), enregistrement d'une piste par participant
**seulement si le consentement est donné**, transcription en tâche de fond, transcript JSON versionné lu par P3a
pour le compte rendu. API : `docs/api-consultation.md`. Contrat du transcript : `docs/contrats/transcript.schema.json`.

## Lancer en local

Python 3.11 ou plus (testé en 3.13).

```bash
cd backend
python -m venv .venv && . .venv/bin/activate     # Windows : .venv\Scripts\activate
pip install -r requirements-lock.txt               # versions exactes testées (ou requirements.txt)
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
python manage.py test                              # 149 tests, ~20 s, sans Redis, LiveKit ni modèle
```

Les tests fixent eux-mêmes leurs réglages : un `.env` de développement (mode celery, vrai LiveKit) ne les change pas.

`manage.py` active le mode debug par défaut (développement). Ailleurs (`wsgi.py`, worker Celery), le debug est coupé
par défaut et `DJANGO_SECRET_KEY` est **obligatoire** : sans elle, le démarrage échoue. Variables :
`backend/.env.example`. Avant une mise en production : `python manage.py check --deploy`, et `DJANGO_HTTPS=1`
derrière le proxy HTTPS (redirection, cookies sécurisés, HSTS ; le proxy doit fixer `X-Forwarded-Proto`). Le webhook
LiveKit (`/api/webhooks/`) n'est pas redirigé : il arrive souvent en http interne, et une redirection le perdrait.

Tâches à lancer régulièrement (cron toutes les 5 min, ou Celery beat ; `purger_audio` une fois par jour) :

```bash
python manage.py synchroniser_livekit          # webhooks perdus, arrêts d'enregistrement à refaire, pistes orphelines
python manage.py terminer_appels_abandonnes    # coupures jamais reprises (30 min), appels de plus de 6 h
python manage.py relancer_transcriptions       # transcriptions bloquées (worker perdu)
python manage.py purger_audio                  # durée de conservation (désactivée tant qu'elle n'est pas fixée)
```

Base : SQLite sans `POSTGRES_DB` (dev rapide), sinon PostgreSQL. C'est la base commune de l'équipe, la même que
`humaisen-kb` (P4) et `humaisen-dossier` (P3b) : `pgvector/pgvector:pg16`, utilisateur et mot de passe `postgres`,
base `humaisen`. Si celle de `humaisen-kb` tourne déjà, l'utiliser telle quelle ; les tables Django
(`consultations_*`, `auth_*`, `django_*`) ne recoupent pas les leurs.

```bash
docker compose up -d postgres                      # POSTGRES_HOST_PORT=55432 si 5432 est déjà pris
POSTGRES_DB=humaisen POSTGRES_USER=postgres POSTGRES_PASSWORD=postgres python manage.py test
```

`POSTGRES_HOST` vaut `127.0.0.1` par défaut, pas `localhost` : sous Windows, `localhost` essaie d'abord `::1`, où le
conteneur (qui n'écoute que sur 127.0.0.1) ne répond pas, et chaque connexion attend une minute.

Les tests de concurrence (verrous) ne tournent que sur PostgreSQL : SQLite ignore `select_for_update`.

### Vraie transcription

```bash
pip install -r requirements-stt.txt                # faster-whisper (av<16 obligatoire avec faster-whisper 1.2.1)
export STT_PROVIDER=faster-whisper STT_MODEL=small # « base » pour aller vite, « small » pour la qualité
export STT_LANGUAGE=fr                             # vide = détection automatique de la langue
RUN_STT_TESTS=1 python manage.py test consultations.tests.test_faster_whisper
```

### Transcription par Celery (`TRANSCRIPTION_MODE=celery`, recommandé dès qu'on sort du dev)

```bash
docker compose up -d redis
export TRANSCRIPTION_MODE=celery CELERY_BROKER_URL=redis://localhost:6379/0
DJANGO_DEBUG=1 celery -A config worker -l info --concurrency=1   # Windows : ajouter --pool=solo
```

- Erreur passagère : relance `TRANSCRIPTION_MAX_RETRIES` fois (3), délai doublé (30, 60, 120 s), puis
  `transcription_failed` ; `POST /transcribe/` relance à la main.
- Erreur définitive (audio illisible, moteur absent) : échec immédiat, sans relance.
- Worker tué en pleine transcription : Celery rejoue la tâche (`acks_late`) ; les essais sont comptés en base, donc
  pas de boucle infinie sur un fichier qui fait planter le worker.
- Redis injoignable au moment de la mise en file : `transcription_failed` (relançable), jamais bloqué.
- Limite de temps par essai : `TRANSCRIPTION_TIME_LIMIT_S` (1 h). Filet de sécurité :
  `python manage.py relancer_transcriptions` reprend celles en `transcribing` sans aucun essai commencé depuis
  `TRANSCRIPTION_STUCK_AFTER_S` (par défaut un essai complet + le plus long délai de relance + 10 min : une série
  qui travaille encore n'est jamais doublée). À lancer régulièrement.
- `--concurrency=1` : une transcription Whisper occupe déjà tout le processeur.

### Appel en direct (LiveKit auto-hébergé, développement)

```bash
docker compose --profile livekit up -d             # redis + livekit-server + egress (configs : deploy/livekit/)
export LIVEKIT_URL=ws://localhost:7880 LIVEKIT_API_KEY=devkey \
       LIVEKIT_API_SECRET=humaisen-dev-secret-0123456789abcdef \
       LIVEKIT_EGRESS_DIR=/out LIVEKIT_RECORDINGS_DIR="$PWD/../deploy/livekit/recordings" \
       DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,host.docker.internal
python manage.py runserver 0.0.0.0:8000            # le webhook arrive de Docker par host.docker.internal
```

Puis ouvrir `http://localhost:8000/test-appel/` (connecté dans `/admin/` avec le compte du HumAI ; une fenêtre privée
avec celui du client). Sous Linux, rendre `deploy/livekit/recordings` inscriptible par l'egress (`chmod 777`).
Sous Git Bash, `export MSYS2_ENV_CONV_EXCL=LIVEKIT_EGRESS_DIR`, sinon `/out` est réécrit en chemin Windows (le
contrôle `consultations.E001` le signale au démarrage). Les services du `docker-compose.yml` n'écoutent que sur
`127.0.0.1` : les clés et mots de passe de dev sont publics (`check --deploy` signale le secret LiveKit de dev, W004).

Vérifié de bout en bout :
- 2026-11-20 : serveur LiveKit et egress réels, deux participants simulés (`lk room join --publish piste.ogg`), deux
  pistes rangées avec leur locuteur, transcription faster-whisper dans l'ordre réel ; vrai worker Celery.
- 2026-11-21, après l'audit : deux participants réels (SDK Python `livekit`) connectés **avec les jetons donnés par
  Django** ; la caméra du client est refusée par le serveur, seules les deux pistes audio sont enregistrées ; tout le
  monde part sans `/end/` → `room_finished` → `interrupted` (vérification réelle `list_rooms`) ; reprise, fin,
  transcription faster-whisper dans l'ordre réel ; vue client sans `last_error`, transcript refusé au client (403) ;
  dossier de l'egress vide. LiveKit arrêté → `LiveKitUnavailable` (erreur réseau réelle bien reconnue).

## Organisation du code

| Fichier | Rôle |
|---|---|
| `consultations/models.py` | `Consultation`, états, transitions permises ; `LiveKitEgress` (un enregistrement de piste), `LiveKitWebhookEvent` (notifications déjà traitées) |
| `consultations/services.py` | Règles métier : démarrer, rejoindre, couper, terminer, déposer, transcrire, **consentement** |
| `consultations/livekit.py` | Salle, jetons, enregistrement par piste, webhook, rangement des fichiers, réconciliation |
| `consultations/tasks.py` | Transcription (« sync » ou tâche Celery), essais bornés, tâches bloquées |
| `consultations/transcript.py` | Assemblage du transcript (contrat P3a) : pistes horodatées fusionnées par temps, sinon bout à bout |
| `consultations/stt/` | Interface `TranscriptionProvider` + adaptateurs `fake` et `faster-whisper` |
| `consultations/permissions.py` | Qui voit quoi, qui fait quoi (client / HumAI / admin) |
| `consultations/views.py` | API REST, webhook, page de test |
| `consultations/checks.py` | Contrôles de configuration (`check`, `check --deploy`) |
| `consultations/commun.py` | **Seul** accès au modèle commun (aujourd'hui `commun_provisoire`) et lecture du consentement |
| `consultations/signals.py` | Retrait du consentement détecté à chaque enregistrement d'un dossier (code de T3, admin) |
| `consultations/uploads.py` | Limite de taille des dépôts, appliquée avant de recevoir le fichier |
| `consultations/management/commands/` | `synchroniser_livekit`, `terminer_appels_abandonnes`, `relancer_transcriptions`, `purger_audio` |
| `commun_provisoire/` | **Provisoire** : Project, Appointment, Artifact, AuditEvent minimaux, en attendant T3 |

## Choix techniques

- **Les vues n'ont aucune logique** : tout passe par `services.py`, appelé aussi par le webhook et les commandes.
- **Une piste enregistrée par participant** (« auto track egress » configuré à la création de la salle) plutôt
  qu'un mixage : on sait qui parle sans diarisation, et chaque fichier porte son heure de début réelle, ce qui permet
  de remettre les répliques dans l'ordre. Une reconnexion produit une nouvelle piste, donc une coupure ne perd rien.
- **La salle n'est créée que par Django** (`room.auto_create: false`) : c'est elle qui porte l'enregistrement ; un
  participant ne peut pas recréer une salle sans enregistrement en se reconnectant. Le jeton ne permet de publier
  que le micro (une caméra serait enregistrée elle aussi) ; par prudence, une piste qui n'est pas de l'audio n'est
  jamais rangée.
- **Coupure ou abandon** : `room_finished` ne vaut coupure que si quelqu'un est entré dans la salle (sinon le client
  en retard pourrait ne plus entrer) et si la salle n'existe pas de nouveau (notification en retard). Une coupure
  jamais reprise, ou un appel interminable, est terminé par `terminer_appels_abandonnes` : rien ne reste ouvert
  indéfiniment (ni transcription manquée, ni audio jamais purgé).
- **Webhooks non garantis** (documentation LiveKit) : chaque notification est dédoublonnée par son identifiant,
  une notification « en cours » arrivée après la fin d'une piste est ignorée, et l'état des enregistrements est relu
  chez LiveKit à `/end/` et par `synchroniser_livekit`. Après `/end/`, une piste encore attendue l'est au plus
  `LIVEKIT_EGRESS_GRACE_S` (15 min), **même si LiveKit reste injoignable** ; ensuite on transcrit ce qui est arrivé.
  Une piste arrêtée par la limite de durée de LiveKit est gardée (son audio est complet jusque-là). Si aucune piste
  n'est utilisable, la consultation reste `ended` avec un message dans `last_error`, et le dépôt manuel reste possible.
- **Pas de fichier audio laissé à l'abandon** : une piste non rangée (arrivée trop tard, refusée, en échec, vidéo)
  est effacée du dossier de l'egress ; `synchroniser_livekit` balaie aussi les dossiers que plus rien n'attend
  (appel transcrit, en échec ou clos ; salle inconnue). Il ne touche jamais un appel en cours, coupé ou terminé sans
  transcription : le fichier peut être la seule copie de l'audio (webhooks perdus et LiveKit en panne à la fin) et
  reste récupérable à la main. La base retient si la salle ouverte enregistre et son identifiant LiveKit : une salle
  à la mauvaise consigne est remplacée au `/join/` suivant, et une notification d'une salle remplacée est
  reconnue. Un retrait de consentement efface les pistes pas encore notifiées et supprime la salle (qui porte
  la consigne d'enregistrement) pour qu'aucune piste republiée ne soit réenregistrée ; si LiveKit est injoignable à
  ce moment, l'arrêt est refait (`synchroniser_livekit`) et `/join/` est refusé en attendant. Limite : un fichier
  qu'on ne peut pas effacer (ouvert par un autre programme, stockage en panne) est signalé dans les journaux
  (niveau ERROR) et reste à effacer à la main.
- **Téléchargement sûr** : un enregistrement est toujours servi en pièce jointe avec un type audio déduit de
  l'extension, jamais celui déclaré à l'envoi.
- **Consentement** lu à un seul endroit (`commun.project_allows_recording`) et appliqué partout : à chaque requête de
  l'API (lectures comprises), à la création de la salle (relu juste après, contre un retrait simultané), au dépôt, à
  la fin, avant et après la transcription. Retiré : enregistrements arrêtés, audio et transcripts effacés (fichiers
  compris, après validation en base), consultation close. Le retrait est détecté **tout seul** à chaque
  enregistrement d'un dossier sans consentement (`signals.py` : code de T3, admin Django) ; T3 n'a rien à brancher
  (`services.on_consent_withdrawn(projet)` reste disponible). Une consultation en erreur n'empêche pas les autres.
- **Fournisseur de transcription interchangeable** : le module ne connaît que `get_provider().transcribe(path,
  language)`. La passerelle de P2 sera un adaptateur de plus (il peut lire le fichier et l'envoyer à un service distant).
- **Stockage** : tout passe par `default_storage` ; un stockage S3 (django-storages) se branche dans `STORAGES`.
- **Versions** : chaque transcription crée un nouvel `Artifact` `transcript` (v1, v2...) ; les morceaux sont des
  `Artifact` `audio_recording` numérotés (unicité garantie en base). Checksum sha256 sur tout.
- **Journal** : chaque action écrit un `AuditEvent`, y compris les lectures du transcript et les téléchargements ; la
  transcription y note sa durée, la durée audio, le rapport des deux et le nombre d'essais.

## Limites connues

- **Les 1 à 3 premières secondes de chaque piste sont perdues** : l'egress démarre après la publication du micro.
  Le front doit afficher « enregistrement actif » seulement à `RoomEvent.RecordingStatusChanged` (fait dans
  `/test-appel/`), et le HumAI commencer après.
- **LiveKit Cloud** : il ne peut pas écrire de fichier local, seulement dans un bucket S3 / GCS / Azure, et l'offre
  gratuite ne compte que 60 min d'enregistrement de pistes par mois (soit ~30 min d'appel à deux). L'enregistrement
  vers un bucket n'est **pas encore codé** : `livekit.ensure_room` (sortie S3 de `AutoTrackEgress`) et
  `livekit.ingest` (lecture du fichier depuis le bucket) sont les deux endroits à compléter. Recommandation :
  LiveKit auto-hébergé (docker compose) sur le serveur de démo.
- En mode `sync`, la transcription bloque la requête : réservé au dev (`check --deploy` le signale).
- La durée de conservation de l'audio n'est pas fixée : `purger_audio` (audio des appels terminés depuis N jours,
  transcrits ou non ; le transcript est gardé) est prêt mais désactivé (`RECORDING_RETENTION_DAYS=0`).
- `manage.py` active le debug par défaut : c'est voulu (outil de dev). En production, l'application tourne par
  `wsgi.py` et le worker Celery, qui refusent de démarrer sans `DJANGO_SECRET_KEY` et sans `DJANGO_DEBUG=1` explicite.

## Ce qui dépend des autres (à faire valider)

Messages prêts à envoyer (brouillons, dépôt personnel seulement) : `docs/messages-equipe.md`.

| Sujet | Avec qui | État |
|---|---|---|
| Modèles `Project`, `Appointment`, `Artifact`, `AuditEvent` | T3 | Stubs dans `commun_provisoire/`. Remplacement : `consultations/commun.py` uniquement, puis régénérer les migrations de `consultations` |
| Forme des consentements (client **et HumAI**) | T3 | Lu à un seul endroit : `commun.project_allows_recording()` ; aujourd'hui seul le client consent |
| Retrait du consentement | T3 | Détecté tout seul (signal sur l'enregistrement du dossier) : à confirmer que le consentement est bien porté par le dossier |
| Journal d'audit et fichiers modifiables dans l'admin | T3 | `AuditEvent` / `Artifact` en lecture seule dans l'admin (leurs modèles) |
| Sens de `is_staff` (= admin : voit toutes les consultations) | T3 / P4 | À confirmer, ou passer à un groupe / une permission dédiée |
| HTTPS, limite de taille au proxy, Redis avec mot de passe, tâches régulières | déploiement | `DJANGO_HTTPS=1` prêt ; voir « Lancer en local » |
| Lien `Artifact` → objet propriétaire | T3 / P3b | Proposé : `owner_type` + `owner_id` (générique) |
| Format du transcript (contrat v1) | P3a | Schéma + 3 exemples dans `samples/transcripts/` |
| Interface `TranscriptionProvider` / `TranscriptResult` | P2 | `consultations/stt/base.py`, à aligner sur sa passerelle |
| File de tâches | équipes | Celery + Redis branché et vérifié avec un vrai worker ; `sync` par défaut en dev |
| Stockage de production, hébergement de LiveKit | équipes | `default_storage` prêt pour S3 ; LiveKit auto-hébergé recommandé |
| Version de Django | T3 | `Django>=5.2,<7` ; testé en 6.1 |
| Durée de conservation de l'audio | partenaire | `RECORDING_RETENTION_DAYS`, désactivé |
