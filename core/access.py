from django.db.models import Q
from django.utils import timezone

from .models import Project


def accessible_projects(user, *, topic, at=None):
    """
    Return only active projects for which the authenticated user has a
    currently valid project-wide or topic-specific grant.

    Callers must use this queryset as the base for project-scoped reads and
    writes; a client-supplied project ID must never be queried independently.
    """
    if not getattr(user, "is_authenticated", False):
        return Project.objects.none()

    instant = at or timezone.now()
    return (
        Project.objects.filter(
            active=True,
            organization__active=True,
            grants__user=user,
            grants__starts_at__lte=instant,
            grants__expires_at__gt=instant,
            grants__revoked_at__isnull=True,
        )
        .filter(Q(grants__topic="") | Q(grants__topic=topic))
        .distinct()
    )
