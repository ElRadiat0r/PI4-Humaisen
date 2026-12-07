# Compte rendu — partie 3A

Le module transforme une consultation en compte rendu **relu par son expert avant publication**.
Il s'intègre au serveur Django existant : mêmes utilisateurs, même base, aucun nouveau microservice.
Le code des modules voisins n'est pas modifié. L'extension de configuration est `compte_rendu.settings`.

## Démonstration locale

Depuis la racine du dépôt, dans PowerShell :

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r humaisen-cr/requirements-lock.txt -e ./humaisen-cr
.\humaisen-cr\demarrer-demo.ps1
```

Ouvrir **http://127.0.0.1:8010/comptes-rendus/**.
Comptes fictifs : `cr_humai_fictif` et `cr_client_fictif` ; mot de passe de démonstration : `demo-cr-2026`.
Utiliser une fenêtre privée pour le client et garder l'expert dans la première fenêtre.
Le script crée `humaisen-cr/demo.sqlite3`, distinct de la base audio existante. Il ne réinitialise rien.
Arrêter le serveur avec `Ctrl+C`. Au redémarrage, les documents et leur historique restent disponibles.
Si PowerShell refuse les scripts, les commandes équivalentes sont indiquées ci-dessous ; aucune modification
à la politique d'exécution de Windows n'est nécessaire.

```powershell
$env:CR_SERVICES_MODE = 'demo'
$env:CR_SQLITE_PATH = (Join-Path (Get-Location) 'humaisen-cr/demo.sqlite3')
cd pipeline-audio/backend
..\..\.venv\Scripts\python.exe manage.py migrate --settings=compte_rendu.settings
..\..\.venv\Scripts\python.exe manage.py preparer_demo_cr --settings=compte_rendu.settings
..\..\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8010 --settings=compte_rendu.settings
```

Le transcript est fictif. La vraie passerelle P2 est exécutée en mode `demo`, avec une configuration
explicite sans clé fournisseur ; les connaissances et le dossier sont simulés. **Aucun appel IA payant,
aucun envoi externe dans cette démonstration.** La mention « Démonstration fictive » reste affichée.
Une démonstration supplémentaire en mémoire : `.\.venv\Scripts\python.exe -m compte_rendu.demo` depuis la racine.

## Scénario pour l'évaluation

1. Se connecter comme HumAI, cliquer **Préparer / ouvrir**. Le brouillon reprend le conseil de la consultation
   fictive : tenir un tableau hebdomadaire des recettes et des dépenses d'une boutique.
2. Dans la fenêtre du client, vérifier que le brouillon n'apparaît pas.
3. Côté HumAI, ajouter une recommandation, une étape et le point en suspens « Confirmer les délais fournisseurs ».
   **Enregistrer les corrections**. Les modifications doivent être enregistrées avant validation.
4. Cocher la confirmation de relecture, puis **Valider le contenu enregistré** et **Publier pour le client**.
5. Actualiser la page du client : le document publié devient lisible, avec les références des sources.
6. Côté HumAI, créer une nouvelle version : elle est en brouillon, tandis que la version 1 reste publiée.
   Montrer les versions et l'historique. Une copie ancienne ne peut pas écraser une révision plus récente.

## Fonctionnement et fichiers

```mermaid
flowchart LR
    P1[Transcript audio] --> CR[Module Compte rendu dans Django]
    P3b[Contexte du dossier] --> CR
    CR --> P4[Base de connaissances]
    P4 --> CR
    CR --> P2[Passerelle IA]
    P2 --> CR
    CR --> H[Relecture par le HumAI]
    H --> DB[(Compte rendu et historique)]
    DB --> F[File des notifications]
    F --> D[Dossier : PUT /cr]
    DB --> C[Client : versions publiées seulement]
