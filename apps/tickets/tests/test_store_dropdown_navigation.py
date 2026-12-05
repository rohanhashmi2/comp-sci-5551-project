"""Story 24 — Store dropdown navigation."""

import pytest
from django.urls import reverse

from apps.stores.models import Store

DASHBOARD_URL = reverse("accounts:inspector_dashboard")


@pytest.mark.django_db
def test_ac24_01_display_store_list(
    logged_in_inspector,
    owner,
):
    """
    AC 24.1 — Display Store List

    Given an inspector is logged in

    When the inspector hovers over the Stores button

    Then a list of all the stores is displayed
    """

    Store.objects.create(
        name="Grocery Store",
        address="123 Main St",
        owner=owner,
    )

    Store.objects.create(
        name="Supermarket",
        address="456 Market St",
        owner=owner,
    )

    response = logged_in_inspector.get(DASHBOARD_URL)

    assert response.status_code == 200

    content = response.content.decode()

    assert "Grocery Store" in content
    assert "Supermarket" in content


@pytest.mark.django_db
def test_ac24_02_store_links_navigate_to_history_page(
    logged_in_inspector,
    owner,
):
    """
    AC 24.2 — Navigate to Store History

    Given an inspector is viewing the store list

    When the inspector selects a store

    Then the system navigates to the selected
    store's ticket history page
    """

    store = Store.objects.create(
        name="Grocery Store",
        address="123 Main St",
        owner=owner,
    )

    response = logged_in_inspector.get(DASHBOARD_URL)

    assert response.status_code == 200

    history_url = reverse(
        "stores:history",
        args=[store.pk],
    )

    content = response.content.decode()

    assert history_url in content

    history_response = logged_in_inspector.get(
        history_url
    )

    assert history_response.status_code == 200


@pytest.mark.django_db
def test_ac24_03_no_stores_available_message(
    logged_in_inspector,
):
    """
    AC 24.3 — No Stores in List

    Given an inspector is logged in and no stores exist

    When the inspector hovers over the Stores button

    Then the system displays a message indicating
    that no stores are available
    """

    Store.objects.all().delete()

    response = logged_in_inspector.get(DASHBOARD_URL)

    assert response.status_code == 200

    assert (
        "No stores available"
        in response.content.decode()
    )

@pytest.mark.django_db
def test_ac24_04_owner_does_not_see_stores_dropdown(
    logged_in_owner,
    owner,
):
    """
    AC 24.4 — Store owners do not see Stores dropdown

    Given a store owner is logged in

    When the owner views the navigation bar

    Then the Stores navigation item is not displayed
    """

    Store.objects.create(
        name="Grocery Store",
        address="123 Main St",
        owner=owner,
    )

    response = logged_in_owner.get(
        reverse("accounts:owner_dashboard")
    )

    assert response.status_code == 200

    content = response.content.decode()

    assert 'class="iq-dropdown"' not in content
    assert 'class="iq-dropdown"' not in content
