from apps.stores.models import Store


def nav_stores(request):
    if (
        request.user.is_authenticated
        and request.user.role == "INSPECTOR"
    ):
        return {
            "nav_stores": Store.objects.all()
        }

    return {
        "nav_stores": []
    }
