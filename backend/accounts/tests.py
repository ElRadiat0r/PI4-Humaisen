
from types import SimpleNamespace

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase

from .models import User
from .permissions import IsClient, IsHumai, IsAdmin, IsClientOrHumai


class RolePermissionsTests(TestCase):

    def setUp(self):
        self.client_user = User.objects.create_user(
            email="client@test.com",
            password="TestPassword123!",
            role=User.Role.CLIENT
        )
        self.humai_user = User.objects.create_user(
            email="humai@test.com",
            password="TestPassword123!",
            role=User.Role.HUMAI
        )
        self.admin_user = User.objects.create_superuser(
            email="admin@test.com",
            password="TestPassword123!"
        )

    def check_permission(self, permission_class, user):
        request = SimpleNamespace(user=user)
        return permission_class().has_permission(request, None)

    def test_is_client(self):
        self.assertTrue(self.check_permission(IsClient, self.client_user))
        self.assertFalse(self.check_permission(IsClient, self.humai_user))

    def test_is_humai(self):
        self.assertTrue(self.check_permission(IsHumai, self.humai_user))
        self.assertFalse(self.check_permission(IsHumai, self.client_user))

    def test_is_admin(self):
        self.assertTrue(self.check_permission(IsAdmin, self.admin_user))
        self.assertFalse(self.check_permission(IsAdmin, self.client_user))

    def test_is_client_or_humai(self):
        self.assertTrue(self.check_permission(IsClientOrHumai, self.client_user))
        self.assertTrue(self.check_permission(IsClientOrHumai, self.humai_user))
        self.assertFalse(self.check_permission(IsClientOrHumai, self.admin_user))

    def test_anonymous_user_denied(self):
        anonymous_user = SimpleNamespace(is_authenticated=False)

        self.assertFalse(self.check_permission(IsClient, anonymous_user))
        self.assertFalse(self.check_permission(IsHumai, anonymous_user))
        self.assertFalse(self.check_permission(IsAdmin, anonymous_user))
        self.assertFalse(self.check_permission(IsClientOrHumai, anonymous_user))


class AuthenticationAPITests(APITestCase):

    def setUp(self):
        self.password = "S3cure-Humaisen-2026!"
        self.user = User.objects.create_user(
            email="test@test.com",
            password=self.password,
            role=User.Role.CLIENT
        )

    def authenticate_as(self, user):
        response = self.client.post(
            "/api/auth/login/",
            {"email": user.email, "password": self.password},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        access = response.data["tokens"]["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        return response.data["tokens"]["refresh"]

    def test_register_client(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "email": "newclient@test.com",
                "password": self.password
            },
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["user"]["role"], User.Role.CLIENT)

    def test_register_humai(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "email": "newhumai@test.com",
                "password": self.password,
                "role": "humai"
            },
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["user"]["role"], User.Role.HUMAI)

    def test_public_registration_cannot_create_admin(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "email": "newadmin@test.com",
                "password": self.password,
                "role": "admin"
            },
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_returns_tokens(self):
        response = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": self.password},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data["tokens"])
        self.assertIn("refresh", response.data["tokens"])

    def test_login_rejects_wrong_password(self):
        response = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": "WrongPassword123!"},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_requires_authentication(self):
        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_returns_authenticated_user(self):
        self.authenticate_as(self.user)

        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["email"], self.user.email)
        self.assertEqual(response.data["role"], User.Role.CLIENT)

    def test_logout_revokes_own_refresh_token(self):
        refresh = self.authenticate_as(self.user)

        response = self.client.post(
            "/api/auth/logout/",
            {"refresh": refresh},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_logout_rejects_another_users_refresh_token(self):
        other_user = User.objects.create_user(
            email="other@test.com",
            password=self.password,
            role=User.Role.HUMAI
        )

        self.authenticate_as(self.user)

        other_login = self.client.post(
            "/api/auth/login/",
            {"email": other_user.email, "password": self.password},
            format="json"
        )
        other_refresh = other_login.data["tokens"]["refresh"]

        response = self.client.post(
            "/api/auth/logout/",
            {"refresh": other_refresh},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
