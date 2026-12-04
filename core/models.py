from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

class Organization(models.Model):
    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=80, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

class Project(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="projects")
    name = models.CharField(max_length=180)
    code = models.CharField(max_length=60)
    created_at = models.DateTimeField(auto_now_add=True)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "code"], name="uniq_project_code_per_org")]
        indexes = [models.Index(fields=["organization", "active"])]

    def __str__(self):
        return f"{self.organization}: {self.name}"

class ProjectGrant(models.Model):
    class Role(models.TextChoices):
        VIEWER = "viewer", "Visualização"
        CONTRIBUTOR = "contributor", "Colaboração"
        REVIEWER = "reviewer", "Revisão"
        MANAGER = "manager", "Gestão do projeto"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_grants")
    topic = models.CharField(max_length=80, blank=True, help_text="Vazio concede o escopo geral do projeto.")
    role = models.CharField(max_length=20, choices=Role.choices)
    starts_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_project_grants")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(expires_at__gt=models.F("starts_at")), name="grant_expiry_after_start"),
            models.UniqueConstraint(fields=["project", "user", "topic", "starts_at"], name="uniq_project_grant_window"),
        ]
        indexes = [models.Index(fields=["project", "user", "starts_at", "expires_at"]) ]

    def clean(self):
        if self.project_id and self.user_id:
            membership = self.user.project_grants.filter(project__organization_id=self.project.organization_id).exists()
            # Organization membership is deliberately not inferred from an unrelated project grant.
            if not membership and self.project.organization_id is None:
                raise ValidationError("Projeto sem organização válida.")
        if self.expires_at and self.starts_at and self.expires_at <= self.starts_at:
            raise ValidationError({"expires_at": "A expiração deve ser posterior ao início."})

    def is_active_at(self, instant=None):
        instant = instant or timezone.now()
        return self.revoked_at is None and self.starts_at <= instant < self.expires_at
