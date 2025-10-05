from functools import cached_property

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

from auditlog.filters import CIDFilter, ResourceTypeFilter
from auditlog.mixins import LogEntryAdminMixin
from auditlog.models import LogEntry


@admin.register(LogEntry)
class LogEntryAdmin(admin.ModelAdmin, LogEntryAdminMixin):
    date_hierarchy = "timestamp"
    list_select_related = ["content_type", "actor"]
    list_display = [
        "created",
        "resource_url",
        "action",
        "msg_short",
        "user_url",
    ]
    search_fields = [
        "timestamp",
        "object_repr",
        "changes",
        "actor__first_name",
        "actor__last_name",
        f"actor__{get_user_model().USERNAME_FIELD}",
    ]
    list_filter = ["action", ResourceTypeFilter, CIDFilter]
    # Make all displayed fields readonly since LogEntry records are immutable/audit records
    readonly_fields = [
        "created",
        "resource_url",
        "action",
        "user_url",
        "msg",
        "cid_url",
        "cid",
        "content_type",
        "object_id",
        "object_pk",
        "object_repr",
        "changes",
        "changes_text",
        "serialized_data",
        "additional_data",
        "actor",
        "actor_email",
        "remote_addr",
        "remote_port",
        "timestamp",
    ]

    # Group and present fields in a clearer, user-friendly layout
    fieldsets = [
        (
            None,
            {
                "description": "Quick summary of this audit record",
                "fields": ["created", "action"],
            },
        ),
        (
            _("Object identification"),
            {
                "description": "Which object this audit entry refers to",
                "fields": [
                    "resource_url",
                    "content_type",
                    "object_id",
                    "object_pk",
                    "object_repr",
                ],
            },
        ),
        (
            _("Change details"),
            {
                "classes": ("wide", "extrapretty"),
                "description": "What changed (rendered & raw)",
                "fields": ["msg", "changes", "changes_text"],
            },
        ),
        (
            _("Actor & request"),
            {
                "description": "Who made the change and request metadata",
                "fields": ["user_url", "actor", "actor_email", "remote_addr", "remote_port"],
            },
        ),
        (
            _("Serialized / payload"),
            {
                "classes": ("collapse",),
                "description": "Optional serialized snapshot and extra data captured with this entry",
                "fields": ["serialized_data", "additional_data"],
            },
        ),
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @cached_property
    def _own_url_names(self):
        return [pattern.name for pattern in self.urls if pattern.name]

    def has_delete_permission(self, request, obj=None):
        if (
            request.resolver_match
            and request.resolver_match.url_name not in self._own_url_names
        ):
            # only allow cascade delete to satisfy delete_related flag
            return super().has_delete_permission(request, obj)
        return False

    def get_queryset(self, request):
        self.request = request
        return super().get_queryset(request=request)
