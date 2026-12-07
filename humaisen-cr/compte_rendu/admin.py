from django.contrib import admin
from .models import CompteRendu, Evenement, LiaisonDossier


class LectureSeule(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CompteRendu)
class CompteRenduAdmin(LectureSeule):
    list_display = ["id", "liaison", "version", "statut", "revision", "dossier_cr_id"]


@admin.register(Evenement)
class EvenementAdmin(LectureSeule):
    list_display = ["id", "compte_rendu", "action", "acteur", "envoi", "tentatives", "erreur"]


@admin.register(LiaisonDossier)
class LiaisonAdmin(admin.ModelAdmin):
    list_display = ["id", "consultation", "dossier_id", "echange_id", "expert", "demonstration"]

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (obj is None or not obj.comptes_rendus.exists())

    def has_delete_permission(self, request, obj=None):
        return False
