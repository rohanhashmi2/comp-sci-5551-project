"""Story 20 — inspector ticket report.

Compares tickets raised against tickets resolved, store by store, for
an optional period. The period selects tickets by the date they were
raised (``Ticket.created_at``); each selected ticket is then counted by
its current status. There is no ``resolved_at`` field, so "resolved"
means "raised in the period and resolved by now".
"""

from dataclasses import dataclass

from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.inspections.models import InspectionResult

from .models import Ticket

# A ticket counts as resolved once accepted evidence closes it out.
RESOLVED_STATUSES = (Ticket.Status.RESOLVED, Ticket.Status.CLOSED)

CSV_HEADER = (
    "Store",
    "Raised",
    "Resolved",
    "Still open",
    "Overdue",
    "Resolution rate (%)",
)


@dataclass(frozen=True)
class ReportRow:
    store_name: str
    raised: int
    resolved: int
    overdue: int

    @property
    def still_open(self):
        return self.raised - self.resolved

    @property
    def resolution_rate(self):
        """Whole percent, rounded half up; ``None`` when nothing was raised."""
        if not self.raised:
            return None
        return (200 * self.resolved + self.raised) // (2 * self.raised)

    def as_csv(self):
        rate = "" if self.resolution_rate is None else self.resolution_rate
        return (
            self.store_name,
            self.raised,
            self.resolved,
            self.still_open,
            self.overdue,
            rate,
        )


@dataclass(frozen=True)
class TicketReport:
    rows: list
    totals: ReportRow

    def csv_rows(self):
        yield CSV_HEADER
        for row in self.rows:
            yield row.as_csv()
        yield self.totals.as_csv()


def build_ticket_report(user, start=None, end=None):
    """Aggregate the tickets ``user`` may see into one row per store.

    One grouped query: ``values()`` before ``annotate()`` makes Postgres
    GROUP BY the store, and each ``Count(filter=...)`` becomes a
    ``COUNT(...) FILTER (WHERE ...)`` column. Stores with no ticket in
    the period are left out.
    """
    tickets = Ticket.objects.visible_to(user)
    if start is not None:
        tickets = tickets.filter(created_at__date__gte=start)
    if end is not None:
        tickets = tickets.filter(created_at__date__lte=end)

    per_store = (
        tickets.values("store_id", "store__name")
        .annotate(
            raised=Count("pk"),
            resolved=Count("pk", filter=Q(status__in=RESOLVED_STATUSES)),
            overdue=Count(
                "pk",
                filter=Q(
                    status=Ticket.Status.OPEN,
                    inspection_result__deadline__lt=timezone.localdate(),
                ),
            ),
        )
        .order_by("store__name", "store_id")
    )
    rows = [
        ReportRow(
            store_name=entry["store__name"],
            raised=entry["raised"],
            resolved=entry["resolved"],
            overdue=entry["overdue"],
        )
        for entry in per_store
    ]
    totals = ReportRow(
        store_name="Total",
        raised=sum(row.raised for row in rows),
        resolved=sum(row.resolved for row in rows),
        overdue=sum(row.overdue for row in rows),
    )
    return TicketReport(rows=rows, totals=totals)


# Story 21 Code Below

@dataclass(frozen=True)
class OwnerSummary:
    raised: int
    resolved: int
    open_count: int
    overdue: int
    critical: int
    non_critical: int

    @property
    def resolution_rate(self):
        if not self.raised:
            return 0
        return round((self.resolved / self.raised) * 100)


@dataclass(frozen=True)
class StoreRow:
    store_name: str
    raised: int
    resolved: int
    open_count: int
    overdue: int

    @property
    def resolution_rate(self):
        if not self.raised:
            return 0
        return round((self.resolved / self.raised) * 100)


@dataclass(frozen=True)
class TrendRow:
    month: str
    raised: int
    resolved: int


@dataclass(frozen=True)
class SeverityRow:
    month: str
    critical: int
    non_critical: int


@dataclass(frozen=True)
class OwnerTicketReport:
    summary: OwnerSummary
    stores: list
    trends: list
    severity_trends: list

def build_owner_ticket_report(user, start=None, end=None):
    tickets = Ticket.objects.visible_to(user)

    if start:
        tickets = tickets.filter(created_at__date__gte=start)

    if end:
        tickets = tickets.filter(created_at__date__lte=end)

    summary = OwnerSummary(
        raised=tickets.count(),

        resolved=tickets.filter(
            status__in=RESOLVED_STATUSES
        ).count(),

        open_count=tickets.exclude(
            status__in=RESOLVED_STATUSES
        ).count(),

        overdue=tickets.filter(
            status=Ticket.Status.OPEN,
            inspection_result__deadline__lt=timezone.localdate(),
        ).count(),

        critical=tickets.filter(
            inspection_result__severity=
            InspectionResult.Severity.CRITICAL
        ).count(),

        non_critical=tickets.filter(
            inspection_result__severity=
            InspectionResult.Severity.NON_CRITICAL
        ).count(),
    )

    store_rows = [
        StoreRow(
            store_name=row["store__name"],
            raised=row["raised"],
            resolved=row["resolved"],
            open_count=row["open_count"],
            overdue=row["overdue"],
        )
        for row in (
            tickets.values("store__name")
            .annotate(
                raised=Count("id"),

                resolved=Count(
                    "id",
                    filter=Q(
                        status__in=RESOLVED_STATUSES
                    ),
                ),

                open_count=Count(
                    "id",
                    filter=~Q(
                        status__in=RESOLVED_STATUSES
                    ),
                ),

                overdue=Count(
                    "id",
                    filter=Q(
                        status=Ticket.Status.OPEN,
                        inspection_result__deadline__lt=timezone.localdate(),
                    ),
                ),
            )
            .order_by("store__name")
        )
    ]

    trend_rows = [
        TrendRow(
            month=row["month"].strftime("%Y-%m"),
            raised=row["raised"],
            resolved=row["resolved"],
        )
        for row in (
            tickets.annotate(
                month=TruncMonth("created_at")
            )
            .values("month")
            .annotate(
                raised=Count("id"),

                resolved=Count(
                    "id",
                    filter=Q(
                        status__in=RESOLVED_STATUSES
                    ),
                ),
            )
            .order_by("month")
        )
    ]

    severity_rows = [
        SeverityRow(
            month=row["month"].strftime("%Y-%m"),
            critical=row["critical"],
            non_critical=row["non_critical"],
        )
        for row in (
            tickets.annotate(
                month=TruncMonth("created_at")
            )
            .values("month")
            .annotate(
                critical=Count(
                    "id",
                    filter=Q(
                        inspection_result__severity=
                        InspectionResult.Severity.CRITICAL
                    ),
                ),
                non_critical=Count(
                    "id",
                    filter=Q(
                        inspection_result__severity=
                        InspectionResult.Severity.NON_CRITICAL
                    ),
                ),
            )
            .order_by("month")
        )
    ]

    return OwnerTicketReport(
        summary=summary,
        stores=store_rows,
        trends=trend_rows,
        severity_trends=severity_rows,
    )
