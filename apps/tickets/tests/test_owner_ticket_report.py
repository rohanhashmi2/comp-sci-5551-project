"""Story 21 — Store Owner ticket report."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.stores.models import Store
from apps.tickets.models import Ticket

from .conftest import FAIL, PASS
from .helpers import make_inspection

REPORT_URL = reverse("tickets:owner_report")


@pytest.fixture
def owner_store_tickets(owner, inspector, items):
    """
    Owner has one store with three tickets, one resolved.
    """

    store = Store.objects.create(
        name="Corner Market",
        address="1 Main St",
        owner=owner,
    )

    tickets = list(
        make_inspection(
            store,
            items,
            [FAIL, FAIL, FAIL, PASS],
            inspector=inspector,
        ).tickets.order_by("pk")
    )

    Ticket.objects.filter(pk=tickets[0].pk).update(
        status=Ticket.Status.RESOLVED
    )

    return tickets


def _raised_days_ago(ticket, days):
    Ticket.objects.filter(pk=ticket.pk).update(
        created_at=timezone.now() - timedelta(days=days)
    )


@pytest.mark.django_db
def test_ac21_01_owner_can_generate_ticket_report(
    logged_in_owner,
    owner_store_tickets,
):
    """
    AC 21.1 — Generate ticket report

    Given a store owner is logged in

    When selecting the ticket report button

    Then I am presented with a report showing ticket data
    """

    response = logged_in_owner.get(REPORT_URL)

    assert response.status_code == 200

    report = response.context["report"]

    assert report is not None
    assert report.summary.raised == 3
    assert report.summary.resolved == 1

    content = response.content.decode()

    assert "Corner Market" in content
    assert "Ticket" in content


@pytest.mark.django_db
def test_ac21_02_report_respects_date_range(
    logged_in_owner,
    owner_store_tickets,
):
    """
    AC 21.2 — Date Range Filtering

    Given a store owner is viewing their report

    When a start date and/or end date is entered

    Then the generated report should only return data
    for selected range
    """

    _raised_days_ago(owner_store_tickets[0], 45)

    for ticket in owner_store_tickets[1:]:
        _raised_days_ago(ticket, 5)

    today = timezone.localdate()

    response = logged_in_owner.get(
        REPORT_URL,
        {
            "start": (today - timedelta(days=30)).isoformat(),
            "end": today.isoformat(),
        },
    )

    assert response.status_code == 200

    report = response.context["report"]

    assert report.summary.raised == 2
    assert report.summary.resolved == 0


@pytest.mark.django_db
def test_ac21_03_report_returns_zero_ticket_information_when_no_tickets(
    logged_in_owner,
    owner,
):
    """
    AC 21.3 — No tickets

    Given no tickets are assigned to an owner's store

    When a store owner generates a report

    Then the report is returned with zero ticket information
    """

    Store.objects.create(
        name="Corner Market",
        address="1 Main St",
        owner=owner,
    )

    response = logged_in_owner.get(REPORT_URL)

    assert response.status_code == 200

    report = response.context["report"]

    assert report.summary.raised == 0
    assert report.summary.resolved == 0
    assert report.summary.open_count == 0
    assert report.summary.overdue == 0

    assert report.stores == []

@pytest.mark.django_db
def test_ac21_04_inspector_cannot_open_owner_ticket_report(
    logged_in_inspector,
):
    """
    AC 21.4 — Inspector cannot access owner ticket report

    Given an inspector is logged in

    When the inspector requests the owner ticket report

    Then access is denied and the inspector is redirected
    """

    response = logged_in_inspector.get(
        reverse("tickets:owner_report")
    )

    assert response.status_code == 302
    assert response.url == reverse("home")
