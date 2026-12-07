# HUMAISEN

HUMAISEN met en relation un client et un expert senior, appelé HumAI, autour d’un Dossier Projet. Le client décrit son besoin. La passerelle IA propose un domaine, un degré d’urgence et un niveau d’expertise. Une demande trop vague passe en relecture avant la recherche d’un expert.

## Modules du dépôt

| Module | Rôle |
| --- | --- |
| [Passerelle IA et qualification](humaisen-ia/README.md) | Qualifie les demandes, tient la file de relecture et donne aux autres modules un accès commun à la génération de texte, à la transcription et aux embeddings. |
| [Base de connaissances](humaisen-kb/README.md) | Recherche des extraits dans un corpus approuvé, restitue leurs sources et prépare l’anonymisation des cas. |
| [Compte rendu — partie 3A](humaisen-cr/README.md) | Prépare le brouillon, permet sa relecture et sa validation par le HumAI, conserve les versions et transmet les statuts au dossier. Démonstration Django avec données fictives. |

## Essayer la partie 2

Le guide de la passerelle donne les commandes pour Windows, macOS et Linux. La démonstration locale utilise des demandes fictives et fonctionne sans clé fournisseur. Elle montre aussi comment une demande en attente rejoint le matching après correction par un administrateur. [Installer le module et lancer la démonstration](humaisen-ia/README.md#démarrage-local)

Le rapport décrit le seuil de confiance, les échanges avec la plateforme et les résultats des tests. [Lire le rapport de la partie 2 (PDF)](humaisen-ia/docs/HUMAISEN_Partie2.pdf)
