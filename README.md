# PI4-Humaisen

L'expertise humaine, augmentée par l'IA : plateforme de mise en relation entre
clients et experts HumAI, projet PI² n°127.

Le backend Django/PostgreSQL réunit les comptes et JWT (`accounts`), les dossiers
et profils (`apps.projects`, `apps.experts`), et les disponibilités, rendez-vous
et matching (`agenda`). Le [contrat P3](backend/agenda/README.md) décrit les API,
les permissions, les migrations et les tests PostgreSQL.

Les composants de restitution P5 sont dans `backend/apps/reports` et
`frontend/src/person5`. Leur [contrat d'intégration](backend/API_CONTRACT_P5.md)
décrit les raccords encore nécessaires. Les interfaces React de l'équipe ne sont
pas encore réunies sur `main` : ce dépôt ne constitue pas encore un MVP complet
validé de bout en bout.
