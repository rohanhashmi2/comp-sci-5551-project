from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    """One simulated email to a store owner (Story 23).

    The row is the owner's inbox copy. The same message is also handed
    to Django's mail API, whose backend never reaches a mail server
    (see ``EMAIL_BACKEND`` in settings), so nothing leaves the system.
    """

    class Kind(models.TextChoices):
        TICKETS_ISSUED = "TICKETS_ISSUED", "Tickets issued"
        EVIDENCE_ACCEPTED = "EVIDENCE_ACCEPTED", "Evidence accepted"
        EVIDENCE_REJECTED = "EVIDENCE_REJECTED", "Evidence rejected"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    # The address as it was when the email was "sent".
    to_email = models.EmailField()
    kind = models.CharField(max_length=32, choices=Kind.choices)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    sent_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-sent_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    kind__in=[
                        "TICKETS_ISSUED",
                        "EVIDENCE_ACCEPTED",
                        "EVIDENCE_REJECTED",
                    ]
                ),
                name="notification_kind_valid",
            ),
        ]

    def __str__(self):
        return f"{self.subject} → {self.to_email}"
