import os

DATABASE_URL = os.getenv("KB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/humaisen")

# "local" (sentence-transformers, gratuit, données restent sur la machine),
# "mistral" (API Mistral, nécessite MISTRAL_API_KEY),
# "hashing" (sans modèle, pour tests hors ligne uniquement : qualité faible).
# "passerelle" : utilise le service IA commun de la personne 2.
EMBEDDING_PROVIDER = os.getenv("KB_EMBEDDING_PROVIDER", "local")
LOCAL_MODEL = os.getenv("KB_LOCAL_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

CHUNK_MAX_CHARS = int(os.getenv("KB_CHUNK_MAX_CHARS", "800"))

# Sel pour l'empreinte des dossiers d'origine des cas anonymisés. À changer en prod.
EMPREINTE_SEL = os.getenv("KB_EMPREINTE_SEL", "change-moi")
