# Interface React HUMAISEN

Node 24 a servi à la validation. Depuis ce dossier, copier `.env.example` vers
`.env` et adapter `VITE_API_URL` si nécessaire, puis :

```text
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Le [backend](../backend/agenda/README.md) doit fonctionner sur 127.0.0.1:8000.
Ouvrir http://127.0.0.1:5173. L'inscription crée un compte client ou HumAI réel ;
les administrateurs sont créés côté Django. Il n'existe pas de compte admin local
automatique. Aucun mot de passe utilisateur n'est stocké dans le navigateur.

Les dossiers et fichiers privés, profils, vérifications administrateur, créneaux,
règles hebdomadaires, réservations, consultations et rappels utilisent les API.
Les JWT sont stockés localement pour la session, renouvelés une fois au besoin,
et supprimés lors de la déconnexion/expiration. Un changement de compte réinitialise
les pages pour ne pas afficher les données de l'utilisateur précédent.

Les créneaux ponctuels sont saisis/affichés dans le fuseau du navigateur ; les règles
hebdomadaires indiquent leur propre fuseau. Le matching propose uniquement les
créneaux réservables renvoyés par le serveur. Les refus 409 sont affichés lorsqu'une
autre opération a changé l'agenda. Les consultations sont des étapes métier, pas
des appels audio. Terminer ne livre pas automatiquement une restitution.

Les rappels sont chargés à l'ouverture, toutes les 60 secondes si l'onglet est visible
et au retour dans l'onglet. Une app fermée ne reçoit aucun rappel/e-mail/push.
Les composants P5 sont conservés sans être montés ni appeler un fournisseur IA.

```text
npm test
npm run lint
npm run build
```

La suite Node teste JSON/multipart/téléchargements JWT, renouvellement et courses de
session, clients API, sélection des créneaux et polling avec horloge contrôlée.
Elle complète les tests PostgreSQL et la vérification réelle dans un navigateur.
