from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from .models import Project, ProjectGrant


ACTION_ROLES = {
    "read": {ProjectGrant.Role.VIEWER, ProjectGrant.Role.CONTRIBUTOR, ProjectGrant.Role.REVIEWER, ProjectGrant.Role.MANAGER},
    "create": {ProjectGrant.Role.CONTRIBUTOR, ProjectGrant.Role.MANAGER},
    "update": {ProjectGrant.Role.CONTRIBUTOR, ProjectGrant.Role.MANAGER},
    "review": {ProjectGrant.Role.REVIEWER, ProjectGrant.Role.MANAGER},
    "manage": {ProjectGrant.Role.MANAGER},
}


def accessible_projects(user, *, topic, at=None):
    """
    Return projects covered by one currently valid project-wide or
    topic-specific grant. This is a read-scope queryset, not an action check.
    """
    if not getattr(user, "is_authenticated", False):
        return Project.objects.none()

    instant = at or timezone.now()
    return Project.objects.filter(
        Q(grants__topic="") | Q(grants__topic=topic),
        active=True,
        organization__active=True,
        grants__user=user,
        grants__starts_at__lte=instant,
        grants__expires_at__gt=instant,
        grants__revoked_at__isnull=True,
    ).distinct()


def has_project_permission(user, project_id, *, topic, action, at=None):
    """Check an explicit action against a live grant; unknown actions deny."""
    allowed_roles = ACTION_ROLES.get(action)
    if not allowed_roles or not getattr(user, "is_authenticated", False):
        return False

    instant = at or timezone.now()
    return Project.objects.filter(
        Q(grants__topic="") | Q(grants__topic=topic),
        pk=project_id,
        active=True,
        organization__active=True,
        grants__user=user,
        grants__role__in=allowed_roles,
        grants__starts_at__lte=instant,
        grants__expires_at__gt=instant,
        grants__revoked_at__isnull=True,
    ).exists()


def get_accessible_project_or_404(user, project_id, *, topic, at=None):
    """
    Resolve a client-supplied project identifier only inside the caller's
    currently authorized queryset. Return the same 404 for unknown and
    unauthorized IDs to avoid disclosing cross-tenant project existence.
    """
    try:
        return accessible_projects(user, topic=topic, at=at).get(pk=project_id)
    except Project.DoesNotExist:
        raise Http404("Projeto não encontrado.") from None


def resolve_project_for_action_or_404(user, project_id, *, topic, action, at=None):
    """
    Resolve a project only when the caller has the requested action permission.

    Use this at the start of every project-scoped view before reading or
    mutating project data. Unknown actions and unauthorized IDs deliberately
    share the same 404 response.
    """
    if not has_project_permission(
        user, project_id, topic=topic, action=action, at=at
    ):
        raise Http404("Projeto não encontrado.")

    return get_accessible_project_or_404(
        user, project_id, topic=topic, at=at
    )
