# API de consultation (module P1 — pipeline audio)

Préfixe : `/api/`. Toutes les routes exigent un utilisateur connecté (l'authentification est celle de T3 ;
en attendant, session Django ou Basic Auth), sauf le webhook LiveKit, authentifié par sa signature.

## Droits

Seuls le client du dossier, le HumAI du rendez-vous et un admin (`is_staff`) voient une consultation. Pour tout
autre utilisateur, elle n'existe pas : réponse `404`. Ensuite, l'action dépend du rôle (`403 role_not_allowed`
sinon) :

| Action | Client | HumAI | Admin |
|---|:-:|:-:|:-:|
| Créer la consultation, voir son état, rejoindre l'appel (`/join/`) | ✔ | ✔ | ✔ (écoute sans micro) |
| Démarrer / reprendre, couper, terminer l'appel | | ✔ | ✔ |
| Déposer un enregistrement, (re)lancer la transcription | | ✔ | ✔ |
| Lire le transcript brut et les enregistrements | | ✔ | ✔ |

Le client ne lit jamais le transcript brut (texte machine non relu) : il lira le compte rendu validé et publié par le
HumAI (module P3a). Règle du partenaire : rien au client sans validation humaine. Pour la même raison, `last_error`
(message technique) est toujours vide dans les réponses faites au client.
Chaque lecture du transcript et chaque téléchargement d'un enregistrement est écrit dans le journal d'audit.

**Consentement relu à chaque requête** : si le dossier n'autorise plus l'enregistrement, l'audio et les transcripts
de la consultation sont effacés avant de répondre (même si le retrait n'a pas été signalé au module).

## Erreurs métier

Corps : `{"code": "...", "detail": "..."}`.

| HTTP | `code` | Quand |
|---|---|---|
| 409 | `invalid_transition` | Action impossible depuis l'état actuel (ex. terminer un appel non démarré) |
| 409 | `not_allowed_in_state` | Dépôt, transcription ou `/join/` impossible dans cet état ; enregistrements encore attendus |
| 403 | `role_not_allowed` | Le rôle ne permet pas l'action (ex. le client demande le transcript) |
| 403 | `recording_not_allowed` | Pas (ou plus) de consentement à l'enregistrement (dépôt, transcription) |
| 400 | `invalid_recording` | Fichier refusé (extension, vide, contenu qui n'est pas de l'audio, trop de morceaux) |
| 413 | `invalid_recording` | Fichier trop volumineux : refusé avant d'être reçu |
| 404 | `no_transcript` | Pas (encore) de transcript, ou version inexistante |
| 503 | `livekit_unavailable` | Le serveur d'appel ne répond pas : réessayer `/join/` (aussi tant que l'arrêt d'un enregistrement après retrait du consentement n'a pas pu être fait) |

## Cycle de vie

```
scheduled → in_progress ⇄ interrupted
                 ↓              ↓
               ended ──(pas de consentement)──→ closed_no_recording
                 ↓                                      ↑
            transcribing ⇄ transcription_failed         │ consentement retiré :
                 ↓   ↑                                  │ audio et transcripts effacés
            transcribed (nouvelle version) ─────────────┘
```

- `ended` avec consentement mais sans audio reçu reste en attente : le dépôt d'un fichier, ou l'arrivée du dernier
  enregistrement LiveKit, déclenche la transcription.
- Pendant un appel LiveKit, la transcription ne part que quand **toutes** les pistes enregistrées sont arrivées.
- `interrupted` : coupure (route `/interrupt/`, ou salle LiveKit vidée sans `/end/`). Les morceaux déjà reçus sont
  gardés ; reprise par `/start/`.
