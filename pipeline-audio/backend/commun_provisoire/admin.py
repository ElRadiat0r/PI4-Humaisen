from django.contrib import admin

from .models import Appointment, Artifact, AuditEvent, Project

admin.site.register([Project, Appointment, Artifact, AuditEvent])
