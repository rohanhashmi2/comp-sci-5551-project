"""Story 23 — Email notifications (simulated)."""

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.notifications.models import Notification
from apps.tickets.models import Evidence, Ticket
from apps.tickets.tests.helpers import make_image
from config import settings as project_settings

INBOX_URL = reverse("notifications:inbox")


def _conduct_data(outcomes, corrected_on_site=False):
    """POST data for the conduct formset, one row per checklist item."""
    deadline = timezone.localdate() + timedelta(days=14)
    data = {
        "form-TOTAL_FORMS": str(len(outcomes)),
        "form-INITIAL_FORMS": "0",
        "form-MIN_NUM_FORMS": "0",
        "form-MAX_NUM_FORMS": str(len(outcomes)),
    }
    for i, outcome in enumerate(outcomes):
        data[f"form-{i}-id"] = ""
        data[f"form-{i}-outcome"] = outcome
        if outcome == "FAIL":
            data[f"form-{i}-comment"] = f"Item {i + 1} not met."
            data[f"form-{i}-photo"] = make_image(f"item-{i + 1}.png")
            data[f"form-{i}-deadline"] = deadline.isoformat()
            data[f"form-{i}-severity"] = "CRITICAL"
            if corrected_on_site:
                data[f"form-{i}-corrected_on_site"] = "on"
    return data


def _conduct(client, inspection, outcomes, **kwargs):
    return client.post(
        reverse("inspections:conduct", args=[inspection.pk]),
        data=_conduct_data(outcomes, **kwargs),
    )


def _review(client, evidence, decision, comment=""):
    prefix = f"review-{evidence.pk}"
    return client.post(
        reverse("tickets:evidence_review", args=[evidence.pk]),
        data={
            f"{prefix}-review_status": decision,
            f"{prefix}-reviewer_comment": comment,
        },
    )


@pytest.mark.django_db
def test_ac23_01_email_sent_when_tickets_issued(
    logged_in_inspector, scheduled_inspection, owner, items, mailoutbox
):
    """
    AC 23.1 — An email is sent when tickets are issued

    Given a store owner's store has a scheduled inspection
    When the inspector saves the checklist with two failed items that were
      not corrected on site
    Then one email is addressed to the store owner, its subject names the
      store, and its body lists both tickets with their checklist item,
      deadline and a link to each ticket
    """
    response = _conduct(
        logged_in_inspector, scheduled_inspection, ["FAIL", "PASS", "FAIL", "PASS"]
    )

    assert response.status_code == 302
    tickets = list(Ticket.objects.order_by("pk"))
    assert len(tickets) == 2
    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == [owner.email]
    assert email.subject == "2 tickets issued for Corner Market"
    deadline = (timezone.localdate() + timedelta(days=14)).isoformat()
    for ticket, item in zip(tickets, [items[0], items[2]]):
        assert f"Ticket #{ticket.pk}: {item.code} {item.title}" in email.body
        assert reverse("tickets:detail", args=[ticket.pk]) in email.body
    assert email.body.count(f"Correct by: {deadline}") == 2

    notification = Notification.objects.get()
    assert notification.recipient == owner
    assert notification.kind == Notification.Kind.TICKETS_ISSUED
    assert notification.body == email.body


@pytest.mark.django_db
def test_ac23_02_no_email_when_no_ticket_issued(
    logged_in_inspector, scheduled_inspection, mailoutbox
):
    """
    AC 23.2 — No email is sent when an inspection issues no ticket

    Given a store owner's store has a scheduled inspection
    When the inspector saves the checklist with every item marked pass or
      not applicable
    Then no ticket is issued and no email is sent
    """
    response = _conduct(
        logged_in_inspector,
        scheduled_inspection,
        ["PASS", "NOT_APPLICABLE", "PASS", "PASS"],
    )

    assert response.status_code == 302
    assert Ticket.objects.count() == 0
    assert mailoutbox == []
    assert Notification.objects.count() == 0


@pytest.mark.django_db
def test_ac23_03_email_sent_when_evidence_accepted(
    logged_in_inspector, pending_evidence, owner, mailoutbox
):
    """
    AC 23.3 — An email is sent when evidence is accepted

    Given a store owner has submitted evidence against a violation
    When the inspector accepts that evidence
    Then one email tells the owner the evidence was accepted and the
      violation is resolved, with a link to the ticket
    """
    ticket = pending_evidence.ticket

    response = _review(logged_in_inspector, pending_evidence, "ACCEPTED")

    assert response.status_code == 302
    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == [owner.email]
    assert email.subject == f"Evidence accepted — Ticket #{ticket.pk}, Corner Market"
    assert "Decision: Accepted" in email.body
    assert "The violation is resolved" in email.body
    assert reverse("tickets:detail", args=[ticket.pk]) in email.body
    assert Notification.objects.get().kind == Notification.Kind.EVIDENCE_ACCEPTED


@pytest.mark.django_db
def test_ac23_04_email_sent_when_evidence_rejected_includes_comment(
    logged_in_inspector, pending_evidence, owner, mailoutbox
):
    """
    AC 23.4 — An email is sent when evidence is rejected, with the comment

    Given a store owner has submitted evidence against a violation
    When the inspector rejects that evidence with a comment
    Then one email tells the owner the evidence was rejected, includes the
      inspector's comment, and states the ticket remains open
    """
    comment = "Photo does not show the thermometer reading."

    _review(logged_in_inspector, pending_evidence, "REJECTED", comment)

    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == [owner.email]
    assert email.subject.startswith("Evidence rejected — Ticket #")
    assert "Decision: Rejected" in email.body
    assert f"Inspector's comment: {comment}" in email.body
    assert "The ticket remains open." in email.body
    assert Notification.objects.get().kind == Notification.Kind.EVIDENCE_REJECTED


