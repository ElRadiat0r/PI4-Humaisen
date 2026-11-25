from django.contrib import admin

from .models import Consultation


@admin.register(Consultation)
class ConsultationAdmin(admin.ModelAdmin):
    list_display = ["id", "status", "mode", "recording_allowed", "transcript_version", "started_at", "ended_at"]
    list_filter = ["status", "mode"]
