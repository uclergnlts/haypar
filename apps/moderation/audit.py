from apps.core.middleware import current_request_id

from .models import Audit


def audit(actor, action, target_type, target_id, old="", new="", reason=""):
    return Audit.objects.create(
        actor_id=actor.pk if actor is not None else None,
        action=action,
        target_type=target_type,
        target_id=target_id,
        old_state=old or "",
        new_state=new or "",
        reason=(reason or "")[:500],
        request_id=current_request_id()[:40],
    )
