# Audio d'exemple (fictif)

`consultation-fictive-01.wav` : 9 s, voix de synthèse (Piper, voix `fr_FR-siwis-medium`, jeu de données SIWIS sous
licence CC BY 4.0). Texte lu, entièrement inventé :

> Bonjour, j'ai une question sur mon bail. Le propriétaire ne m'a pas rendu le dépôt de garantie.
> Bonjour, je vous écoute. Avez-vous fait un état des lieux de sortie ?

Régénérer ou en créer d'autres :

```bash
pip install piper-tts && python -m piper.download_voices fr_FR-siwis-medium
echo "Texte fictif..." | python -m piper -m fr_FR-siwis-medium -f samples/audio/consultation-fictive-02.wav
```

Règle : jamais d'enregistrement de vraie personne ni de vraie situation dans ce dossier.
