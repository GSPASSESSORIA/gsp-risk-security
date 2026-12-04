from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from .models import Organization, Project, ProjectGrant

class ProjectGrantTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Empresa fictícia A", slug="empresa-a")
        self.user = get_user_model().objects.create_user(username="teste", password="not-a-real-secret")
        self.project = Project.objects.create(organization=self.org, name="Projeto fictício", code="P-001")

    def test_grant_is_active_only_inside_time_window(self):
        start = timezone.now()
        grant = ProjectGrant.objects.create(project=self.project, user=self.user, role=ProjectGrant.Role.VIEWER, starts_at=start, expires_at=start + timedelta(hours=1), created_by=self.user)
        self.assertTrue(grant.is_active_at(start + timedelta(minutes=5)))
        self.assertFalse(grant.is_active_at(start + timedelta(hours=1)))

    def test_expired_or_revoked_grant_is_inactive(self):
        start = timezone.now()
        grant = ProjectGrant.objects.create(project=self.project, user=self.user, role=ProjectGrant.Role.CONTRIBUTOR, starts_at=start, expires_at=start + timedelta(hours=1), created_by=self.user)
        grant.revoked_at = start + timedelta(minutes=1)
        grant.save(update_fields=["revoked_at"])
        self.assertFalse(grant.is_active_at(start + timedelta(minutes=2)))

    def test_invalid_window_is_rejected_by_model_validation(self):
        now = timezone.now()
        grant = ProjectGrant(project=self.project, user=self.user, role=ProjectGrant.Role.VIEWER, starts_at=now, expires_at=now, created_by=self.user)
        with self.assertRaises(ValidationError):
            grant.full_clean()