```

| Fichier | Responsabilité |
|---|---|
| `schemas.py`, `generation.py` | Vérifier les documents JSON, obtenir le contexte et adapter le brouillon P2. |
| `cycle.py`, `metier.py` | Règles de correction, validation, publication, versions et export P3b. |
| `models.py`, `migrations/` | Tables Django : correspondances, comptes rendus, historique et file d'envoi. Une migration est le fichier qui crée ou fait évoluer ces tables. |
| `services.py` | Enregistrer ensemble chaque changement et son événement ; contrôler les accès et synchroniser le dossier. |
| `clients.py`, `adaptateurs.py` | Appels aux services existants, délais et erreurs ; modes démo ou HTTP explicites. |
| `api.py`, `views.py`, `forms.py`, `templates/` | API et écran de relecture connecté. L'API permet aux logiciels d'appeler les fonctions du module. |
| `management/commands/` | Préparer la démo, relancer les envois et rapprocher un envoi incertain du dossier. |
| `tests/`, `integration_tests/` | Tests fictifs des règles, du serveur et des contrats réels voisins. |

Le cycle est **brouillon → en correction → validé → publié**. Un brouillon relu peut être validé directement.
Une correction après validation l'annule. Une version publiée est figée dans le module : correction par
nouvelle version. L'historique garde chaque état, son auteur et sa date. L'administration Django affiche
les comptes rendus et l'historique en lecture seule ; elle ne permet pas de contourner la validation.
L'identité vient de la session Django, jamais d'un champ `valide_par` envoyé par le navigateur.
Seul le HumAI responsable du rendez-vous peut agir. Le client du projet ne voit que les versions publiées.

Les sources sont vérifiées par rapport aux entrées réellement envoyées à P2. Le transcript conserve sa
version, ses repères de segments et une empreinte SHA-256 du document normalisé. Les extraits privés et
la trace du modèle restent réservés à l'expert. P2 ne produit pas les points en suspens : l'expert complète
ce champ, initialement vide. Ses étapes textuelles sont adaptées en objets sans inventer d'échéance ni de
responsable. P4 reçoit le début du transcript pour sa recherche ; P2 reçoit tout le transcript attribué,
dans la limite documentée de 100 000 caractères, locuteurs compris. Un transcript trop long est refusé.

## API du module

Un endpoint est une adresse précise de l'API. Toutes les routes ci-dessous exigent une connexion.

| Méthode | Endpoint | Entrée / effet |
|---|---|---|
| POST | `/api/comptes-rendus/` | `{"consultation_id":"UUID"}` : génère ou retrouve le CR existant. |
| GET | `/api/comptes-rendus/` | Les 100 derniers CR accessibles. |
| GET | `/api/comptes-rendus/{id}/` | Document filtré selon le lecteur. |
| PATCH | `/api/comptes-rendus/{id}/` | `revision`, `contenu` complet ; `questions_traitees` facultatif pour préciser réponse complète/partielle. |
| POST | `.../{id}/valider/` | `{"revision":2,"confirme":true}` : attestation de relecture explicite. |
| POST | `.../{id}/publier/` | `{"revision":3}` : exige une validation actuelle. |
| POST | `.../{id}/nouvelle-version/` | `{"revision":4}` : nouvelle version liée à la publication précédente. |
| GET | `.../{id}/historique/` | Tous les états de cette version, réservés à l'expert. |
| POST | `.../{id}/synchroniser/` | Réessayer les notifications en attente, expert uniquement. |

Codes : `400` entrée invalide ; `403` action interdite ; `404` objet invisible/inexistant ; `409` état ou
révision incompatible ; `502` réponse externe invalide ; `503` service indisponible/non configuré.
Une panne de transmission au dossier ne supprime pas l'opération locale réussie : vérifier `envois`.

## Raccordement réel avec Maxence et les équipes

**Décision confirmée par Alexandre :** Django conserve l'historique et transmet à P3b par `PUT /cr`.
La correspondance réelle des identifiants n'est pas connue. Une `LiaisonDossier`, configurée par la
plateforme ou un administrateur autorisé, associe explicitement consultation, dossier, client et HumAI
côté P3b, utilisateur expert Django, échange et questions. Le navigateur ne peut pas créer cette liaison.
Une liaison déjà utilisée ne se modifie pas. La démo en fournit une fictive.

Au raccordement, vérifier ces identifiants avec l'équipe. Le module relit la vue `/dossiers/{id}/reprise`
avec `X-Humai-Id`, vérifie le client, l'expert et les questions de l'échange, puis utilise sa description.
Aucun lecteur de pièces jointes privées n'est inventé : leur extraction reste à raccorder à un contrat autorisé.
Le transcript est lu directement par la fonction P1 existante dans le même serveur Django ; le client HTTP
équivalent est aussi fourni et testé. Les modèles communs `commun_provisoire` restent ceux de P1/T3.

Configuration du serveur réel :

- `DJANGO_SETTINGS_MODULE=compte_rendu.settings` ; `CR_SERVICES_MODE=http` (par défaut `disabled`).
- `CR_IA_URL`, `CR_KB_URL`, `CR_DOSSIER_URL` : adresses internes des services existants.
- `IA_SERVICE_TOKEN` : jeton interne de la passerelle, à configurer par l'équipe ; aucun secret livré.
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` : base partagée.
- Services P3b/P4 à maintenir derrière le backend de confiance : leurs écritures n'ont pas d'authentification propre.
- Planifier `python manage.py synchroniser_cr --settings=compte_rendu.settings`, par exemple toutes les minutes.

