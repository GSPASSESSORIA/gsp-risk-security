from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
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


class AccessibleProjectsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="scope-user")
        self.org_a = Organization.objects.create(name="Empresa fictícia A", slug="scope-a")
        self.org_b = Organization.objects.create(name="Empresa fictícia B", slug="scope-b")
        self.project_a = Project.objects.create(organization=self.org_a, name="Projeto A", code="A")
        self.project_b = Project.objects.create(organization=self.org_b, name="Projeto B", code="B")

    def grant(self, project, topic="", *, role=ProjectGrant.Role.VIEWER, starts=None, expires=None, revoked=None):
        now = timezone.now()
        return ProjectGrant.objects.create(
            project=project, user=self.user, topic=topic, role=role,
            starts_at=starts or now - timedelta(minutes=1),
            expires_at=expires or now + timedelta(minutes=1),
            revoked_at=revoked, created_by=self.user,
        )

    def test_scope_is_limited_to_granted_project_and_topic(self):
        from .access import accessible_projects
        self.grant(self.project_a, "vistoria")
        self.assertQuerySetEqual(accessible_projects(self.user, topic="vistoria"), [self.project_a], transform=lambda project: project)
        self.assertFalse(accessible_projects(self.user, topic="financeiro").exists())
        self.assertFalse(accessible_projects(self.user, topic="vistoria").filter(pk=self.project_b.pk).exists())

    def test_expired_and_revoked_grants_are_denied(self):
        from .access import accessible_projects
        now = timezone.now()
        self.grant(self.project_a, starts=now - timedelta(hours=2), expires=now - timedelta(hours=1))
        self.grant(self.project_b, starts=now - timedelta(minutes=2), expires=now + timedelta(hours=1), revoked=now - timedelta(seconds=1))
        self.assertFalse(accessible_projects(self.user, topic="vistoria", at=now).exists())

    def test_anonymous_user_is_denied(self):
        from .access import accessible_projects
        from django.contrib.auth.models import AnonymousUser
        self.assertFalse(accessible_projects(AnonymousUser(), topic="vistoria").exists())

    def test_topic_cannot_be_combined_with_a_different_active_grant(self):
        from .access import accessible_projects
        now = timezone.now()
        self.grant(self.project_a, "financeiro", starts=now - timedelta(minutes=1), expires=now + timedelta(hours=1))
        self.grant(self.project_a, "vistoria", starts=now - timedelta(hours=2), expires=now - timedelta(hours=1))
        self.assertFalse(accessible_projects(self.user, topic="vistoria", at=now).exists())

    def test_resolver_returns_only_authorized_project(self):
        from .access import get_accessible_project_or_404
        self.grant(self.project_a, "vistoria")
        self.assertEqual(get_accessible_project_or_404(self.user, self.project_a.pk, topic="vistoria"), self.project_a)

    def test_resolver_hides_cross_organization_project_existence(self):
        from .access import get_accessible_project_or_404
        self.grant(self.project_a, "vistoria")
        with self.assertRaises(Http404):
            get_accessible_project_or_404(self.user, self.project_b.pk, topic="vistoria")

    def test_resolver_returns_404_for_anonymous_user(self):
        from .access import get_accessible_project_or_404
        from django.contrib.auth.models import AnonymousUser
        with self.assertRaises(Http404):
            get_accessible_project_or_404(AnonymousUser(), self.project_a.pk, topic="vistoria")

    def test_action_permissions_follow_role_and_fail_closed(self):
        from .access import has_project_permission

        self.grant(self.project_a, "vistoria", role=ProjectGrant.Role.VIEWER)
        self.assertTrue(has_project_permission(self.user, self.project_a.pk, topic="vistoria", action="read"))
        self.assertFalse(has_project_permission(self.user, self.project_a.pk, topic="vistoria", action="update"))
        self.assertFalse(has_project_permission(self.user, self.project_a.pk, topic="vistoria", action="unknown"))

    def test_contributor_reviewer_and_manager_have_distinct_actions(self):
        from .access import has_project_permission

        cases = (
            (ProjectGrant.Role.CONTRIBUTOR, "create", True, "review", False),
            (ProjectGrant.Role.REVIEWER, "review", True, "update", False),
            (ProjectGrant.Role.MANAGER, "manage", True, "update", True),
        )
        for index, (role, allowed_action, allowed, denied_action, denied) in enumerate(cases):
            project = Project.objects.create(
                organization=self.org_a, name=f"Projeto papel {index}", code=f"ROLE-{index}"
            )
            self.grant(project, "vistoria", role=role)
            self.assertEqual(
                has_project_permission(self.user, project.pk, topic="vistoria", action=allowed_action),
                allowed,
            )
            self.assertEqual(
                has_project_permission(self.user, project.pk, topic="vistoria", action=denied_action),
                denied,
            )

    def test_action_permission_denies_expired_grant(self):
        from .access import has_project_permission

        now = timezone.now()
        self.grant(
            self.project_a, "vistoria", role=ProjectGrant.Role.MANAGER,
            starts=now - timedelta(hours=2), expires=now - timedelta(hours=1),
        )
        self.assertFalse(
            has_project_permission(self.user, self.project_a.pk, topic="vistoria", action="manage", at=now)
        )


    def test_action_resolver_hides_project_when_role_lacks_action(self):
        from .access import resolve_project_for_action_or_404

        self.grant(self.project_a, "vistoria", role=ProjectGrant.Role.VIEWER)
        with self.assertRaises(Http404):
            resolve_project_for_action_or_404(
                self.user, self.project_a.pk, topic="vistoria", action="update"
            )

    def test_action_resolver_allows_only_matching_topic_and_action(self):
        from .access import resolve_project_for_action_or_404

        self.grant(self.project_a, "vistoria", role=ProjectGrant.Role.CONTRIBUTOR)
        self.assertEqual(
            resolve_project_for_action_or_404(
                self.user, self.project_a.pk, topic="vistoria", action="update"
            ),
            self.project_a,
        )
        with self.assertRaises(Http404):
            resolve_project_for_action_or_404(
                self.user, self.project_a.pk, topic="financeiro", action="update"
            )

    def test_action_resolver_denies_anonymous_user(self):
        from .access import resolve_project_for_action_or_404
        from django.contrib.auth.models import AnonymousUser

        with self.assertRaises(Http404):
            resolve_project_for_action_or_404(
                AnonymousUser(), self.project_a.pk, topic="vistoria", action="read"
            )


    def test_action_resolver_denies_revoked_grant(self):
        from .access import resolve_project_for_action_or_404

        now = timezone.now()
        self.grant(
            self.project_a, "vistoria", role=ProjectGrant.Role.MANAGER,
            starts=now - timedelta(hours=1), expires=now + timedelta(hours=1),
            revoked=now - timedelta(minutes=1),
        )
        with self.assertRaises(Http404):
            resolve_project_for_action_or_404(
                self.user, self.project_a.pk, topic="vistoria", action="manage", at=now
            )

    def test_action_resolver_denies_unknown_action(self):
        from .access import resolve_project_for_action_or_404

        self.grant(self.project_a, "vistoria", role=ProjectGrant.Role.MANAGER)
        with self.assertRaises(Http404):
            resolve_project_for_action_or_404(
                self.user, self.project_a.pk, topic="vistoria", action="export_all"
            )

    def test_action_resolver_denies_at_exact_expiration_boundary(self):
        from .access import resolve_project_for_action_or_404

        now = timezone.now()
        self.grant(
            self.project_a, "vistoria", role=ProjectGrant.Role.MANAGER,
            starts=now - timedelta(hours=1), expires=now,
        )
        with self.assertRaises(Http404):
            resolve_project_for_action_or_404(
                self.user, self.project_a.pk, topic="vistoria", action="manage", at=now
            )
