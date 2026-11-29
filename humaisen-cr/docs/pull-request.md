Après une consultation, le HumAI peut préparer un compte rendu, le corriger, confirmer sa relecture puis
le publier. Le client voit seulement les versions publiées. Une correction après publication crée une
nouvelle version ; l'historique et les sources restent conservés.

Le module s'intègre au serveur Django existant par `compte_rendu.settings`, sans modifier le code des
modules voisins. Il ajoute les tables et leur migration, les contrôles d'accès, l'API, l'écran de relecture
et la file persistante des notifications `PUT /cr`. Les identifiants attribués par le dossier sont conservés.
Une création distante ambiguë est bloquée pour réconciliation, afin d'éviter un doublon.

Validation locale, Python 3.13 :

- Compte rendu sur PostgreSQL 16 : **67 tests réussis**, dont validations concurrentes et raccordement
  au vrai code P3b dans ses tables PostgreSQL.
- Compte rendu et audio sur SQLite : **212 réussis, 4 ignorés** sur 216 tests.
- Audio sur PostgreSQL : **148 réussis, 1 ignoré** (transcription réelle optionnelle).
- Passerelle : **18 réussis** ; dossier sur PostgreSQL : **29 réussis**.
- Contrôle Django, cohérence des migrations, compilation Python et dépendances vérifiés.
- Démonstration console exécutée, données fictives uniquement, aucun appel IA payant.

La démo se lance avec `humaisen-cr/demarrer-demo.ps1` après installation décrite dans le README.
La section 8.5 et un texte d'oral sont fournis dans `humaisen-cr/docs/`.
Les correspondances réelles des identifiants restent à configurer avec la plateforme, selon la décision
confirmée : stockage/historique Django et transmission d'une copie à P3b. L'extraction des pièces privées
et le durcissement de l'API P3b (immutabilité et idempotence) restent à coordonner. Les dépendances P4
d'anonymisation n'ont pas été retestées. La vérification visuelle Chrome est restée indisponible ; les
formulaires et la connexion sont testés automatiquement. Les résultats de CI distante ne sont pas présumés.
