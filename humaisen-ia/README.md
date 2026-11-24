# Passerelle IA et qualification des demandes

Un client signale que sa trésorerie est bloquée et qu’il doit payer les salaires demain. La passerelle propose le domaine `finance_pme`, l’urgence `immediate` et un niveau `confirme`. La plateforme peut chercher un HumAI disponible. Si le client écrit seulement « J’ai un problème dans mon entreprise », le dossier entre dans la file de relecture. Après clarification, l’administrateur confirme les critères et la plateforme reprend le matching.

Le service expose la qualification, la transcription d’un WAV, la préparation d’un brouillon de compte rendu et le calcul d’embeddings. Les modules passent par la même interface quand le fournisseur change. [Rapport de la partie 2 (PDF, 4 pages)](docs/HUMAISEN_Partie2.pdf)

## Démarrage local

Les commandes partent de la **racine du dépôt Git**, avec Python **3.11 ou 3.12** installé. Le mode de démonstration utilise des données fictives et fonctionne sans clé OpenAI ou Mistral. L’installation initiale des dépendances demande un accès au catalogue Python ou à un cache local.

### Windows avec PowerShell

```powershell
cd humaisen-ia
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe demonstration.py
```

Avec Python 3.11, remplacer `py -3.12` par `py -3.11`. Si la commande `py` est absente, utiliser `python -m venv .venv` avec l’une de ces versions.

### macOS ou Linux

```sh
cd humaisen-ia
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python demonstration.py
```

### Résultats attendus

- Les 18 tests fournis terminent avec `OK`.
- La démo affiche `13/13 cas entièrement conformes`. Dix demandes partent au matching et trois à l’administrateur.
- La file contient Q10, Q11 et Q12. Après la précision sur les impayés, Q10 rejoint le matching dans le domaine `finance_pme`.
- Pour l’audio, une voix de synthèse lit une phrase en anglais dans le WAV fourni. Le mode local rend la transcription de référence de ce fichier. Les tests des adaptateurs distants utilisent des réponses HTTP simulées.

La démo crée une base temporaire. L’API lancée séparément conserve sa propre base dans `var/passerelle.sqlite3`.

## Lancer l’API

Depuis `humaisen-ia`, démarrer le serveur avec l’interpréteur qui a servi aux tests.

| Système | Commande |
| --- | --- |
| Windows PowerShell | `.\.venv\Scripts\python.exe -m uvicorn passerelle.api:creer_app --factory --host 127.0.0.1 --port 8002` |
| macOS ou Linux | `.venv/bin/python -m uvicorn passerelle.api:creer_app --factory --host 127.0.0.1 --port 8002` |

