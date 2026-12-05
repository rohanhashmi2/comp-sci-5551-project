"""Property-based fuzzing — finds inputs that crash or silently
misbehave, not AC coverage.

Separate from the ``test_ac<NN>_<MM>_*`` suite on purpose. Each test
asserts a crash-free invariant and lets Hypothesis search for a
counterexample. ``max_examples`` is capped at 200 per test so the suite
stays fast.
"""

import io
from datetime import date, datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from apps.common.templatetags.deadlines import days_remaining, waiting_since
from apps.inspections import transitions
from apps.inspections.forms import InspectionResultForm
from apps.inspections.models import Inspection, InspectionResult
from apps.tickets.forms import TicketReportForm
from apps.tickets.models import Ticket

FUZZ_SETTINGS = settings(max_examples=200)


# ---------- 1. transitions.apply ----------


@FUZZ_SETTINGS
@given(status=st.text(), event=st.text())
def test_transitions_apply_never_silent_never_keyerror(status, event):
    """Either the pair is in the table and lands in the mapped state,
    or InvalidTransition is raised. Never KeyError, never a silent
    no-op, never a status not in Inspection.Status.
    """
    inspection = Inspection(status=status)
    try:
        transitions.apply(inspection, event)
    except transitions.InvalidTransition:
        return
    # Reached only if apply() returned without raising.
    assert (status, event) in transitions._TRANSITIONS, (
        "apply() returned but the (status, event) pair is not in "
        "_TRANSITIONS — silent no-op would be a bug."
    )
    assert inspection.status == transitions._TRANSITIONS[(status, event)]
    assert inspection.status in Inspection.Status.values


# ---------- 2. Ticket.is_overdue ----------


@FUZZ_SETTINGS
@given(
    deadline=st.one_of(st.dates(), st.none()),
    status=st.sampled_from(list(Ticket.Status.values)),
)
def test_ticket_is_overdue_returns_bool(deadline, status):
    """is_overdue must return a bool for every (status, deadline) pair,
    including None deadlines which the model allows
    (InspectionResult.deadline is null=True).
    """
    result = InspectionResult()
    result.deadline = deadline
    ticket = Ticket(status=status)
    ticket.inspection_result = result
    val = ticket.is_overdue
    assert isinstance(val, bool), (
        f"is_overdue returned {type(val).__name__}: {val!r} "
        f"for status={status!r}, deadline={deadline!r}"
    )


# ---------- 3. Template filters ----------


_filter_inputs = st.one_of(
    st.dates(),
    st.datetimes(),
    st.datetimes(timezones=st.just(timezone.get_current_timezone())),
    st.none(),
    st.text(max_size=64),
    st.integers(),
)


@FUZZ_SETTINGS
@given(v=_filter_inputs)
def test_days_remaining_never_raises(v):
    """A template filter must never raise — it would 500 the page."""
    try:
        days_remaining(v)
    except Exception as exc:
        pytest.fail(
            f"days_remaining({v!r}) raised {type(exc).__name__}: {exc}"
        )


@FUZZ_SETTINGS
@given(v=_filter_inputs)
def test_waiting_since_never_raises(v):
    try:
        waiting_since(v)
    except Exception as exc:
        pytest.fail(
            f"waiting_since({v!r}) raised {type(exc).__name__}: {exc}"
        )


# ---------- 4. InspectionResultForm.clean ----------


def _fresh_png():
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buf, format="PNG")
    return SimpleUploadedFile("t.png", buf.getvalue(), content_type="image/png")


_outcome_strategy = st.one_of(
    st.sampled_from(list(InspectionResult.Outcome.values)),
    st.text(max_size=16),
)
_severity_strategy = st.one_of(
    st.just(""),
    st.sampled_from(list(InspectionResult.Severity.values)),
    st.text(max_size=16),
)
_date_strategy = st.one_of(
    st.dates(min_value=date(1900, 1, 1), max_value=date(9999, 12, 31)),
    st.none(),
)


@pytest.mark.django_db
@FUZZ_SETTINGS
@given(
    outcome=_outcome_strategy,
    severity=_severity_strategy,
    corrected_on_site=st.booleans(),
    comment=st.text(max_size=5000),
    deadline=_date_strategy,
)
def test_inspection_result_form_clean_never_raises(
    outcome, severity, corrected_on_site, comment, deadline
):
    """The form either validates or reports errors. Never raises.
    When it validates a FAIL row that is NOT corrected_on_site, the
    deadline must be populated (supplied or severity-derived).
    """
    data = {
        "outcome": outcome,
        "severity": severity,
        "corrected_on_site": "on" if corrected_on_site else "",
        "comment": comment,
    }
    if deadline is not None:
        data["deadline"] = deadline.strftime("%Y-%m-%d")
    form = InspectionResultForm(data, files={"photo": _fresh_png()})
    try:
        is_valid = form.is_valid()
    except Exception as exc:
        pytest.fail(
            f"InspectionResultForm.is_valid() raised "
            f"{type(exc).__name__}: {exc}"
        )
    if is_valid:
        cleaned = form.cleaned_data
        if (
            cleaned.get("outcome") == InspectionResult.Outcome.FAIL
            and not cleaned.get("corrected_on_site")
        ):
            assert cleaned.get("deadline") is not None, (
                "Valid FAIL row saved with no deadline and "
                "corrected_on_site False — US-19 contract violated."
            )


# ---------- 5. TicketReportForm.clean ----------


@FUZZ_SETTINGS
@given(start=_date_strategy, end=_date_strategy)
def test_ticket_report_form_clean_never_raises(start, end):
    """Date-range form either validates or reports an error. Never
    raises — reversed or extreme ranges included."""
    data = {}
    if start is not None:
        data["start"] = start.strftime("%Y-%m-%d")
    if end is not None:
        data["end"] = end.strftime("%Y-%m-%d")
    form = TicketReportForm(data)
    try:
        form.is_valid()
    except Exception as exc:
        pytest.fail(
            f"TicketReportForm.is_valid() raised "
            f"{type(exc).__name__}: {exc}"
        )
