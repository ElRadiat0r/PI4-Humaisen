# PI4-Humaisen

L'expertise humaine, augmentée par l'IA : plateforme PI² n°127 réunissant des
clients et des experts HumAI.

Le frontend React utilise l'API Django/PostgreSQL pour l'inscription et la connexion
JWT, les dossiers et fichiers privés, les profils et vérifications des experts,
le matching, les disponibilités ponctuelles/hebdomadaires, les rendez-vous et les
consultations métier. Des rappels privés sont chargés pendant l'ouverture de l'app.
Les historiques des branches P2 et du frontend d'Alaya sont conservés.

- [Contrat API partagé](backend/API.md)
- [Backend : installation, migrations et vérification](backend/agenda/README.md)
- [Frontend : démarrage et tests](frontend/README.md)
- [Raccords de restitution P5 encore nécessaires](backend/API_CONTRACT_P5.md)

Les consultations n'intègrent pas d'audio. La restitution et le service IA externe
restent à raccorder par leur responsable ; aucun appel fournisseur n'est nécessaire
pour les parcours de cette version. Les rappels ne sont pas envoyés quand l'app est
fermée : ils ne constituent ni un service d'e-mail ni une notification push.
