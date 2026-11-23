import os
from pathlib import Path

# Même base que humaisen-kb (personne 4) par défaut : les tables ne se chevauchent pas.
DATABASE_URL = os.getenv(
    "DOSSIER_DATABASE_URL",
    os.getenv("KB_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/humaisen"),
)

# Le rattachement réutilise les embeddings de la personne 4 (humaisen-kb/kb/embeddings.py).
# "local" (modèle multilingue, gratuit), "mistral" (API), "hashing" (tests hors ligne).
EMBEDDING_PROVIDER = os.getenv("KB_EMBEDDING_PROVIDER", "local")
KB_CHEMIN = Path(os.getenv("DOSSIER_KB_CHEMIN", Path(__file__).resolve().parents[2] / "humaisen-kb"))

# Modèle local utilisé pour le rattachement (fournisseur "local"). Par défaut le même
# que la base de connaissances ; voir eval/evaluer.py pour comparer.
MODELE_LOCAL = os.getenv("DOSSIER_MODELE_LOCAL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

# Rattachement d'une nouvelle question (similarité cosinus, voir dossier/rattachement.py) :
#   meilleur score < SEUIL_NOUVELLE                      → nouvelle branche ;
#   la meilleure branche devance la suivante (ou l'option
#   « nouvelle branche », qui vaut SEUIL_NOUVELLE) de MARGE_AUTO → rattachement automatique ;
#   sinon                                                 → proposé au HumAI, qui décide.
# Calibré avec `python -m eval.evaluer --grille` : à refaire si on change de modèle.
SEUIL_NOUVELLE = float(os.getenv("DOSSIER_SEUIL_NOUVELLE", "0.40"))
MARGE_AUTO = float(os.getenv("DOSSIER_MARGE_AUTO", "0.25"))
