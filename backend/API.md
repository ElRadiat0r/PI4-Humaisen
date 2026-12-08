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
  Les notes sont renvoyées uniquement à l'expert propriétaire et aux administrateurs.
- `appointments/` GET/POST `{project_id,expert_id,slot,starts_at?,ends_at?}` ; `{id}/` GET ;
  `{id}/cancel/` POST `{reason?}` ; `{id}/reschedule/` POST `{slot_id,starts_at?,ends_at?}`.
  Les dates facultatives sont toujours fournies ensemble, avec fuseau explicite.
  Elles désignent le sous-intervalle réservé, entièrement contenu dans le créneau.
  Sans dates, le créneau entier est réservé pour compatibilité. Chaque réponse porte
  les propres `starts_at`/`ends_at` du rendez-vous, qui pilotent conflits et rappels.
  Deux sous-intervalles adjacents peuvent partager un même créneau ; aucun chevauchement
  confirmé n'est accepté pour un expert. Un seul rendez-vous confirmé par dossier reste autorisé.
- `matching/` POST `{required_skills:["Python"],min_level?:1,starts_at,ends_at,candidates?:[{expert_id}]}`
  → `{results:[{expert_id,slot_ids,score,justification}]}` ; seuls les `slot_ids`
  couvrant l'intervalle demandé et libres pour cet intervalle sont proposés.
  `min_level` vaut 1 par défaut, de 1 à 3, comparé au niveau du profil en base.

## Disponibilité immédiate et replanification

`matching/` POST `{available_now:true,required_skills:["Python"],min_level?:1}` choisit
un intervalle de dix minutes depuis l'heure serveur. Réponse : `server_time`, `ends_at`,
`duration_minutes:10`, `results`. Aucun booléen de disponibilité déclaré par le client
ni score/compétence envoyé dans `candidates` ne fait autorité.

`appointments/immediate/` POST `{project_id,expert_id,slot,required_skills,min_level?:1}`
recalcule l'heure de départ et les dix minutes après acquisition des verrous.
Le créneau déclaré peut avoir déjà commencé mais doit rester ouvert et couvrir
tout l'intervalle. Le serveur revérifie profil actif/vérifié, compétences, niveau,
absence de chevauchement et absence de consultation `in_progress`, même si son
horaire prévu est dépassé. Une carte devenue périmée peut donc être refusée avec 409.
La consultation créée reste `planned`, sans appel audio ni démarrage automatique.

`appointments/{id}/alternatives/` GET accepte une paire facultative `starts_at`/`ends_at`.
Réponse `{results:[{slot_id,starts_at,ends_at}]}` : autres intervalles réservables du même
expert, calculés en excluant le rendez-vous remplacé des conflits. Sans dates demandées,
la durée actuelle est conservée au début des créneaux futurs. L'intervalle strictement
identique n'est pas proposé. L'interface soumet l'option exacte retournée ; la mutation
la revérifie sous verrou. Un rendez-vous annulé/commencé ne peut pas être replanifié.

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
Seuls l'expert propriétaire et les administrateurs lisent ou modifient les règles et
leurs exceptions. Les clients lisent les occurrences via `availability/`, sans notes
ni motifs privés ; ils ne lisent pas les règles/exceptions d'un expert.

## Rappels dans l'application (lots 10–11)

`notifications/` GET → liste `{id,appointment,project_id,starts_at,lead_minutes,
message,read_at,created_at}` ; `{id}/read/` POST → objet marqué lu.
À chaque GET, le serveur crée les rappels dont le seuil 24h/1h est franchi,
pour le propriétaire client et l'expert, jusqu'au début du rendez-vous uniquement.
Unicité par destinataire/rendez-vous/seuil/révision d'horaire. Le serveur invalide
les rappels lors d'annulation, replanification ou début/fin de consultation ;
replanifier permet de nouveaux rappels pour le nouvel horaire. Une replanification
vers le même créneau ET le même intervalle est sans effet et conserve les rappels.
Modifier l'intervalle dans le même créneau crée une nouvelle révision de rappels.
Lecture et marquage réservés au destinataire, même pour les administrateurs.
L'interface charge à l'ouverture puis toutes les 60 secondes si l'onglet est visible.
Il n'y a pas d'e-mail, de push, ni de rappel garanti quand l'application est fermée.

## Historique de l'agenda

`agenda-history/` GET et `{id}/` GET uniquement ; filtres facultatifs `appointment_id`,
`expert_id`, `object_type` (`availabilityslot`, `appointment`, `consultation`,
`availabilityrule`, `availabilityexception`). Réponse : `id`, `actor_id`, `action`,
`object_type`, `object_id`, `expert_id`, `appointment_id`, `created_at`, `metadata`.
Les clients voient les événements de leurs rendez-vous ; un expert voit son agenda ;
un administrateur voit l'ensemble. Les opérations privées de règles/créneaux ne sont
pas rendues publiques aux clients.

L'événement est écrit dans la même transaction que la mutation réussie. Échec ou
action idempotente sans changement : aucun événement supplémentaire. La migration
ne fabrique aucun historique antérieur. Les métadonnées structurelles filtrées ne
contiennent ni notes, ni motifs d'absence/annulation, ni contenu de dossier, ni jetons.
L'API n'offre ni création, ni modification, ni suppression d'événement ; cette règle
applicative ne constitue pas une garantie d'inviolabilité contre un administrateur SQL.

## Limites de ce lot

Le frontend P4 est intégré en conservant son historique et son identité visuelle.
Pas de service IA externe, audio, RAG, ni déploiement d'hébergement dans ces étapes.
Les endpoints décrits par lots deviennent disponibles avec leurs commits respectifs ;
les tests finaux attestent seulement les capacités réellement exécutées.
