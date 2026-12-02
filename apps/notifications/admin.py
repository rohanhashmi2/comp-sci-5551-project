from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("subject", "to_email", "kind", "sent_at")
    list_filter = ("kind", "sent_at")
    search_fields = ("subject", "to_email")
    readonly_fields = ("recipient", "to_email", "kind", "subject", "body", "sent_at")
