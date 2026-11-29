# Audit et décisions — 29 novembre 2026

Point de départ : `main`, commit `73e353b`, répertoire initialement propre.
Branche dédiée : `feat/compte-rendu`.

## Architecture et travail réutilisé

- P1 : Django et Django REST Framework, modèles communs provisoires, utilisateurs connectés,
  fichiers versionnés, PostgreSQL ou SQLite ; Celery facultatif pour la transcription.
- P2 : API FastAPI, schémas Pydantic, fournisseur démo et génération de brouillons avec références.
- P3b : fonctions Python et API FastAPI, schéma PostgreSQL comprenant déjà `compte_rendu`.
- P4 : API FastAPI, recherche PostgreSQL/pgvector et anonymisation Presidio.

Les README, dépendances, contrats, modèles, tests et l'arborescence complète ont été examinés.
Les cinq branches distantes accessibles sont `main`, `feat/pipeline-audio`, `feat/passerelle-ia`,
`personne-3b-dossier` et `personne4-integration`. Aucun module 3A n'y était présent.
Les références des PR 1, 2 et 3 correspondent aux travaux dossier, passerelle et audio déjà fusionnés
d'après l'historique Git. Leurs descriptions et commentaires n'ont pas été accessibles : connecteur GitHub
sans accès à ce dépôt, `gh` non authentifié et réponse 404 de l'API non authentifiée. La lecture Git fonctionne.

Le module réutilise les formats P1/P2/P3b et le fournisseur démo P2. Aucun fournisseur IA n'est recodé.
L'application Django est livrée dans `humaisen-cr`, installable localement ; `compte_rendu.settings` étend
la configuration du serveur P1 et `compte_rendu.urls` conserve ses routes. Aucun code voisin n'est modifié.

## Décisions confirmées par Alexandre

1. Django conserve les comptes rendus et l'historique, puis transmet une copie au dossier par `PUT /cr`.
2. Aucune correspondance réelle d'identifiants n'est connue : la démo configure une liaison explicite,
   et la plateforme devra fournir les correspondances réelles. Aucune équivalence n'est devinée.

Ces réponses débloquent l'intégration : modèles, migration, transactions, API authentifiée, écran de
relecture, notifications persistantes et démonstration ont été réalisés après confirmation du choix.

## Écarts constatés et traitement

- P2 ne produit pas `points_en_suspens` : liste vide soumise à la relecture humaine.
- P2 produit des étapes textuelles : adaptation en objets sans responsable/échéance inventés.
- Les pièces P3b donnent un lien de fichier, pas son texte : pas d'extraction privée improvisée.
- P3b attribue un identifiant si absent : celui-ci est enregistré localement puis réutilisé.
- Premier envoi ambigu : aucune relance automatique qui risquerait de dupliquer un compte rendu.
  Réconciliation par lecture et comparaison du document distant.
- Les écritures P3b/P4 supposent un backend de confiance : leur protection réseau est à configurer.
- P3b accepte encore `publie → publie` et peut recalculer deux fois le résumé lors d'un rejeu :
  amélioration à coordonner, code voisin laissé intact. Le cycle 3A interdit la modification d'une publication.

## Vérification

Voir les chiffres et commandes dans le README. Tests locaux sur SQLite et sur un conteneur PostgreSQL 16
isolé, avec données exclusivement fictives. Le conteneur de test n'est pas la base partagée du projet.
La migration est cohérente avec les modèles (`makemigrations --check`) et le contrôle Django ne signale
aucun problème. Les dépendances sont vérifiées (`pip check`).

La vérification visuelle dans Chrome a été interrompue par l'outil, qui ne pouvait pas établir l'URL courante
avec assez de fiabilité. Aucune validation visuelle n'est revendiquée. La connexion, la protection des
formulaires, leur rendu HTML et les actions de correction/validation/publication sont testés automatiquement.