from datetime import timedelta
from .tests import AgendaFixture
from .models import Appointment
from apps.projects.models import Project


class AppointmentIntervalTests(AgendaFixture):
    def booking(self, start, end, project=None, **extra):
        return self.client.post("/api/appointments/", {"project_id": (project or self.project).pk,
            "expert_id": self.expert.pk, "slot": self.slot.pk, "starts_at": start.isoformat(),
            "ends_at": end.isoformat(), **extra}, format="json")

    def other_project(self):
        return Project.objects.create(owner=self.user, title="Other interval", description="Another synthetic test project", status="SUBMITTED")

    def test_adjacent_subwindows_share_one_slot_and_keep_own_times(self):
        middle = self.start + timedelta(minutes=30)
        first = self.booking(self.start, middle)
        second = self.booking(middle, self.end, self.other_project())
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        self.assertEqual(Appointment.objects.get(pk=first.data["id"]).ends_at, middle)
        self.assertEqual(Appointment.objects.filter(slot=self.slot, status="confirmed").count(), 2)

    def test_overlapping_subwindows_are_refused(self):
        self.assertEqual(self.booking(self.start, self.start+timedelta(minutes=40)).status_code, 201)
        self.assertEqual(self.booking(self.start+timedelta(minutes=30), self.end, self.other_project()).status_code, 409)

    def test_window_must_be_contained_and_both_dates_provided(self):
        self.assertEqual(self.booking(self.start-timedelta(minutes=1), self.end).status_code, 400)
        self.assertEqual(self.booking(self.start, self.end+timedelta(minutes=1)).status_code, 400)
        self.assertEqual(self.booking(self.end, self.start).status_code, 400)
        self.assertEqual(self.client.post("/api/appointments/", {"project_id": self.project.pk, "expert_id": self.expert.pk, "slot": self.slot.pk, "starts_at": self.start.isoformat()}, format="json").status_code, 400)

    def test_reschedule_same_slot_changes_only_own_window(self):
        first = self.booking(self.start, self.start+timedelta(minutes=20))
        url = f"/api/appointments/{first.data['id']}/reschedule/"
        response = self.client.post(url, {"slot_id": self.slot.pk, "starts_at": (self.start+timedelta(minutes=30)).isoformat(), "ends_at": self.end.isoformat()}, format="json")
        self.assertEqual(response.status_code, 200)
        appointment = Appointment.objects.get(pk=first.data["id"])
        self.assertEqual(appointment.starts_at, self.start+timedelta(minutes=30))
        self.assertEqual(appointment.slot_id, self.slot.pk)
        self.assertEqual(appointment.reminder_revision, 1)

    def test_legacy_booking_without_window_keeps_entire_slot(self):
        response = self.create_appointment()
        appointment = Appointment.objects.get(pk=response.data["id"])
        self.assertEqual((appointment.starts_at, appointment.ends_at), (self.start, self.end))