- **Appels abandonnés** : une coupure jamais reprise depuis `CALL_INTERRUPTED_TIMEOUT_S` (30 min), ou un appel
  `in_progress` depuis plus de `CALL_MAX_DURATION_S` (6 h), est terminé automatiquement par la commande
  `terminer_appels_abandonnes` (comme un `/end/` : l'audio reçu est transcrit).

---

## POST /api/consultations/ — créer la consultation d'un rendez-vous

Idempotent : si elle existe déjà, renvoie la même avec `200` au lieu de `201`. Tous les participants.

```http
POST /api/consultations/
Content-Type: application/json

{"appointment_id": "0cdc0e3b-0f46-5392-8afe-740c4e729143"}
```

`201 Created`

```json
{
  "id": "a3e38750-e711-5683-9b18-6063a2aef95d",
  "appointment_id": "0cdc0e3b-0f46-5392-8afe-740c4e729143",
  "project_id": "875e86df-e258-58a3-a0da-0223eb775a6f",
  "mode": "audio",
  "status": "scheduled",
  "started_at": null,
  "ended_at": null,
  "recording_allowed": false,
  "room_name": "",
  "transcript_version": 0,
  "recordings_count": 0,
  "last_error": "",
  "created_at": "2026-11-20T14:00:00+01:00",
  "updated_at": "2026-11-20T14:00:00+01:00",
  "my_role": "humai"
}
```

`my_role` (`client`, `humai`, `admin`) indique au front quels boutons afficher.

## GET /api/consultations/{id}/ — état

`200 OK`, même corps que ci-dessus. Tous les participants.

## POST /api/consultations/{id}/start/ — démarrer ou reprendre l'appel (HumAI, admin)

Depuis `scheduled` ou `interrupted`. Copie le consentement du dossier dans `recording_allowed` (relu à chaque reprise :
s'il a été retiré entre-temps, les morceaux déjà enregistrés sont effacés). Crée la salle LiveKit, avec
l'enregistrement automatique de chaque piste si le consentement le permet (si le consentement a été donné pendant une
coupure, la salle est remplacée pour que la suite soit enregistrée). Renvoie aussi de quoi rejoindre la salle
(`join`, voir `/join/`).

```json
{
  "id": "a3e38750-e711-5683-9b18-6063a2aef95d",
  "status": "in_progress",
  "started_at": "2026-11-20T14:02:10+01:00",
  "recording_allowed": true,
  "room_name": "consultation-a3e38750-e711-5683-9b18-6063a2aef95d",
  "...": "...",
  "join": {
    "room_name": "consultation-a3e38750-e711-5683-9b18-6063a2aef95d",
    "url": "ws://localhost:7880",
    "token": "eyJhbGciOiJIUzI1NiIs…",
    "identity": "humai-7",
    "recording": true
  }
}
```

## POST /api/consultations/{id}/join/ — rejoindre la salle (tous les participants)

Seulement à l'état `in_progress` (sinon `409 not_allowed_in_state` : l'appel n'a pas commencé, ou il est coupé).
Peut être rappelé autant que nécessaire : deuxième participant, page rechargée, reconnexion. Chaque appel renvoie un
jeton neuf (valable `LIVEKIT_TOKEN_TTL_S`, 2 h par défaut).

`200 OK`

```json
{
  "room_name": "consultation-a3e38750-e711-5683-9b18-6063a2aef95d",
  "url": "ws://localhost:7880",
  "token": "eyJhbGciOiJIUzI1NiIs…",
  "identity": "client-12",
  "recording": true
}
```

- `identity` : `rôle-id_utilisateur`. Aucun nom réel n'est envoyé à LiveKit (nom affiché : « Client », « HumAI »).
- Le jeton ne permet de publier **que le micro** : caméra et partage d'écran sont refusés par le serveur LiveKit
  (vérifié en réel). Le jeton de l'admin ne permet pas de publier du tout.
- `recording` : l'appel sera enregistré (une piste par participant). Le front doit l'afficher. **L'enregistrement
  d'une piste démarre 1 à 3 s après la connexion** : le front n'annonce « enregistrement actif » qu'à l'événement
  LiveKit `RoomEvent.RecordingStatusChanged` / `room.isRecording` (voir la page `/test-appel/`), sinon les premiers
  mots sont perdus.
- Sans LiveKit configuré : `url`, `token` et `identity` valent `null` (le dépôt de fichier reste possible).

Côté navigateur (`livekit-client`) :

```js
const room = new LivekitClient.Room();
await room.connect(join.url, join.token);
await room.localParticipant.setMicrophoneEnabled(true);
```

## POST /api/consultations/{id}/interrupt/ — coupure (HumAI, admin)

`in_progress` → `interrupted`. L'audio déjà reçu est gardé ; reprise par `/start/`. LiveKit fait de même tout seul
quand la salle se vide sans `/end/` (webhook `room_finished`), si quelqu'un y était entré.

## POST /api/consultations/{id}/end/ — terminer l'appel (HumAI, admin)

Ferme la salle LiveKit (tout le monde est déconnecté, les enregistrements se terminent), puis :

- sans consentement → `closed_no_recording` (état final) ;
- avec consentement et tout l'audio reçu → `transcribing`, puis `transcribed` ou `transcription_failed` ;
- avec consentement mais des enregistrements encore attendus (ou aucun audio) → reste `ended` ; la transcription
  part à l'arrivée du dernier.

`200 OK` : l'état de la consultation. En mode `TRANSCRIPTION_MODE=sync`, la transcription est déjà faite quand la
réponse arrive ; en mode `celery`, l'état est `transcribing` et le front relit `GET /api/consultations/{id}/`.

## POST /api/consultations/{id}/recording/ — déposer un fichier audio (HumAI, admin ; test / secours)

`multipart/form-data`, champ `file`. Extensions : wav, mp3, m4a, ogg, oga, opus, webm, flac, mp4 ; le contenu doit
être un conteneur audio reconnu ; 200 Mo max (`RECORDING_MAX_MB`, vérifié avant de recevoir le fichier : `413`) ;
50 morceaux déposés au plus par consultation (`RECORDING_MAX_PARTS`). Chaque dépôt ajoute un **morceau** (1, 2, ...).
Pendant l'appel (`in_progress`, `interrupted`) le morceau est seulement rangé ; après la fin (`ended`) la
transcription part aussitôt. Les morceaux déposés à la main sont mis bout à bout (pas d'heure réelle, locuteur
`unknown`).

```bash
curl -u humai:motdepasse -F "file=@samples/audio/consultation-fictive-01.wav" \
     http://localhost:8000/api/consultations/a3e38750-.../recording/
```

`201 Created` : l'état de la consultation (`recordings_count` incrémenté).
Sans consentement : `403 recording_not_allowed`, rien n'est stocké.

## POST /api/consultations/{id}/transcribe/ — relancer la transcription (HumAI, admin)

Depuis `transcription_failed` (relance) ou `transcribed` (nouvelle version, l'ancienne est conservée). Sans
consentement : `403 recording_not_allowed`.

`202 Accepted` : l'état de la consultation.

## GET /api/consultations/{id}/transcript/ — transcript (HumAI, admin)

Dernière version, ou `?version=N`. Format : `docs/contrats/transcript.schema.json` (contrat v1).

`200 OK`

```json
{
  "schema_version": 1,
  "consultation_id": "a3e38750-e711-5683-9b18-6063a2aef95d",
  "appointment_id": "0cdc0e3b-0f46-5392-8afe-740c4e729143",
  "project_id": "875e86df-e258-58a3-a0da-0223eb775a6f",
  "version": 1,
  "language": "fr",
  "duration_s": 12.18,
  "stt_provider": "faster-whisper",
  "stt_model": "base",
  "created_at": "2026-11-20T16:02:58Z",
  "segments": [
    {"id": 0, "start": 0.0, "end": 3.2, "speaker": "client",
     "text": "Le propriétaire ne m'a pas rendu le dépôt de garantie.", "recording_part": 2, "recording_offset_s": 0.0},
    {"id": 1, "start": 4.0, "end": 8.0, "speaker": "humai",
     "text": "Bonjour, je vous écoute, avez-vous fait un état des lieux de sortie ?",
     "recording_part": 1, "recording_offset_s": 4.02}
  ],
  "full_text": "Le propriétaire ne m'a pas rendu le dépôt de garantie. Bonjour, je vous écoute, avez-vous fait un état des lieux de sortie ?"
}
```

- `id` : rang du segment dans cette version ; un CR cite un passage par `(version, id)`.
- `recording_part` + `recording_offset_s` : de quel morceau vient le segment et à quelle seconde, pour réécouter
  l'extrait (`GET /recordings/{part}/`).
- Appel LiveKit : `speaker` vaut `client` ou `humai` (une piste par participant) et les répliques sont dans l'ordre
  réel ; deux segments peuvent se chevaucher si les deux parlent en même temps.

## GET /api/consultations/{id}/recordings/ — liste des morceaux (HumAI, admin)

`200 OK`

```json
[
  {"part": 1, "checksum": "9f2c…(sha256)", "size_bytes": 132165, "content_type": "",
   "source": "livekit", "speaker": "humai", "started_at": "2026-11-20T16:02:00.200445+00:00",
   "created_at": "2026-11-20T17:02:13+01:00",
   "download_url": "http://localhost:8000/api/consultations/a3e38750-.../recordings/1/"}
]
```

## GET /api/consultations/{id}/recordings/{part}/ — télécharger un morceau (HumAI, admin)

`200 OK`, le fichier audio en pièce jointe.

## POST /api/webhooks/livekit/ — notifications du serveur LiveKit

Appelé par LiveKit, pas par le front. `Authorization` : jeton signé avec la clé API (vérifié, avec l'empreinte du
corps) ; sinon `401 invalid_signature`. Chaque notification n'est traitée qu'une fois (identifiant mémorisé) :
renvoyée deux fois, la seconde répond `{"result": "duplicate"}` sans rien refaire. Événements utilisés :

| Événement | Effet |
|---|---|
| `egress_started`, `egress_updated` | L'enregistrement de la piste est suivi (la transcription l'attendra) |
| `egress_ended` | Fichier fini (ou arrêté par la limite de durée de LiveKit) : rangé comme morceau (locuteur, heure de début), copie de l'egress effacée ; transcription si c'était le dernier attendu et l'appel terminé. Piste en échec ou piste vidéo : fichier effacé, rien de rangé |
| `participant_joined` | Mémorisé : sert à distinguer une vraie coupure d'une salle fermée faute de participants |
| `room_finished` | Salle vidée sans `/end/` : la consultation passe en `interrupted`, sauf si personne n'y était entré (l'appel reste ouvert, `/join/` recrée la salle) ou si la salle existe de nouveau (notification en retard) |

Réponse `200 {"result": "ok" | "duplicate" | "ignored"}`. Corps illisible : `400 invalid_body`. Route absente
(`404`) si LiveKit n'est pas configuré.
