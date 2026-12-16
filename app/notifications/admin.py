from django.contrib import admin

from .models import EmailLog


@admin.register(EmailLog)
class EmailLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "to_email", "email_type", "status", "subject")
    list_filter = ("email_type", "status")
    search_fields = ("to_email", "subject")
    readonly_fields = ("to_email", "subject", "email_type", "status", "error_message", "created_at")
