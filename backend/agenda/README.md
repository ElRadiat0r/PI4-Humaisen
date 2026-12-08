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
La migration 0007 copie les horaires des créneaux dans chaque rendez-vous puis rend
ces horaires indépendants. Les anciennes réservations gardent ainsi l'intervalle
déclaré connu ; elles ne sont pas transformées en consultations immédiates. La
migration 0008 crée un historique vide, alimenté uniquement par les mutations futures.

## Garanties des opérations

Les mutations de rendez-vous verrouillent dossier, expert, rendez-vous puis créneau.
Les mutations de règle/créneau verrouillent l'expert commun avant leurs objets.
Les intervalles sont semi-ouverts : 10–11 h et 11–12 h sont compatibles.
Deux rendez-vous confirmés d'un expert ne peuvent pas se chevaucher, même lorsqu'ils
utilisent des créneaux différents. En revanche, des sous-intervalles adjacents peuvent
partager une même plage de disponibilité. Le matching retourne les `slot_ids`
réservables pour l'intervalle demandé, sans faire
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

## Vérification antérieure du 5 décembre 2026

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

## Résultats vérifiés le 8 décembre 2026

La suite PostgreSQL 16 comprend désormais **152 tests réussis**, dont **14 scénarios
concurrents** avec connexions distinctes. Les nouveaux cas vérifient notamment deux
réservations immédiates concurrentes, la fin d'un dépassement en concurrence avec
une nouvelle réservation et deux sous-intervalles adjacents dans le même créneau.
Les tests de migration vérifient la conservation des horaires et l'absence de faux
événements historiques. Les échecs d'écriture du journal annulent aussi la mutation.
Le frontend compte **26 tests Node réussis** ; ESLint et le build Vite réussissent.
Une recette Edge isolée, sur des données synthétiques, a réussi **8 groupes de
vérifications** : confidentialité et rôles, niveau minimal, sous-intervalle réservé,
alternatives serveur, immédiat de 600 secondes, conflits/dépassement, historique et
cycle de consultation. Aucune erreur JavaScript de page n'a été observée. Le contrôle
des 600 secondes porte sur les horaires réservés renvoyés par le serveur ; aucun
appel audio de dix minutes n'est simulé ou présenté comme effectué.

## 9.4 — Disponibilités, rendez-vous et suivi de l'agenda

La partie de Soukaina organise la mise en relation entre un client et un expert
HumAI à partir de disponibilités réellement enregistrées. L'expert peut déclarer
des créneaux ponctuels ou une organisation hebdomadaire, puis signaler une absence.
Les règles et leurs motifs restent privés : un client consulte seulement les plages
disponibles, sans accéder aux notes personnelles de l'expert.

Pour trouver un expert, le client précise les compétences recherchées et le niveau
minimal souhaité : confirmé, senior ou expert. La recherche utilise les profils
actifs et vérifiés de la base. Pour un rendez-vous prévu, elle vérifie l'intervalle
demandé, les disponibilités et les réservations déjà confirmées. Les horaires du
rendez-vous sont conservés séparément de la plage de disponibilité : une grande
plage peut donc accueillir plusieurs rendez-vous successifs sans être occupée en entier.

Une recherche immédiate est également proposée. Le serveur choisit une fenêtre de
dix minutes à partir de son heure courante, puis contrôle qu'elle est intégralement
couverte par une disponibilité. Il écarte les experts déjà réservés ou dont une
consultation est encore en cours, même si sa durée prévue est dépassée. Les mêmes
conditions sont revérifiées au moment de réserver, sous verrou transactionnel : deux
clients ne peuvent pas obtenir simultanément le même intervalle. Si la situation a
changé depuis la recherche, l'interface affiche le refus et invite à rechercher à nouveau.

L'annulation et la replanification restent possibles avant le début de la consultation.
Les nouvelles propositions sont calculées par le serveur, sans compter le rendez-vous
remplacé comme un conflit. Les rappels utilisent les horaires réellement réservés.
Un historique en lecture seule conserve l'acteur, la date et l'opération effectuée,
avec des informations techniques limitées : les notes, motifs privés et jetons n'y
sont pas copiés. Chaque rôle accède uniquement à l'historique qu'il est autorisé à voir.

Au 8 décembre 2026, la vérification comprend 152 tests PostgreSQL réussis, dont
14 scénarios concurrents, ainsi que 26 tests frontend réussis et une recette navigateur
couvrant les rôles et les nouveaux parcours. Ces résultats portent
sur l'agenda et le parcours métier. La réservation immédiate crée une consultation
planifiée ; elle ne déclenche pas d'appel audio. Le raccordement au module audio du
groupe T4 et à ses identifiants UUID reste une dépendance séparée, sans conversion
artificielle entre les deux modèles de consultation.
