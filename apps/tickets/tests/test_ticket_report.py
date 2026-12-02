"""Story 20 — Inspector ticket report."""

import csv
import io
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.inspections.models import InspectionResult
from apps.stores.models import Store
from apps.tickets.models import Ticket
from apps.tickets.reports import ReportRow

from .conftest import FAIL, PASS
from .helpers import make_inspection

REPORT_URL = reverse("tickets:report")


@pytest.fixture
def two_store_tickets(owner, other_owner, inspector, items):
    """Corner Market: three tickets, two resolved. Riverside Cafe: one open."""
    corner = Store.objects.create(
        name="Corner Market", address="1 Main St", owner=owner
    )
    riverside = Store.objects.create(
        name="Riverside Cafe", address="42 River Rd", owner=other_owner
    )
    corner_tickets = list(
        make_inspection(
            corner, items, [FAIL, FAIL, FAIL, PASS], inspector=inspector
        ).tickets.order_by("pk")
    )
    make_inspection(riverside, items, [FAIL, PASS, PASS, PASS], inspector=inspector)
    Ticket.objects.filter(pk__in=[t.pk for t in corner_tickets[:2]]).update(
        status=Ticket.Status.RESOLVED
    )
    return corner_tickets


def _raised_days_ago(ticket, days):
    Ticket.objects.filter(pk=ticket.pk).update(
        created_at=timezone.now() - timedelta(days=days)
    )


def _figures(row):
    return (
        row.store_name,
        row.raised,
        row.resolved,
        row.still_open,
        row.resolution_rate,
    )


@pytest.mark.django_db
def test_ac20_01_report_compares_raised_and_resolved_per_store(
    logged_in_inspector, two_store_tickets
):
    """
    AC 20.1 — Tickets raised and resolved are compared per store

    Given an inspector is logged in, one store has three tickets of which
      two are resolved, and another store has one open ticket
    When the inspector opens the ticket report
    Then each store is listed with its tickets raised, tickets resolved,
      tickets still open and resolution rate
    """
    response = logged_in_inspector.get(REPORT_URL)

    assert response.status_code == 200
    rows = response.context["report"].rows
    assert [_figures(row) for row in rows] == [
        ("Corner Market", 3, 2, 1, 67),
        ("Riverside Cafe", 1, 0, 1, 0),
    ]
    content = response.content.decode()
    assert "Corner Market" in content and "Riverside Cafe" in content
    assert "67%" in content


@pytest.mark.django_db
def test_ac20_02_totals_row_sums_every_store(logged_in_inspector, two_store_tickets):
    """
    AC 20.2 — A totals row sums every store

    Given the tickets of AC 20.1
    When the inspector opens the ticket report
    Then a totals row shows 4 raised, 2 resolved, 2 still open and a
      resolution rate of 50%
    """
    response = logged_in_inspector.get(REPORT_URL)

    totals = response.context["report"].totals
    assert _figures(totals) == ("Total", 4, 2, 2, 50)
    assert "50%" in response.content.decode()


@pytest.mark.django_db
def test_ac20_03_report_limited_to_period(logged_in_inspector, two_store_tickets):
    """
    AC 20.3 — The report counts only tickets raised in the chosen period

    Given one ticket was raised 40 days ago and the others 5 days ago
    When the inspector generates the report for the last 30 days
    Then the ticket raised 40 days ago is not counted
    """
    for ticket in Ticket.objects.all():
        _raised_days_ago(ticket, 5)
    _raised_days_ago(two_store_tickets[0], 40)  # a resolved Corner Market ticket
    today = timezone.localdate()

    response = logged_in_inspector.get(
        REPORT_URL,
        {"start": (today - timedelta(days=30)).isoformat(), "end": today.isoformat()},
    )

    rows = response.context["report"].rows
    assert [_figures(row) for row in rows] == [
        ("Corner Market", 2, 1, 1, 50),
        ("Riverside Cafe", 1, 0, 1, 0),
    ]
    assert response.context["report"].totals.raised == 3


@pytest.mark.django_db
def test_ac20_04_start_after_end_rejected(logged_in_inspector, two_store_tickets):
    """
    AC 20.4 — A period whose start is after its end is rejected

    Given an inspector is logged in
    When the inspector generates the report with the start date after the
      end date
    Then no report is produced and an error message states the start date
      must be on or before the end date
    """
    today = timezone.localdate()

    response = logged_in_inspector.get(
        REPORT_URL,
        {"start": today.isoformat(), "end": (today - timedelta(days=7)).isoformat()},
    )

    assert response.status_code == 200
    assert response.context["report"] is None
    form = response.context["form"]
    assert form.has_error("__all__", code="start_after_end")
    assert b"The start date must be on or before the end date." in response.content
    assert b"iq-report__totals" not in response.content


