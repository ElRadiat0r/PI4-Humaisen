# Contrat d'intégration HUMAISEN

Base `/api/`, JSON UTF-8 ; JWT `Authorization: Bearer <access>`.
Rôles `client`, `humai`, `admin`, connexion par e-mail. Dates ISO 8601 avec fuseau.
Les objets sont réels en base : aucune création de compte, dossier ou résultat factice côté navigateur.
Les dates et statuts serveur font autorité. Erreurs 400 validation, 401 session,
403 permission, 404 objet inaccessible, 409 conflit métier ; afficher leur message.

## Routes existantes

- `auth/register/` POST `{email,password,role}` ; `auth/login/` POST → `{user,tokens:{access,refresh}}`.
  `auth/me/` GET ; `auth/token/refresh/` POST `{refresh}` ; `auth/logout/` POST `{refresh}`.
- `projects/` GET/POST ; `{id}/` GET/PATCH/DELETE ; `{id}/submit/`, `{id}/cancel/` POST.
  Champs d'écriture : `title`, `description`, `domain`, `consent_data_processing`, `consent_ai_analysis`.
  Domaines `FINANCE`, `LEGAL`, `IT`, `HR`, `MARKETING`, `INDUSTRY`, `MANAGEMENT`, `OTHER`.
- `projects/{id}/attachments/` GET/POST multipart `file` ; `{attachmentId}/` DELETE.
  Les téléchargements passent par `{attachmentId}/download/`, JWT requis.
- `experts/` GET, `{id}/` GET ; `experts/me/` GET/PATCH crée le profil HumAI si nécessaire.
  Champs : `bio`, `former_profession`, `years_experience`, `level` (1–3), `timezone`,
  `is_active`, `skills:[{skill:<id>,level:1..3}]`. `skills/` GET (admin : CRUD).
  `experts/{id}/verify/` et `reject/` POST, admin uniquement ; refus `{reason}`.
- `availability/` GET/POST ; `{id}/` GET/PATCH/DELETE ; `{id}/block/`, `unblock/` POST.
  Champs : `expert_id` (ID ExpertProfile), `starts_at`, `ends_at`, `is_available`, `note`.
- `appointments/` GET/POST `{project_id,expert_id,slot}` ; `{id}/` GET ;
  `{id}/cancel/` POST `{reason?}` ; `{id}/reschedule/` POST `{slot_id}`.
- `matching/` POST `{required_skills:["Python"],starts_at,ends_at,candidates?:[{expert_id}]}`
  → `{results:[{expert_id,slot_ids,score,justification}]}` ; seuls les `slot_ids`
  entièrement réservables sont proposés, à partir des profils et compétences de la base.

## Consultation (lots 5–7)

Une consultation métier est créée par le serveur pour chaque rendez-vous, sans audio.
`consultation_id` en réponse est son vrai ID. L'ancien entier éventuel reste dans
`legacy_consultation_id` en lecture seule : aucune fausse date de consultation passée.
`consultations/` GET et `{id}/` GET : champs `id`, `appointment`, `project_id`,
`expert_id`, `status`, `started_at`, `completed_at`, `created_at`.
`{id}/start/` et `{id}/complete/` POST, uniquement l'HumAI affecté. Statuts
`planned`, `in_progress`, `completed`, `cancelled`. Démarrer fait passer le dossier
`SCHEDULED → IN_PROGRESS`. Terminer marque le rendez-vous `completed`, le dossier
reste `IN_PROGRESS` en attendant la restitution P5. Répéter une action déjà effectuée
est idempotent ; annuler/replanifier une consultation commencée est refusé (409).
L'expert déclenche manuellement le début, sans prétendre qu'un appel audio a eu lieu.

## Disponibilités récurrentes (lots 8–9)

`availability-rules/` GET/POST, `{id}/` GET/PATCH/DELETE ; champs `id`, `expert_id`,
`weekdays` (0=lundi..6=dimanche), `start_time`, `end_time` (HH:mm),
`date_from`, `date_to` (inclusives), `timezone`, `is_active`.
Défaut : fuseau du profil expert, aujourd'hui local jusqu'à J+27 (4 semaines),
maximum 90 jours, plage dans la journée (pas de traversée de minuit).
Création/modification matérialisent les occurrences futures ; `{id}/generate/` POST
relance la génération idempotente et renvoie `{rule,created,warnings}`.
Création/PATCH renvoient le même objet règle avec `generation:{created,warnings}`.
Les heures inexistantes au changement d'heure sont ignorées avec avertissement ;
les heures ambiguës utilisent la première occurrence (fold=0). Stockage UTC.
Modifier/désactiver/supprimer une règle ne déplace jamais un rendez-vous confirmé :
occurrences réservées et historique sont conservés, seules futures non réservées
sont régénérées/retirées. Les créneaux manuels ne sont pas modifiés.
`{id}/exceptions/` GET/POST `{date,reason?}` ; DELETE
`{id}/exceptions/{exceptionId}/` réactive la date puis régénère. Une exception
concerne cette règle et cette date locale ; 409 si son occurrence est réservée.
Seul propriétaire expert/admin écrit ; les utilisateurs connectés lisent les disponibilités.

## Rappels dans l'application (lots 10–11)

`notifications/` GET → liste `{id,appointment,project_id,starts_at,lead_minutes,
message,read_at,created_at}` ; `{id}/read/` POST → objet marqué lu.
À chaque GET, le serveur crée les rappels dont le seuil 24h/1h est franchi,
pour le propriétaire client et l'expert, jusqu'au début du rendez-vous uniquement.
Unicité par destinataire/rendez-vous/seuil/révision d'horaire. Le serveur invalide
les rappels lors d'annulation, replanification ou début/fin de consultation ;
replanifier permet de nouveaux rappels pour le nouvel horaire. Une replanification
vers le créneau actuel est sans effet et conserve les rappels et leur lecture.
Lecture et marquage réservés au destinataire, même pour les administrateurs.
L'interface charge à l'ouverture puis toutes les 60 secondes si l'onglet est visible.
Il n'y a pas d'e-mail, de push, ni de rappel garanti quand l'application est fermée.

## Limites de ce lot

Le frontend P4 est intégré en conservant son historique et son identité visuelle.
Pas de service IA externe, audio, RAG, ni déploiement d'hébergement dans ces étapes.
Les endpoints décrits par lots deviennent disponibles avec leurs commits respectifs ;
les tests finaux attestent seulement les capacités réellement exécutées.
