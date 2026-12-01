from django.db import models


class InspectionManager(models.Manager):
    def visible_to(self, user):
        """Return the inspections a given user is permitted to see.

        Inspector  → every inspection.
        Owner      → inspections for stores this user owns.
        Anonymous / unknown role → no inspections.

        Mirrors ``StoreManager.visible_to`` — role compared as a string
        literal to avoid importing from ``apps.accounts.models``.
        """
        if not user.is_authenticated:
            return self.none()
        if user.role == "INSPECTOR":
            return self.all()
        if user.role == "OWNER":
            return self.filter(store__owner=user)
        return self.none()


class Inspection(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        COMPLETED = "COMPLETED", "Completed"
        RE_INSPECTION_SCHEDULED = "RE_INSPECTION_SCHEDULED", "Re-inspection scheduled"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.PROTECT,
        related_name="inspections",
    )
    scheduled_for = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.SCHEDULED,
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Story 15: a re-inspection is a new row linked to the visit it follows up.
    previous_inspection = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="follow_ups",
    )

    objects = InspectionManager()

    class Meta:
        ordering = ["scheduled_for"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "SCHEDULED",
                        "IN_PROGRESS",
                        "COMPLETED",
                        "RE_INSPECTION_SCHEDULED",
                    ]
                ),
                name="inspection_status_valid",
            ),
        ]

    def __str__(self):
        return f"{self.store} — {self.scheduled_for:%Y-%m-%d %H:%M}"


class ChecklistItem(models.Model):
    code = models.CharField(max_length=16, unique=True)
    title = models.CharField(max_length=200)
    description = models.TextField()
    is_active = models.BooleanField(default=True)
    ordering = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordering", "code"]

    def __str__(self):
        return f"{self.code} — {self.title}"


class InspectionResultManager(models.Manager):
    def visible_to(self, user):
        if not user.is_authenticated:
            return self.none()
        if user.role == "INSPECTOR":
            return self.all()
        if user.role == "OWNER":
            return self.filter(inspection__store__owner=user)
        return self.none()


class InspectionResult(models.Model):
    class Outcome(models.TextChoices):
        PASS = "PASS", "Pass"
        FAIL = "FAIL", "Fail"
        NOT_APPLICABLE = "NOT_APPLICABLE", "Not applicable"

    class Severity(models.TextChoices):
        CRITICAL = "CRITICAL", "Critical"
        NON_CRITICAL = "NON_CRITICAL", "Non-critical"

    inspection = models.ForeignKey(
        Inspection,
        on_delete=models.CASCADE,
        related_name="results",
    )
    checklist_item = models.ForeignKey(
        ChecklistItem,
        on_delete=models.PROTECT,
        related_name="+",
    )
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    comment = models.TextField(blank=True)
    photo = models.ImageField(null=True, blank=True, upload_to="results/%Y/%m/")
    created_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateField(null=True, blank=True)
    severity = models.CharField(max_length=16, choices=Severity.choices, blank=True)
    corrected_on_site = models.BooleanField(default=False)

    objects = InspectionResultManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["inspection", "checklist_item"],
                name="one_result_per_item_per_inspection",
            ),
            models.CheckConstraint(
                condition=models.Q(outcome__in=["PASS", "FAIL", "NOT_APPLICABLE"]),
                name="result_outcome_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(severity__in=["", "CRITICAL", "NON_CRITICAL"]),
                name="result_severity_valid",
            ),
        ]

    def __str__(self):
        return f"{self.checklist_item.code}: {self.get_outcome_display()}"


# Severity-to-deadline-days map for US-19. Read from
# InspectionResultForm.clean() when a FAIL row has a severity but no
# deadline supplied. Kept here, immediately alongside the Severity
# choices it keys on, so the two move together.
DEADLINE_DAYS_BY_SEVERITY = {
    InspectionResult.Severity.CRITICAL: 3,
    InspectionResult.Severity.NON_CRITICAL: 14,
}
