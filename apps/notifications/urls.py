from django.urls import path

from .views import NotificationInboxView

app_name = "notifications"

urlpatterns = [
    path("", NotificationInboxView.as_view(), name="inbox"),
]
