# Présenter ma contribution en deux minutes

« Ma contribution est le module Compte rendu. Il transforme une consultation en document structuré,
mais le client ne peut lire ce document qu'après relecture et validation par l'expert HumAI.

Prenons une boutique fictive qui demande comment prévoir sa trésorerie. Le client explique sa difficulté,
et l'expert conseille un tableau hebdomadaire des recettes et des dépenses. Le module audio fournit
la transcription. Mon module vérifie ce texte, récupère le contexte utile, puis demande un brouillon
à la passerelle IA, qui est le point d'accès commun aux modèles.

Je n'ai donc pas développé un nouveau modèle d'intelligence artificielle. J'ai développé le parcours qui
rend son résultat utilisable : structurer les sections, vérifier les sources, permettre les corrections,
enregistrer la validation humaine et contrôler ce que le client peut voir.

Le compte rendu passe par quatre états : brouillon, en correction, validé et publié. Une correction après
validation oblige à valider de nouveau. Une version publiée reste conservée ; une correction ultérieure
crée une nouvelle version. On peut ainsi retrouver qui a fait quoi et à quelle date.

Django, le serveur de l'application, conserve les documents et l'historique dans la base. Une file d'envoi
prévient ensuite le module dossier de chaque changement. Si ce service ne répond pas, mon travail reste
sauvegardé et l'envoi attend. Si le résultat d'une première création est incertain, on vérifie avant de
renvoyer pour éviter un doublon.

Les 67 tests de mon module passent sur PostgreSQL, y compris les droits, les erreurs et deux validations
simultanées. La démonstration utilise des données fictives et aucune IA payante. Il reste à configurer
avec l'équipe les correspondances réelles entre les identifiants de la plateforme et ceux du dossier. »

## Démonstration à montrer

Lancer `humaisen-cr/demarrer-demo.ps1` selon le README. Montrer le brouillon côté expert et son absence
côté client ; corriger, valider, publier ; actualiser côté client ; ouvrir la version 2 et montrer que la
version 1 reste disponible. Expliquer que les envois au dossier sont simulés dans l'écran de démonstration,
mais qu'un test séparé a bien utilisé le vrai code dossier avec PostgreSQL.