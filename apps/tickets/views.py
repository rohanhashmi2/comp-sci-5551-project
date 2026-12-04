import csv

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import ListView
from django.utils.dateparse import parse_date

from apps.accounts.models import User
from apps.common.mixins import InspectorRequiredMixin, OwnerRequiredMixin
from apps.notifications.services import notify_evidence_reviewed

from .forms import EvidenceForm, EvidenceReviewForm, TicketReportForm
from .models import Evidence, Ticket
from .reports import build_ticket_report
from .reports import build_owner_ticket_report

TEMPLATE_NAME = "tickets/ticket_detail.html"


class OwnerTicketListView(LoginRequiredMixin, ListView):
    """The owner's open tickets, sortable by date received or deadline.

    Story 22: ``?sort=received`` (default) lists the newest ticket first;
    ``?sort=deadline`` lists the earliest deadline first, ties broken by
    the newest ticket.
    """

    model = Ticket
    template_name = "tickets/owner_ticket_list.html"
    context_object_name = "tickets"

    SORT_ORDERS = {
        "received": ("-created_at",),
        "deadline": ("inspection_result__deadline", "-created_at"),
    }

    def get_queryset(self):
        self.sort = self.request.GET.get("sort", "received")
        return (
            Ticket.objects.filter(
                store__owner=self.request.user,
                status=Ticket.Status.OPEN,
            )
            .select_related("store", "inspection_result")
            .order_by(*self.SORT_ORDERS[self.sort])
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["sort"] = self.sort
        return ctx


class OverdueTicketListView(LoginRequiredMixin, InspectorRequiredMixin, ListView):
    """Story 17: open tickets past their correction deadline.

    Most overdue first, so the stores that have been silent longest are
    at the top of the follow-up list.
    """

    model = Ticket
    template_name = "tickets/overdue_ticket_list.html"
    context_object_name = "tickets"

    def get_queryset(self):
        return (
            Ticket.objects.overdue()
            .select_related("store", "inspection_result__checklist_item")
            .order_by("inspection_result__deadline", "pk")
        )


class EvidenceReviewQueueView(LoginRequiredMixin, InspectorRequiredMixin, ListView):
    """Inspector's queue of pending evidence awaiting review.

    Oldest pending first so the queue reads as "what has been sitting
    longest". ``.order_by`` is explicit even though ``Evidence.Meta``
    already orders by ``submitted_at`` — states the view's intent at
    the call site.
    """

    model = Evidence
    template_name = "tickets/evidence_review_queue.html"
    context_object_name = "evidence_list"

    def get_queryset(self):
        return (
            Evidence.objects.visible_to(self.request.user)
            .filter(review_status=Evidence.ReviewStatus.PENDING)
            .select_related(
                "ticket__store",
                "ticket__inspection_result__checklist_item",
            )
            .order_by("submitted_at")
        )


class InspectorTicketReportView(LoginRequiredMixin, InspectorRequiredMixin, View):
    """Story 20: tickets raised against tickets resolved, per store.

    ``?start=`` and ``?end=`` (ISO dates, both optional) limit the report
    to tickets raised in that period; ``?format=csv`` returns the same
    figures as a downloadable CSV file.
    """

    template_name = "tickets/ticket_report.html"

    def get(self, request):
        params = request.GET.copy()
        wants_csv = params.pop("format", [""])[-1] == "csv"
        form = TicketReportForm(params or None)

        report = None
        start = end = None
        if not form.is_bound or form.is_valid():
            if form.is_bound:
                start, end = form.cleaned_data["start"], form.cleaned_data["end"]
            report = build_ticket_report(request.user, start, end)
            if wants_csv:
                return self._csv_response(report, start, end)

        params["format"] = "csv"
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "report": report,
                "start": start,
                "end": end,
                "csv_query": params.urlencode(),
            },
        )

    def _csv_response(self, report, start, end):
        period = f"{start or 'start'}_to_{end or 'today'}"
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="ticket-report_{period}.csv"'
        )
        csv.writer(response).writerows(report.csv_rows())
        return response


