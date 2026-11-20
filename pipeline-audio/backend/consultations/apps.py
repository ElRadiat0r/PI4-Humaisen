from django.apps import AppConfig


class ConsultationsConfig(AppConfig):
    name = "consultations"
    verbose_name = "Consultations (pipeline audio)"

    def ready(self):
        from . import checks  # noqa: F401  (enregistre les vérifications --deploy)