@pytest.mark.django_db
def test_ac23_05_no_email_when_review_not_recorded(
    logged_in_inspector, pending_evidence, mailoutbox
):
    """
    AC 23.5 — No email is sent for a review that is not recorded

    Given a store owner has submitted evidence against a violation
    When the inspector rejects that evidence with the comment left empty
    Then the review is not recorded and no email is sent
    """
    response = _review(logged_in_inspector, pending_evidence, "REJECTED", "")

    assert response.status_code == 200
    pending_evidence.refresh_from_db()
    assert pending_evidence.review_status == Evidence.ReviewStatus.PENDING
    assert mailoutbox == []
    assert Notification.objects.count() == 0


@pytest.mark.django_db
def test_ac23_06_owner_inbox_lists_only_own_emails_newest_first(
    logged_in_owner, owner, other_owner
):
    """
    AC 23.6 — The owner reads their emails in the simulated inbox

    Given emails have been sent to the store owner and to another owner
    When the store owner opens their email inbox
    Then only the owner's own emails are listed, newest first, each with
      its subject and body
    """
    now = timezone.now()
    older = Notification.objects.create(
        recipient=owner,
        to_email=owner.email,
        kind=Notification.Kind.TICKETS_ISSUED,
        subject="1 ticket issued for Corner Market",
        body="Older body.",
        sent_at=now - timedelta(days=2),
    )
    newer = Notification.objects.create(
        recipient=owner,
        to_email=owner.email,
        kind=Notification.Kind.EVIDENCE_ACCEPTED,
        subject="Evidence accepted — Ticket #1, Corner Market",
        body="Newer body.",
        sent_at=now,
    )
    Notification.objects.create(
        recipient=other_owner,
        to_email=other_owner.email,
        kind=Notification.Kind.TICKETS_ISSUED,
        subject="3 tickets issued for Riverside Cafe",
        body="Someone else's body.",
    )

    response = logged_in_owner.get(INBOX_URL)

    assert response.status_code == 200
    assert list(response.context["notifications"]) == [newer, older]
    content = response.content.decode()
    assert content.index(newer.subject) < content.index(older.subject)
    assert "Older body." in content and "Newer body." in content
    assert "Riverside Cafe" not in content


@pytest.mark.django_db
def test_ac23_07_emails_are_simulated_not_delivered(
    settings, tmp_path, logged_in_inspector, pending_evidence
):
    """
    AC 23.7 — Emails are simulated and never delivered

    Given the project's own email settings
    When a notification is sent
    Then the email backend is the file-based one, the sender uses the
      reserved .invalid domain, and the message is written to a local file
    """
    assert project_settings.EMAIL_BACKEND == (
        "django.core.mail.backends.filebased.EmailBackend"
    )
    assert project_settings.DEFAULT_FROM_EMAIL.endswith("@inspectiq.invalid>")
    settings.EMAIL_BACKEND = project_settings.EMAIL_BACKEND
    settings.EMAIL_FILE_PATH = tmp_path / "sent_emails"

    _review(logged_in_inspector, pending_evidence, "ACCEPTED")

    files = list((tmp_path / "sent_emails").iterdir())
    assert len(files) == 1
    written = files[0].read_text(encoding="utf-8")
    assert "To: owner@example.com" in written
    assert "Decision: Accepted" in written


# --- Supporting tests (not tied to a single AC) ---


@pytest.mark.django_db
def test_no_email_when_every_failure_corrected_on_site(
    logged_in_inspector, scheduled_inspection, mailoutbox
):
    """A failure corrected on site issues no ticket, so nothing is emailed."""
    _conduct(
        logged_in_inspector,
        scheduled_inspection,
        ["FAIL", "PASS", "PASS", "PASS"],
        corrected_on_site=True,
    )

    assert Ticket.objects.count() == 0
    assert mailoutbox == []


@pytest.mark.django_db
def test_single_ticket_subject_is_singular(
    logged_in_inspector, scheduled_inspection, mailoutbox
):
    """One ticket reads '1 ticket issued', not '1 tickets issued'."""
    _conduct(
        logged_in_inspector, scheduled_inspection, ["FAIL", "PASS", "PASS", "PASS"]
    )

    assert mailoutbox[0].subject == "1 ticket issued for Corner Market"
    assert "found 1 violation." in mailoutbox[0].body


@pytest.mark.django_db
def test_email_body_is_not_html_escaped(
    logged_in_inspector, pending_evidence, mailoutbox
):
    """Plain-text emails keep apostrophes and ampersands as typed."""
    _review(
        logged_in_inspector,
        pending_evidence,
        "REJECTED",
        "Owner's photo & note unclear",
    )

    assert "Owner's photo & note unclear" in mailoutbox[0].body
    assert "&#x27;" not in mailoutbox[0].body
    assert "&amp;" not in mailoutbox[0].body


@pytest.mark.django_db
def test_inspector_cannot_open_owner_inbox(logged_in_inspector):
    """The inbox is for store owners; an inspector is sent home."""
    response = logged_in_inspector.get(INBOX_URL)

    assert response.status_code == 302
    assert response.url == reverse("home")


@pytest.mark.django_db
def test_empty_inbox_shows_message(logged_in_owner):
    """With no emails, the inbox explains when emails will arrive."""
    response = logged_in_owner.get(INBOX_URL)

    assert response.status_code == 200
    assert b"No emails yet." in response.content
    assert b"iq-inbox" not in response.content


@pytest.mark.django_db
def test_notification_kind_check_constraint(owner):
    """The database rejects a notification kind outside the allowed set."""
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.create(
            recipient=owner,
            to_email=owner.email,
            kind="SMS",
            subject="x",
            body="x",
        )