À chaque modification, le document et son événement sont enregistrés dans une même transaction, donc
ensemble ou pas du tout. L'envoi est ensuite tenté dans l'ordre. P3b attribue le premier identifiant distant ;
les envois suivants le réutilisent. Cela évite d'écraser un CR existant avec un numéro local arbitraire.
Une réservation en base précède chaque appel : deux processus n'envoient pas simultanément le même événement.

Si la réponse du premier envoi est perdue, ou qu'un processus s'arrête pendant l'envoi, le module bloque
le rejeu automatique avec `a_reconcilier`. P3b ne dispose pas encore d'une clé pour reconnaître une création
déjà traitée (idempotence). Après identification du CR reçu côté P3b, utiliser :

```powershell
python manage.py reconcilier_cr NUMERO_EVENEMENT NUMERO_CR_DISTANT --settings=compte_rendu.settings
python manage.py synchroniser_cr --settings=compte_rendu.settings
```

La commande relit et compare le document distant avant de confirmer sa réception. Si aucun CR n'existe côté
P3b, faire vérifier la situation par l'équipe avant de remettre cet événement en attente ; aucune remise à
zéro aveugle n'est proposée. Les envois confirmés ne sont plus rejoués.
P3b autorise encore `publie → publie` et recalcule le résumé lors d'un rejeu de publication. Son durcissement
contre les écritures externes et l'ajout d'une clé d'idempotence restent à coordonner ; le code de 3b est conservé.
L'immutabilité est assurée par les opérations applicatives et l'administration du module, pas contre un accès
SQL administrateur capable de modifier directement les tables.

## Tests réellement exécutés

Recette locale du 29 novembre 2026, Python 3.13, dépendances figées dans `requirements-lock.txt` :

| Suite | Résultat |
|---|---|
| Compte rendu, PostgreSQL 16 | **67 réussis**, aucun ignoré. |
| Compte rendu + audio, SQLite | **212 réussis, 4 ignorés**, sur 216 découverts. |
| Audio, PostgreSQL 16 | **148 réussis, 1 ignoré** (transcription vocale réelle optionnelle). |
| Passerelle P2 | **18 réussis**. |
| Dossier P3b, PostgreSQL 16 | **29 réussis**, aucun ignoré. |

Les tests PostgreSQL vérifient deux validations simultanées ainsi que deux versions reçues par le vrai code
P3b et enregistrées dans ses vraies tables. La passerelle P2 est exécutée en mode démo. Les erreurs réseau
sont simulées. Le contrôle de connexion et de protection des formulaires est testé. La démo console a aussi
été exécutée. Aucun fournisseur IA payant n'a été contacté. L'anonymisation P4 n'a pas été retestée : son code
n'a pas changé et ses dépendances lourdes ne sont pas installées dans cette recette.
Le contrôle visuel dans Chrome n'a pas pu être achevé : l'outil de navigation a bloqué l'accès à la fenêtre.

Depuis `pipeline-audio/backend` :

```powershell
..\..\.venv\Scripts\python.exe manage.py check --settings=compte_rendu.settings
..\..\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=compte_rendu.settings
..\..\.venv\Scripts\python.exe manage.py test compte_rendu.tests compte_rendu.integration_tests consultations --settings=compte_rendu.settings --noinput
```

Sans `POSTGRES_DB`, les tests utilisent SQLite. Pour PostgreSQL, configurer une base **dédiée aux tests**
et un compte autorisé à créer la base temporaire Django `test_...`. La recette locale a utilisé un conteneur
isolé `humaisen-cr-tests` sur `127.0.0.1:55439`. Le workflow GitHub `compte-rendu.yml` reprend les deux bases ;
son exécution distante doit être vérifiée dans GitHub, elle n'est pas déduite des résultats locaux.

Voir [l'audit](docs/audit.md), [la section 8.5 prête à reprendre](docs/section-8.5.md) et [l'oral de deux minutes](docs/oral.md).