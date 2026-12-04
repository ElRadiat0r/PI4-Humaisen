from datetime import timedelta
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase, APIClient
from apps.experts.models import Skill, ExpertSkill, ExpertProfile


class ClientExpertJourneyTests(APITestCase):
    def authenticated(self, email, role):
        client = APIClient()
        password = "SyntheticPassword123!"
        response = client.post("/api/auth/register/", {"email": email, "password": password, "role": role}, format="json")
        self.assertEqual(response.status_code, 201)
        login = client.post("/api/auth/login/", {"email": email, "password": password}, format="json")
        self.assertEqual(login.status_code, 200)
        client.credentials(HTTP_AUTHORIZATION="Bearer " + login.data["tokens"]["access"])
        return client

    def test_real_jwt_owner_matching_booking_reschedule_cancel(self):
        client = self.authenticated("journey.client@test.test", "client")
        humai = self.authenticated("journey.expert@test.test", "humai")
        profile = humai.get("/api/experts/me/")
        self.assertEqual(profile.status_code, 200)
        expert = ExpertProfile.objects.get(pk=profile.data["id"])
        admin = get_user_model().objects.create_user(email="journey.admin@test.test", role="admin")
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.post(f"/api/experts/{expert.pk}/verify/").status_code, 200)
        skill = Skill.objects.create(name="Python")
        ExpertSkill.objects.create(expert=expert, skill=skill)
        project = client.post("/api/projects/", {"title": "Client journey", "description": "A sufficiently detailed request for expert advice", "domain": "IT", "consent_data_processing": True}, format="json")
        self.assertEqual(project.status_code, 201)
        project_id = project.data["id"]
        self.assertEqual(client.post(f"/api/projects/{project_id}/submit/").status_code, 200)
        start = timezone.now()+timedelta(days=3)
        slots = []
        for i in range(2):
            response = humai.post("/api/availability/", {"expert_id": expert.pk, "starts_at": (start+timedelta(days=i)).isoformat(), "ends_at": (start+timedelta(days=i,hours=1)).isoformat()}, format="json")
            self.assertEqual(response.status_code, 201)
            slots.append(response.data["id"])
        matched = client.post("/api/matching/", {"required_skills": ["Python"], "starts_at": start.isoformat(), "ends_at": (start+timedelta(hours=1)).isoformat()}, format="json")
        self.assertEqual(matched.data["results"][0]["expert_id"], expert.pk)
        booked = client.post("/api/appointments/", {"expert_id": expert.pk, "project_id": project_id, "consultation_id": project_id, "slot": slots[0]}, format="json")
        self.assertEqual(booked.status_code, 201)
        url = f"/api/appointments/{booked.data['id']}/"
        self.assertEqual(humai.post(url+"reschedule/", {"slot_id": slots[1]}, format="json").status_code, 200)
        self.assertEqual(client.post(url+"cancel/").status_code, 200)
        final = client.get(f"/api/projects/{project_id}/")
        self.assertEqual((final.data["status"], final.data["assigned_expert"]), ("SUBMITTED", None))
