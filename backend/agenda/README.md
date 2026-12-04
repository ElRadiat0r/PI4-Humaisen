# Backend HUMAISEN — installation et validation

Le [contrat canonique](../API.md) décrit les routes et leurs permissions.
Les rôles partagés sont `client`, `humai`, `admin`, les comptes utilisent l'e-mail.

## Démarrage local

Python 3.12 et PostgreSQL 16 ont servi à la validation. Depuis `backend`, créer
un environnement Python, installer `requirements.txt`, copier `.env.example`
vers `.env` et renseigner les identifiants d'une base PostgreSQL locale dédiée.
Utiliser une longue clé Django personnelle, jamais celle d'un exemple.

```text
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Créer un véritable compte administrateur avec `python manage.py createsuperuser`.
L'inscription publique ne permet que les rôles client/HumAI ; aucun compte admin
ni dossier de démonstration n'est créé automatiquement dans l'application.
Origines frontend locales autorisées : localhost/127.0.0.1:5173, configurables
avec `CORS_ALLOWED_ORIGINS`. Cette configuration est destinée au développement.

## Migration d'une base existante

Sauvegarder avant migration. La migration 0002 vérifie que les anciens entiers agenda
correspondent à de vrais dossiers et profils ExpertProfile P2 (pas aux IDs utilisateur).
Un rendez-vous confirmé doit être associé à un dossier `SCHEDULED` affecté au même
expert. Sinon elle s'arrête explicitement : examiner et réconcilier la correspondance
réelle avant de réessayer. Aucun faux profil n'est créé, aucun historique supprimé.
La contrainte 0003 refuse les doublons confirmés par dossier.

La migration 0004 crée les consultations métier liées à chaque rendez-vous, conserve
l'ancien entier dans `legacy_consultation_id` et transpose les statuts historiques.
Les dates de début/fin inconnues restent nulles ; elle ne prétend pas qu'un appel a eu
lieu. La migration 0005 préserve les anciens blocages comme blocages manuels ; la
migration 0006 ajoute les rappels privés, sans envoi externe.

## Garanties des opérations

Les mutations de rendez-vous verrouillent dossier, expert, rendez-vous puis créneau.
Les mutations de règle/créneau verrouillent l'expert commun avant leurs objets.
Les intervalles sont semi-ouverts : 10–11 h et 11–12 h sont compatibles.
Des créneaux différents qui se chevauchent ne permettent pas deux rendez-vous
confirmés. Le matching retourne les `slot_ids` entièrement réservables, sans faire
confiance aux compétences ou scores envoyés par le navigateur. La réservation
revérifie sous verrou et peut encore refuser une course avec 409.

La génération hebdomadaire est bornée à 90 jours, idempotente et conserve les
réservations/historiques et les créneaux manuels. Les blocages manuels restent
prioritaires lors d'une régénération ou d'une suppression d'exception. Une heure
locale inexistante est ignorée avec avertissement ; l'heure ambiguë utilise fold=0.
L'API stocke les occurrences en UTC.

Les rappels 24 h/1 h sont créés uniquement à la lecture par leur destinataire et
dédupliqués par révision d'horaire. Annuler, déplacer ou démarrer une consultation
invalide l'ancien rappel ; replanifier vers le même créneau ne crée pas de doublon.
Le marquage lu verrouille seulement la notification pour éviter une inversion de
verrous avec les mutations d'agenda. Aucun administrateur n'a de lecture globale.

## Vérification

Exécuter uniquement sur une base PostgreSQL de test dédiée, jamais en production :

```text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test accounts agenda apps.projects apps.experts --settings=config.test_settings --noinput
```

`config.test_settings` utilise un hash rapide uniquement pour les comptes synthétiques
des tests ; ne pas lancer l'application avec cette configuration. La suite couvre
droits d'accès, fichiers privés, parcours JWT, migration legacy, consultations,
règles/DST, rappels et concurrence PostgreSQL avec connexions distinctes/barrières.
Les tests concurrents sont explicitement ignorés sur SQLite, qui ne valide pas les
garanties de verrouillage. Les tests de restitution P5 restent hors de cette suite.

## Résultats vérifiés le 5 décembre 2026

- PostgreSQL 16 : **120 tests réussis**, dont 11 scénarios concurrents avec de
  véritables connexions séparées. La relance indépendante a également réussi.
- Frontend : **21 tests Node réussis**, ESLint et build Vite réussis.
- Navigateur Edge isolé, données synthétiques : 12 étapes réelles réussies couvrant
  les trois rôles, inscription/profil/vérification, créneaux et règle/exception,
  dossier avec fichier, matching/réservation/replanification/annulation, rappels lus,
  début/fin de consultation, renouvellement JWT, panne réseau/reprise et déconnexion.
  Aucune erreur JavaScript de page observée. Les 401 provoquées pour tester le
  renouvellement sont attendues et suivies d'un renouvellement réussi.
- Le polling visible/invisible est testé avec une horloge contrôlée dans Node ;
  la recette navigateur ne prétend pas avoir attendu un cycle réel de 60 secondes.
- `check`, cohérence des migrations et contrôle des espaces Git réussis.

Ces contrôles attestent le parcours métier local avec PostgreSQL et le frontend,
pas une consultation audio, une restitution IA réelle ou des rappels app fermée.