@pytest.mark.django_db
def test_ac20_05_empty_period(logged_in_inspector, two_store_tickets):
    """
    AC 20.5 — A period with no tickets

    Given every ticket was raised more than 30 days ago
    When the inspector generates the report for the last 30 days
    Then the system displays a message stating no tickets were raised in
      this period and shows no report table
    """
    for ticket in Ticket.objects.all():
        _raised_days_ago(ticket, 45)
    today = timezone.localdate()

    response = logged_in_inspector.get(
        REPORT_URL,
        {"start": (today - timedelta(days=30)).isoformat(), "end": today.isoformat()},
    )

    assert response.status_code == 200
    assert response.context["report"].rows == []
    assert b"No tickets were raised in this period." in response.content
    assert b"iq-report__totals" not in response.content
    assert b"Download CSV" not in response.content


@pytest.mark.django_db
def test_ac20_06_report_downloads_as_csv(logged_in_inspector, two_store_tickets):
    """
    AC 20.6 — The report can be downloaded as a CSV file

    Given the tickets of AC 20.1
    When the inspector downloads the report as CSV
    Then a CSV attachment is returned with a header row, one row per store
      and a totals row carrying the same figures as the page
    """
    page = logged_in_inspector.get(REPORT_URL)
    assert "format=csv" in page.context["csv_query"]

    response = logged_in_inspector.get(REPORT_URL, {"format": "csv"})

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert response["Content-Disposition"].startswith("attachment;")
    rows = list(csv.reader(io.StringIO(response.content.decode())))
    assert rows == [
        ["Store", "Raised", "Resolved", "Still open", "Overdue", "Resolution rate (%)"],
        ["Corner Market", "3", "2", "1", "0", "67"],
        ["Riverside Cafe", "1", "0", "1", "0", "0"],
        ["Total", "4", "2", "2", "0", "50"],
    ]


@pytest.mark.django_db
def test_ac20_07_owner_cannot_open_report(logged_in_owner, two_store_tickets):
    """
    AC 20.7 — A store owner cannot open the ticket report

    Given a store owner is logged in
    When the store owner requests the ticket report, as a page or as CSV
    Then the system denies access and redirects to the home page
    """
    for params in ({}, {"format": "csv"}):
        response = logged_in_owner.get(REPORT_URL, params)

        assert response.status_code == 302
        assert response.url == reverse("home")


# --- Supporting tests (not tied to a single AC) ---


@pytest.mark.django_db
def test_report_counts_open_tickets_past_deadline_as_overdue(
    logged_in_inspector, two_store_tickets
):
    """Overdue counts only OPEN tickets whose deadline is before today."""
    open_ticket = two_store_tickets[2]
    resolved_ticket = two_store_tickets[0]
    yesterday = timezone.localdate() - timedelta(days=1)
    InspectionResult.objects.filter(
        pk__in=[open_ticket.inspection_result_id, resolved_ticket.inspection_result_id]
    ).update(deadline=yesterday)

    response = logged_in_inspector.get(REPORT_URL)

    corner, riverside = response.context["report"].rows
    assert (corner.overdue, riverside.overdue) == (1, 0)
    assert response.context["report"].totals.overdue == 1


@pytest.mark.django_db
def test_report_counts_closed_tickets_as_resolved(
    logged_in_inspector, two_store_tickets
):
    """A CLOSED ticket counts as resolved, the same as RESOLVED."""
    Ticket.objects.filter(pk=two_store_tickets[2].pk).update(
        status=Ticket.Status.CLOSED
    )

    response = logged_in_inspector.get(REPORT_URL)

    corner = response.context["report"].rows[0]
    assert (corner.raised, corner.resolved, corner.still_open) == (3, 3, 0)


@pytest.mark.django_db
def test_report_with_start_date_only_is_open_ended(
    logged_in_inspector, two_store_tickets
):
    """Leaving the end date empty reports from the start date up to today."""
    _raised_days_ago(two_store_tickets[0], 20)
    start = timezone.localdate() - timedelta(days=10)

    response = logged_in_inspector.get(REPORT_URL, {"start": start.isoformat()})

    assert response.context["report"].totals.raised == 3
    assert f"since {start.isoformat()}" in response.content.decode()


def test_resolution_rate_rounds_half_up_and_is_none_without_tickets():
    """1 of 8 is 12.5% and rounds to 13; a row with no tickets has no rate."""
    assert ReportRow("A", raised=8, resolved=1, overdue=0).resolution_rate == 13
    assert ReportRow("B", raised=3, resolved=1, overdue=0).resolution_rate == 33
    assert ReportRow("C", raised=0, resolved=0, overdue=0).resolution_rate is None


@pytest.mark.django_db
def test_inspector_dashboard_links_to_report(logged_in_inspector):
    """The dashboard and the navigation strip both link to the report."""
    response = logged_in_inspector.get(reverse("accounts:inspector_dashboard"))

    assert response.content.decode().count(f'href="{REPORT_URL}"') == 2
