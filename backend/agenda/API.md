# Contrat API agenda

Le contrat commun est désormais [backend/API.md](../API.md).

Les anciennes descriptions d'identifiants temporaires et de profils candidats
fournis par le navigateur sont remplacées : les dossiers, experts, consultations,
compétences et disponibilités sont vérifiés en base. Les migrations conservent les
anciens identifiants de consultation dans `legacy_consultation_id`.

Voir aussi [installation, migrations et vérification](README.md).
