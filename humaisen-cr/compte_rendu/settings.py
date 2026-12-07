"""Extension du backend P1 : même processus Django, mêmes utilisateurs et même base."""
from config.settings import *  # noqa: F403

INSTALLED_APPS = [*INSTALLED_APPS, "compte_rendu"]
ROOT_URLCONF = "compte_rendu.urls"
CR_SERVICES_MODE = env("CR_SERVICES_MODE", "disabled")
CR_KB_URL = env("CR_KB_URL", "http://127.0.0.1:8004")
CR_IA_URL = env("CR_IA_URL", "http://127.0.0.1:8002")
CR_DOSSIER_URL = env("CR_DOSSIER_URL", "http://127.0.0.1:8005")
CR_IA_TOKEN = env("IA_SERVICE_TOKEN")
CR_PASSERELLE_PATH = BASE_DIR.parent.parent / "humaisen-ia"
# Une base séparée pour la démo si demandée ; ne touche pas la base P1 existante.
if env("CR_SQLITE_PATH") and DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    DATABASES["default"]["NAME"] = env("CR_SQLITE_PATH")
