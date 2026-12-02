"""Fixtures for the Story 23 notification tests.

Reuses the ticket suite's builders so an inspection, its tickets and
evidence look exactly like the ones the ticket tests work with.
"""

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.inspections.models import Inspection, InspectionResult
from apps.stores.models import Store
from apps.tickets.models import Evidence
from apps.tickets.tests.helpers import (
    make_checklist_items,
    make_image,
    make_inspection,
)


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def inspector(db):
    return User.objects.create_user(
        email="inspector@example.com",
        password="pw-does-not-matter",
        role=User.Role.INSPECTOR,
    )


@pytest.fixture
def owner(db):
    return User.objects.create_user(
        email="owner@example.com",
        password="pw-does-not-matter",
        role=User.Role.OWNER,
    )


@pytest.fixture
def other_owner(db):
    return User.objects.create_user(
        email="other.owner@example.com",
        password="pw-does-not-matter",
        role=User.Role.OWNER,
    )


@pytest.fixture
def items(db):
    """Four active checklist items, TS-01 to TS-04."""
    return make_checklist_items()


@pytest.fixture
def store(owner):
    return Store.objects.create(name="Corner Market", address="1 Main St", owner=owner)


@pytest.fixture
def scheduled_inspection(store, items):
    return Inspection.objects.create(store=store, scheduled_for=timezone.now())


@pytest.fixture
def pending_evidence(store, items, inspector, owner):
    """Pending evidence against the one ticket of a recorded inspection."""
    fail, ok = InspectionResult.Outcome.FAIL, InspectionResult.Outcome.PASS
    inspection = make_inspection(store, items, [fail, ok, ok, ok], inspector=inspector)
    return Evidence.objects.create(
        ticket=inspection.tickets.get(),
        submitted_by=owner,
        photo=make_image("fix.png"),
        note="Thermometer recalibrated.",
    )


@pytest.fixture
def logged_in_inspector(client, inspector):
    client.force_login(inspector)
    return client


@pytest.fixture
def logged_in_owner(client, owner):
    client.force_login(owner)
    return client