def _review_prefix(evidence):
    return f"review-{evidence.pk}"


def _render_ticket(request, ticket, bound_form=None):
    """Render the ticket page for either role.

    Owners get an evidence form while the ticket is open; inspectors get
    a review form under each pending evidence row. ``bound_form`` is a
    submission that failed validation and replaces the blank form it
    stands for, so its errors show where it was filled in.
    """
    evidence_list = list(ticket.evidence.all())
    evidence_form = None
    if request.user.role == User.Role.OWNER and ticket.status == Ticket.Status.OPEN:
        if isinstance(bound_form, EvidenceForm):
            evidence_form = bound_form
        else:
            evidence_form = EvidenceForm()
    if request.user.role == User.Role.INSPECTOR:
        for evidence in evidence_list:
            if evidence.review_status != Evidence.ReviewStatus.PENDING:
                continue
            prefix = _review_prefix(evidence)
            if (
                isinstance(bound_form, EvidenceReviewForm)
                and bound_form.prefix == prefix
            ):
                evidence.review_form = bound_form
            else:
                evidence.review_form = EvidenceReviewForm(prefix=prefix)
    return render(
        request,
        TEMPLATE_NAME,
        {
            "ticket": ticket,
            "result": ticket.inspection_result,
            "evidence_list": evidence_list,
            "evidence_form": evidence_form,
        },
    )


def _scoped_ticket(request, pk):
    # Scoped through visible_to, so another owner's ticket is a 404.
    return get_object_or_404(
        Ticket.objects.visible_to(request.user).select_related(
            "store__owner", "inspection", "inspection_result__checklist_item"
        ),
        pk=pk,
    )


class TicketDetailView(LoginRequiredMixin, View):
    def get(self, request, pk):
        return _render_ticket(request, _scoped_ticket(request, pk))


class EvidenceCreateView(LoginRequiredMixin, OwnerRequiredMixin, View):
    def post(self, request, pk):
        ticket = _scoped_ticket(request, pk)
        form = EvidenceForm(request.POST, request.FILES)
        if not form.is_valid():
            return _render_ticket(request, ticket, bound_form=form)

        form.instance.ticket = ticket
        form.instance.submitted_by = request.user
        form.save()
        messages.success(request, "Evidence submitted for review.")
        return redirect("tickets:detail", pk=ticket.pk)


class EvidenceReviewView(LoginRequiredMixin, InspectorRequiredMixin, View):
    def post(self, request, pk):
        evidence = get_object_or_404(
            Evidence.objects.visible_to(request.user).select_related(
                "ticket__store__owner",
                "ticket__inspection_result__checklist_item",
            ),
            pk=pk,
        )
        ticket = evidence.ticket
        form = EvidenceReviewForm(
            request.POST, instance=evidence, prefix=_review_prefix(evidence)
        )
        if not form.is_valid():
            return _render_ticket(request, ticket, bound_form=form)

        with transaction.atomic():
            form.instance.reviewed_at = timezone.now()
            form.save()
            if evidence.review_status == Evidence.ReviewStatus.ACCEPTED:
                ticket.status = Ticket.Status.RESOLVED
                ticket.save(update_fields=["status"])
        # US-23: emailed only after the review is committed.
        notify_evidence_reviewed(request, evidence)
        messages.success(
            request, f"Evidence {evidence.get_review_status_display().lower()}."
        )
        return redirect(f"{reverse('tickets:detail', args=[ticket.pk])}#evidence")

# Story 21 Code below
class OwnerTicketReportView(LoginRequiredMixin, OwnerRequiredMixin, View):
 
    template_name = "tickets/owner_report.html"

    def get(self, request):
        form = TicketReportForm(request.GET or None)

        report = None
        start = end = None

        if not form.is_bound or form.is_valid():
            if form.is_bound:
                start = form.cleaned_data["start"]
                end = form.cleaned_data["end"]

            report = build_owner_ticket_report(
                request.user,
                start,
                end,
            )

        return render(
            request,
            self.template_name,
            {
                "form": form,
                "report": report,
                "start": start,
                "end": end,
            },
        )