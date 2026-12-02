"""Story 23 — simulated email notifications to store owners.

Views call these after their database transaction has committed, so an
email is only generated for a change that was actually saved.
"""

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from django.urls import reverse

from .models import Notification


def _send(recipient, kind, subject, template_name, context):
    body = render_to_string(template_name, {"recipient": recipient, **context})
    notification = Notification.objects.create(
        recipient=recipient,
        to_email=recipient.email,
        kind=kind,
        subject=subject,
        body=body,
    )
    # The inbox row above is the record of the email. The backend is a
    # local one, so failing to write its copy must not turn a saved
    # inspection or review into an error page.
    EmailMessage(
        subject=subject,
        body=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[recipient.email],
    ).send(fail_silently=True)
    return notification


def _ticket_url(request, ticket):
    return request.build_absolute_uri(reverse("tickets:detail", args=[ticket.pk]))


def notify_tickets_issued(request, inspection, tickets):
    """Send one email per inspection listing every ticket it issued.

    Returns ``None`` without sending when no ticket was issued.
    """
    if not tickets:
        return None
    store = inspection.store
    count = len(tickets)
    subject = f"{count} ticket{'' if count == 1 else 's'} issued for {store.name}"
    return _send(
        store.owner,
        Notification.Kind.TICKETS_ISSUED,
        subject,
        "notifications/email/tickets_issued.txt",
        {
            "store": store,
            "inspection": inspection,
            "tickets": [
                {"ticket": ticket, "url": _ticket_url(request, ticket)}
                for ticket in tickets
            ],
        },
    )


def notify_evidence_reviewed(request, evidence):
    """Tell the store owner the inspector's decision on their evidence."""
    ticket = evidence.ticket
    accepted = evidence.review_status == evidence.ReviewStatus.ACCEPTED
    decision = "accepted" if accepted else "rejected"
    kind = (
        Notification.Kind.EVIDENCE_ACCEPTED
        if accepted
        else Notification.Kind.EVIDENCE_REJECTED
    )
    subject = f"Evidence {decision} — Ticket #{ticket.pk}, {ticket.store.name}"
    return _send(
        ticket.store.owner,
        kind,
        subject,
        "notifications/email/evidence_reviewed.txt",
        {
            "evidence": evidence,
            "ticket": ticket,
            "accepted": accepted,
            "url": _ticket_url(request, ticket),
        },
    )
