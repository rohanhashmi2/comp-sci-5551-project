from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import ListView

from apps.common.mixins import OwnerRequiredMixin

from .models import Notification


class NotificationInboxView(LoginRequiredMixin, OwnerRequiredMixin, ListView):
    """Story 23: the owner's simulated inbox, newest email first."""

    model = Notification
    template_name = "notifications/inbox.html"
    context_object_name = "notifications"

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)