En mode démo, la route de santé renvoie `{"statut":"ok","fournisseur":"demo"}`. Dans la documentation interactive, cliquer sur **Authorize** et saisir `demo-service` pour qualifier une demande ou `demo-admin` pour consulter les revues et les mesures. Arrêter le serveur avec **Ctrl+C**. [Santé](http://127.0.0.1:8002/sante) · [Documentation interactive](http://127.0.0.1:8002/docs)

## Où relire les règles

| Fichier | Ce qu’il permet de vérifier |
| --- | --- |
| [service.py](passerelle/service.py) | Décision au seuil, validation des sorties et mesure de chaque tentative. |
| [schemas.py](passerelle/schemas.py) | Champs acceptés pour les qualifications, les transcriptions et les brouillons. |
| [Prompt de qualification](passerelle/prompts/qualification.v1.txt) | Consignes versionnées données au modèle pour extraire le domaine, l’urgence et le niveau. |
| [Cas de démonstration](exemples/cas_qualification.json) | Texte de chacune des 13 demandes et résultats attendus. |
| [Tests de la passerelle](tests/test_passerelle.py) et [tests des contrats](tests/test_contrats.py) | Relecture, erreurs, consentement, délais du fournisseur et raccordement de la base documentaire. |

## Contrat de qualification

Exemple complet pour envoyer le besoin du client depuis le backend (shell POSIX).

```sh
curl -sS http://127.0.0.1:8002/v1/qualifications \
  -H 'Authorization: Bearer demo-service' -H 'Content-Type: application/json' \
  -d '{"dossier_id":"D-17","demande_id":"Q-1","description":"Ma trésorerie est bloquée. Je dois payer les salaires demain."}'
```

La réponse comporte les identifiants d'origine, `destination`, `motif`, `seuil`, `qualification`, `criteres_matching`, `trace`, `decision_humaine` et `date_decision`. Le champ facultatif `contexte` en entrée peut contenir les précisions pertinentes du dossier. Ne transmettre que le contexte utile à cette demande.

- `qualification` contient `domaine`, `urgence`, `niveau_expert`, `confiance` et `justification`. Si le fournisseur est indisponible ou produit un JSON invalide, ce champ vaut `null` et une revue est créée.
- Lorsque `destination == "matching"`, le moteur applique exclusivement les champs de `criteres_matching` (domaine, urgence, niveau). Après revue, ils contiennent le choix de l'administrateur. La proposition IA initiale reste consultable. La plateforme calcule ensuite les disponibilités et les classements.
- Sous `IA_SEUIL` (0,75 par défaut), ou lorsqu'au moins un champ est indéterminé, le serveur renvoie `administrateur`, et `criteres_matching` vaut `null`. À exactement 0,75, une qualification complète est admissible. Le score exprime une estimation, sa valeur doit être calibrée sur des demandes annotées par les HumAI avant usage réel.
- Le couple `dossier_id` / `demande_id` identifie une demande. Rejouer un envoi identique reprend la décision enregistrée. Une révision du texte utilise un nouvel identifiant. Un appel déjà en cours renvoie `409 qualification_en_cours` ; relire ensuite la qualification. En cas d'arrêt brutal du processus, une réservation inachevée peut être reprise après cinq minutes.

| Champ | Valeurs JSON | Lecture métier |
|---|---|---|
| Domaine | `finance_pme`, `creation_entreprise`, `rh_management`, `indetermine` | Trois domaines du corpus de démonstration joint. |
| Urgence | `immediate`, `prioritaire`, `normale`, `indeterminee` | Blocage ou échéance ≤ 48 h, puis jusqu'à sept jours inclus, puis suivi courant. |
| Niveau d'expert | `generaliste`, `confirme`, `specialiste`, `indetermine` | Comprendre un sujet, travailler un cas concret ou traiter une situation complexe. |
| Confiance | nombre de 0 à 1 inclus | Score d'ensemble sur les trois champs, contrôlé côté serveur. |

## File administrateur

Demande ambiguë de démonstration : `{"dossier_id":"D-17","demande_id":"Q-2","description":"J'ai un problème dans mon entreprise."}`.
L'administrateur retrouve le texte d'origine dans le dossier de la plateforme, demande une précision, puis confirme les trois champs. Le backend authentifié transmet l'identifiant de l'administrateur connecté.

```sh
curl -sS http://127.0.0.1:8002/v1/revues -H 'Authorization: Bearer demo-admin'
curl -sS http://127.0.0.1:8002/v1/revues/D-17/Q-2 \
  -H 'Authorization: Bearer demo-admin' -H 'Content-Type: application/json' \
  -d '{"agent_id":"ADM-1","domaine":"finance_pme","urgence":"normale","niveau_expert":"confirme","motif":"Le client précise que sa question concerne ses impayés."}'
```

L'API sauvegarde l'auteur, le motif et la date UTC. La demande quitte la file. Le backend relit `GET /v1/qualifications/D-17/Q-2`. Pour parcourir la file, utiliser `limite` et `decalage`.

## Utiliser les autres fonctions IA

Les routes métier exigent le jeton de service. Les revues et les mesures exigent le jeton administrateur. Les clés du prestataire restent sur le serveur. L'autorisation de l'utilisateur sur un dossier et la preuve de consentement sont établies côté plateforme. Les routes s'adressent à ce backend de confiance.

| Appelant | Route interne | Échange |
|---|---|---|
| Plateforme A4 | `POST /v1/qualifications` | Demande et contexte → orientation, critères du matching et trace. |
| Personne 1 | `POST /v1/transcriptions` | Formulaire multipart avec `audio` (WAV PCM, 20 Mio maximum), `dossier_id`, `consultation_id`, `consentement`, `langue` (fr par défaut) → texte, durée, identifiants et trace. Le worker audio peut appeler cette route après l'échange. |
| Personne 3 | `POST /v1/brouillons` | `dossier_id`, `consultation_id`, `question`, `transcript` et listes `dossier` / `corpus` de la personne 4 → brouillon, sources résolues et trace. |
| Personne 4 | `GET /v1/embeddings/info`, `POST /v1/embeddings` | Modèle et dimension puis `{"textes":["..."]}` → vecteurs dans l'ordre d'entrée. |
| Administration | `GET /v1/mesures`, `GET /v1/mesures/{appel_id}` | Indicateurs agrégés par opération, modèle et fournisseur, puis mesure d'un appel. |

L'appel audio sans consentement donne HTTP 403 avant tout appel IA. Le contrôle du fichier vérifie le conteneur et la durée. Un fichier trop gros donne 413, un WAV invalide donne 422. La personne 1 assure l'enregistrement, le découpage éventuel et la persistance du transcript. Le témoin vocal anglais inclus se rejoue en mode démo avec `langue=en`.

```sh
curl -sS http://127.0.0.1:8002/v1/transcriptions -H 'Authorization: Bearer demo-service' \
  -F dossier_id=D-17 -F consultation_id=C-1 -F consentement=true -F langue=en \
  -F 'audio=@exemples/appel_fictif.wav;type=audio/wav'
```

Pour le brouillon, le serveur numérote le transcript `T1`, les pièces privées `D1…`, les extraits approuvés `C1…`. Il refuse les références inventées, répétées, les brouillons qui ne citent pas le transcript et les extraits privés d'un autre dossier. Il renvoie les métadonnées d'origine dans `references`. La personne 3 assure correction, validation HumAI, publication et historique. En démonstration, le brouillon extrait une parole attribuée à l'expert lorsqu'elle est présente.

```json
{"dossier_id":"D-17","consultation_id":"C-1","question":"Que comparer ?",
 "transcript":"Client : Que regarder ?\nHumAI : Comparez les encaissements et les décaissements.",
 "dossier":[{"origine":"dossier","extrait":"Suivi mensuel.","source":{"dossier_id":"D-17","element":"description"}}],
 "corpus":[{"origine":"corpus","extrait":"Préparer un tableau de suivi.","source":{"item_id":2,"chunk_id":3,"titre":"Suivi de trésorerie"}}]}
```

Dans le module `../humaisen-kb`, fixer `KB_EMBEDDING_PROVIDER=passerelle` et `KB_PASSERELLE_URL=http://127.0.0.1:8002`. Partager `IA_SERVICE_TOKEN` avec la passerelle. Le client livré découpe les appels en lots de 64. L'index et les requêtes doivent utiliser le même fournisseur et le même modèle ; un changement exige de réindexer le corpus dans un index adapté. Les dépendances PostgreSQL et Presidio du lot 4 sont facultatives pour lancer la partie 2.

## Configurer Mistral ou OpenAI

Les réglages sont lus dans l'environnement du processus. Un modèle de fichier est fourni dans `.env.example`. Le fichier `.env` n'est pas chargé automatiquement. En shell POSIX, copier le modèle vers `.env`, le modifier, puis utiliser `set -a`, `. ./.env` et `set +a` dans cet ordre avant de lancer le serveur. Sous PowerShell, définir les variables avec `$env:NOM = "valeur"`.

| Variable | Utilité |
|---|---|
| `IA_FOURNISSEUR` | `demo`, `mistral` ou `openai`. Le choix bascule génération, transcription et embeddings. |
| `MISTRAL_API_KEY` / `OPENAI_API_KEY` | Clé privée du seul fournisseur actif. |
| `IA_SERVICE_TOKEN` / `IA_ADMIN_TOKEN` | Deux secrets distincts propres à l'environnement distant. |
| `IA_MODELE_LLM`, `IA_MODELE_STT`, `IA_MODELE_EMBED`, `IA_DIMENSION` | Remplacement des modèles par défaut et de la dimension attendue. |
| `IA_SEUIL`, `IA_DB` | Seuil de confiance et fichier SQLite, par défaut `var/passerelle.sqlite3`. |
| `IA_USD_ENTREE_M`, `IA_USD_SORTIE_M`, `IA_USD_AUDIO_MIN`, `IA_USD_EMBED_M` | Tarifs du compte, par million de jetons ou minute audio. À revoir si le modèle change. |

Les couples proposés sont `mistral-small-latest` / `voxtral-mini-latest` et `gpt-4.1-mini` / `whisper-1`. Pour les vecteurs, le réglage initial est `mistral-embed` (1 024) ou `text-embedding-3-small` (1 536). Choisir des modèles disponibles sur le compte et compatibles avec le contrat JSON et la transcription par fichier. Seule la configuration change pour les appelants. Les adaptateurs ont été vérifiés avec des réponses HTTP simulées ; la qualité, la latence et la facturation des modèles distants restent à mesurer avec le compte de l'équipe.

## Prompts, coûts et limites de la recette

`passerelle/prompts/qualification.v1.txt` et `brouillon_cr.v1.txt` forment la version 1. À chaque génération, le serveur y ajoute le schéma Pydantic, valide le JSON reçu et conserve l'identifiant de version dans la trace. Pour modifier les règles, créer un nouveau fichier versionné, sélectionner cette version dans `Passerelle._generer` et rejouer les cas de référence.

Le journal technique stocke opération, identifiant du dossier lorsqu'il est disponible, modèle, version du prompt, latence, unités, succès, code d'erreur et coût estimé. Il exclut texte du besoin, transcript et enregistrement. La file métier stocke la proposition, sa justification et la décision humaine. Le temps mesuré va du départ vers l'adaptateur à la fin de validation serveur.

- LLM : `(jetons_entrée × tarif_entrée + jetons_sortie × tarif_sortie) / 1 000 000`.
- Audio facturé à la minute : `secondes_du_WAV × tarif_minute / 60`. Pour un modèle facturé dans d'autres unités, adapter le barème avant d'en tirer un budget.
- Embeddings : `jetons_entrée × tarif_embed / 1 000 000`.
- En cas de tarif ou d'usage manquant, la valeur inconnue est `null`. Une sortie rejetée peut avoir un coût si le fournisseur a retourné l'usage. Les agrégats distinguent somme des coûts connus et nombre de coûts inconnus.
- Taux d'échec : appels fournisseur ou validations en échec divisés par tentatives. Une demande valide à faible confiance est un succès technique. Les rejets avant appel et les relectures du résultat en cache sont exclus.

Les 13 cas fictifs ont une annotation explicite dans `exemples/cas_qualification.json`. La comparaison vérifie domaine, urgence, niveau et destination conjointement. Le mode `demo` utilise des règles pour le texte, relit la transcription d'un seul WAV identifié par son empreinte et calcule des vecteurs de hachage de 384 valeurs. Ces composants servent à rejouer les interfaces. La recette technique couvre aussi les délais, le quota fournisseur, les réponses incorrectes, le contrôle d'accès et le calcul des coûts. Le module de matching Django, l'application de consultation et les écrans du rapport sont à raccorder côté plateforme.

## Références de l'équipe

Répartition IA à quatre, fiche « Personne 2 ». Cahier des charges P127 T4, sections 3 à 7. Module de la personne 4, contrat de contexte et identifiants de domaines. Pour les adaptateurs, voir les références officielles [OpenAI Chat](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create), [OpenAI audio](https://platform.openai.com/docs/api-reference/audio/createTranscription), [OpenAI embeddings](https://platform.openai.com/docs/api-reference/embeddings/create), [Mistral Chat](https://docs.mistral.ai/api/endpoint/chat), [Mistral audio](https://docs.mistral.ai/api/endpoint/audio/transcriptions) et [Mistral embeddings](https://docs.mistral.ai/api/endpoint/embeddings).
