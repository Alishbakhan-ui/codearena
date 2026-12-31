"""
The audit log helper. Call it from the service that makes the change, so
every way of making that change is logged:

    from core.audit import record
    record(request.user, AuditLog.Action.RESULTS_RELEASED, exam, {"emails_queued": 12})

target may be None for an action on many objects (e.g. "Rejudge all shown").
"""
from .models import AuditLog


def record(actor, action, target, details=None):
    """Save one AuditLog entry. `details` must be JSON-serialisable (numbers, text, lists, dicts). Never secrets."""
    if actor is not None and not getattr(actor, "is_authenticated", False):
        actor = None
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        target_type=f"{target._meta.app_label}.{target._meta.model_name}" if target is not None else "",
        target_id=target.pk if target is not None else None,
        details=details or {},
    )
