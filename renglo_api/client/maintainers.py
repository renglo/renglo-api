"""Maintainers of an app.

A maintainer runs the app: creates groups, manages members, and grants
access. Only the owner appoints or removes one. A maintainer can see the app
but cannot change who maintains it.
"""

from .documents import fail
from .groups import _manager_or_hidden


def _maintainer_view(document):
    return {
        "userId": document.get("user_id"),
        "name": document.get("name") or "",
        "email": document.get("email") or "",
    }


def _refused(result, fallback):
    status = (result or {}).get("status") or 400
    message = (result or {}).get("message") or fallback
    if status in (401, 403):
        error_type = "Unauthorized"
    elif status == 404:
        error_type = "UserNotFound" if str(message).lower().startswith("user") else "AppNotFound"
    elif status == 409:
        error_type = "AmbiguousUser"
    elif status == 400:
        error_type = "InvalidMaintainer"
    else:
        error_type = "MaintainerRejected"
    return fail(error_type, message, status)


def list_maintainers(auth, user_id, app_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    listed = auth.list_portfolio_maintainers(app_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list maintainers")
    return {"maintainers": [_maintainer_view(item) for item in listed.get("document") or []]}, 200


def _target(member_id, email):
    member_id = str(member_id or "").strip()
    email = str(email or "").strip()
    if not member_id and not email:
        return None, None, fail("InvalidMaintainer", "A user id or an email is required", 400)
    if member_id and email:
        return None, None, fail("InvalidMaintainer", "Pass a user id or an email, not both", 400)
    return member_id, email, None


def add_maintainer(auth, user_id, app_id, member_id=None, email=None):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    member_id, email, invalid = _target(member_id, email)
    if invalid:
        return invalid
    assigned = auth.assign_portfolio_maintainer(
        app_id, maintainer_id=member_id, email=email, user_id=user_id
    )
    if not assigned or not assigned.get("success"):
        return _refused(assigned, "Could not appoint the maintainer")
    return _maintainer_view(assigned.get("document") or {}), 200


def remove_maintainer(auth, user_id, app_id, member_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    member_id, email, invalid = _target(member_id, None)
    if invalid:
        return invalid
    removed = auth.remove_portfolio_maintainer(
        app_id, maintainer_id=member_id, email=email, user_id=user_id
    )
    if not removed or not removed.get("success"):
        return _refused(removed, "Could not remove the maintainer")
    return {"userId": member_id, "removed": True}, 200
