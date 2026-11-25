from django.apps import AppConfig


class ConsultationsConfig(AppConfig):
    name = "consultations"
    verbose_name = "Consultations (pipeline audio)"

    def ready(self):
        from . import checks, signals  # noqa: F401  (vérifications --deploy, réaction au retrait du consentement)
