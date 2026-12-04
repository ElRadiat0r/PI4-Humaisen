# Agenda et matching — contrat P3

Le backend combine les comptes P1, les dossiers/profils P2 et l'agenda P3. Les branches
P2 et P3 ont été fusionnées en conservant leurs commits. Les ajouts P5 restent
présents dans le dépôt mais leur raccordement et le frontend restent hors de ce lot.

## Identifiants, accès et dates

- `expert_id` désigne la clé d'un **ExpertProfile**, pas celle du compte utilisateur.
  `project_id` désigne un dossier existant. Les réponses et noms des champs API sont conservés.
- Rôles partagés : `client`, `humai`, `admin`. Les comptes utilisent l'e-mail.
- Les utilisateurs connectés peuvent consulter les disponibilités. Seul l'HumAI
  propriétaire ou un administrateur peut créer/modifier/bloquer ses créneaux.
- Le propriétaire client du dossier ou un administrateur réserve ; propriétaire,
  expert affecté et administrateur voient et peuvent annuler/replanifier le rendez-vous.
  Les listes des autres utilisateurs sont filtrées, leur détail renvoie 404.
- Les dates sont ISO 8601 **avec fuseau explicite** (`Z`, `+01:00`, etc.). Créneaux
  et demandes doivent commencer dans le futur ; fin strictement après début.
- `consultation_id` reste un entier transitoire conservé pour compatibilité. Il ne
  prouve pas l'existence d'une consultation audio et n'est pas encore une FK.

## Réservation et cohérence

`POST /api/appointments/` reçoit `project_id`, `expert_id`, `slot`, `consultation_id`.
Le dossier doit être `SUBMITTED`, l'expert actif/vérifié et le créneau libre.
La réservation affecte l'expert et applique `SUBMITTED → MATCHED → SCHEDULED`.
`POST /api/appointments/{id}/reschedule/` reçoit `slot_id`, conserve le même expert.
`POST /api/appointments/{id}/cancel/` accepte une raison et ramène le dossier à
`SUBMITTED` en retirant l'affectation. Ces actions exigent un rendez-vous confirmé
et un dossier encore `SCHEDULED`. Un dossier avec rendez-vous actif ne peut pas
être annulé directement ; l'historique des rendez-vous est conservé.

Toutes ces opérations verrouillent dans l'ordre dossier, expert, rendez-vous puis
créneau. Les mutations de créneaux verrouillent l'expert puis le créneau. Ce verrou
commun protège les réservations sur des créneaux différents qui se chevauchent.
Les intervalles sont semi-ouverts : 10–11 h et 11–12 h sont compatibles.
Une contrainte protège aussi l'unicité d'un rendez-vous confirmé par créneau/dossier.
Une collision ou un état devenu incompatible renvoie 409 ; une entrée invalide 400.
Un objet supprimé entre validation et verrou renvoie 404.

Un créneau réservé ne peut pas changer d'expert, de dates ou de disponibilité ;
la note reste modifiable. L'expert d'un créneau est toujours immuable. Un créneau
ayant un historique de rendez-vous ne peut pas être supprimé.

## Matching

`POST /api/matching/` reçoit `required_skills` (liste de noms), `starts_at`, `ends_at`.
`candidates` reste facultatif : une liste d'objets `{ "expert_id": 12 }` peut
restreindre la recherche. Les anciennes propriétés `skills`, `is_verified`,
`experience_years` envoyées dans cette liste sont **ignorées** : seules les données
de la base déterminent l'éligibilité et le score.

Les candidats admissibles sont actifs/vérifiés, possèdent toutes les compétences,
ont un créneau couvrant l'intervalle et aucun rendez-vous confirmé qui le chevauche.
Score conservé : 70 pour les compétences + 20 pour la vérification + expérience
plafonnée à 10. Les 20 points sont constants après le filtre vérifié ; égalités
départagées par l'ID. Les compétences sont comparées sans tenir compte de la casse.
La recherche groupe les requêtes (3 requêtes avec profils et compétences présents).
Le résultat est une recommandation à cet instant ; la réservation revérifie sous verrou.

## Installation, migration et vérification

Depuis `backend`, créer un environnement Python et installer `requirements.txt`.
Configurer les variables de `.env.example` vers une **base PostgreSQL de test dédiée**,
puis `python manage.py migrate`. Ne pas utiliser une base de production pour ces tests.

Avant toute migration d'une base existante : sauvegarder la base. La migration 0002
vérifie que les anciens entiers agenda pointent vers de vrais dossiers et profils
experts P2, et que chaque rendez-vous confirmé correspond à un dossier `SCHEDULED`
affecté au même expert. Sinon elle s'arrête explicitement : examiner et corriger la
correspondance réelle des IDs/états avant de réessayer. Elle ne crée aucun faux profil,
ne supprime aucune preuve et ne devine pas une correspondance avec les IDs utilisateur.
La contrainte 0003 refuse les doublons confirmés par dossier ; les réconcilier aussi
avant migration. Les FK protègent ensuite ces liens.

```text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test accounts agenda apps.projects apps.experts --settings=config.test_settings --noinput
```

`config.test_settings` utilise un hash rapide uniquement pour les comptes synthétiques
des tests. Ne jamais l'utiliser pour lancer une application. Les six tests concurrents
utilisent des connexions PostgreSQL distinctes et une barrière de départ ; ils sont
explicitement ignorés sur SQLite, qui ne valide pas les garanties de verrouillage.

Le 5 décembre 2026 : suite PostgreSQL 16 exécutée dans une base isolée, **81 tests
réussis**, dont six scénarios concurrents : même créneau, créneaux qui se chevauchent,
même dossier/deux experts, annulation/replanification, blocage/réservation et deux
replanifications. Le parcours JWT client/HumAI et la migration d'anciens IDs sont
également testés. Ces résultats concernent le backend P1/P2/P3, pas une application
React complète ni un service IA réel. Les tests P5 ne font pas partie de cette suite.
