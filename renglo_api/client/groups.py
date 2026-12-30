"""Groups for an app, and the people in them.

A group is an arbitrary set of people the app owner defines, such as Parents
and Children. A person can be in many groups. A group grants nothing by
itself: it receives roles from extensions, which is a separate step.

The owner and the app's maintainers manage groups. They need not be members
of any group. Anyone else is told the app does not exist.

Groups are teams underneath. AuthController keeps the word team, and this
module is where the client API says group.
"""

from .documents import fail
from .projects import _entity_document, _require_user, _string_map


def _public_message(message):
    """The library says team. The client API says group."""
    return str(message or "").replace("Team", "Group").replace("team", "group")


def _refused(result, fallback, invalid="InvalidGroup"):
    status = (result or {}).get("status") or 400
    message = _public_message((result or {}).get("message") or fallback)
    lowered = message.lower()
    if status in (401, 403):
        error_type = "Unauthorized"
    elif status == 404:
        if lowered.startswith("user"):
            error_type = "UserNotFound"
        elif lowered.startswith("member"):
            error_type = "MemberNotFound"
        else:
            error_type = "GroupNotFound"
    elif status == 409:
        error_type = "GroupExists" if "already exists" in lowered else "AmbiguousUser"
    elif status == 400:
        error_type = invalid
    else:
        error_type = "GroupRejected"
    return fail(error_type, message, status)


def _group_view(document):
    return {
        "groupId": document.get("team_id"),
        "name": document.get("name") or "",
        "about": document.get("about") or "",
        "memberCount": document.get("member_count", 0),
        "tags": _string_map(document.get("tags")),
        "preferences": _string_map(document.get("preferences")),
    }


def _member_view(document):
    return {
        "userId": document.get("user_id"),
        "name": document.get("name") or "",
        "email": document.get("email") or "",
    }


def _manager_or_hidden(auth, user_id, app_id):
    """Owner or maintainer of an app that exists. Everyone else gets a 404."""
    denied = _require_user(user_id)
    if denied:
        return None, denied
    app_id = str(app_id or "").strip()
    if not app_id:
        return None, fail("InvalidApp", "App id is required", 400)
    managed = auth.require_portfolio_manager(user_id, app_id)
    if not managed or not managed.get("success"):
        return None, fail("AppNotFound", "App was not found", 404)
    if _entity_document(auth, "portfolio", portfolio_id=app_id) is None:
        return None, fail("AppNotFound", "App was not found", 404)
    return app_id, None


def _group_id(value):
    group_id = str(value or "").strip()
    if not group_id:
        return None, fail("InvalidGroup", "Group id is required", 400)
    return group_id, None


def _group_fields(data, require_name):
    """Name, about, tags, and preferences from a request body."""
    if not isinstance(data, dict):
        return None, fail("InvalidGroup", "Group must be an object", 400)
    fields = {}
    if "name" in data or require_name:
        label = str(data.get("name") or "").strip()
        if not label:
            return None, fail("InvalidGroup", "Group name is required", 400)
        fields["name"] = label
    if "about" in data:
        if not isinstance(data.get("about"), str):
            return None, fail("InvalidGroup", "About must be text", 400)
        fields["about"] = data["about"]
    for key in ("tags", "preferences"):
        if key in data:
            if not isinstance(data.get(key), dict):
                return None, fail("InvalidGroup", key.capitalize() + " must be an object", 400)
            fields[key] = data[key]
    if not fields:
        return None, fail("InvalidGroup", "Name, about, tags, or preferences are required", 400)
    return fields, None


def list_groups(auth, user_id, app_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    listed = auth.list_teams(app_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list groups")
    return {"groups": [_group_view(item) for item in listed.get("document") or []]}, 200


def create_group(auth, user_id, app_id, data):
    """Create a group. The caller is not added to it."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    fields, invalid = _group_fields(data, require_name=True)
    if invalid:
        return invalid
    created = auth.create_team(
        app_id,
        fields["name"],
        about=fields.get("about", ""),
        tags=fields.get("tags"),
        preferences=fields.get("preferences"),
        user_id=user_id,
    )
    if not created or not created.get("success"):
        return _refused(created, "Could not create the group")
    return _group_view(created.get("document") or {}), 201


def get_group(auth, user_id, app_id, group_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _group_id(group_id)
    if invalid:
        return invalid
    found = auth.get_team(app_id, group_id, user_id=user_id)
    if not found or not found.get("success"):
        return _refused(found, "Group not found")
    return _group_view(found.get("document") or {}), 200


def update_group(auth, user_id, app_id, group_id, data):
    """Change the name, about, tags, or preferences. A sent map replaces that map."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _group_id(group_id)
    if invalid:
        return invalid
    fields, invalid = _group_fields(data, require_name=False)
    if invalid:
        return invalid
    updated = auth.update_team(app_id, group_id, fields, user_id=user_id)
    if not updated or not updated.get("success"):
        return _refused(updated, "Could not update the group")
    return _group_view(updated.get("document") or {}), 200


def delete_group(auth, user_id, app_id, group_id, confirm_name=None):
    """Delete a group and everything it was granted. Its people stay as users."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _group_id(group_id)
    if invalid:
        return invalid
    typed = str(confirm_name or "").strip()
    if typed:
        found = auth.get_team(app_id, group_id, user_id=user_id)
        if not found or not found.get("success"):
            return _refused(found, "Group not found")
        if typed != str((found.get("document") or {}).get("name") or "").strip():
            return fail("NameMismatch", "That name does not match this group", 400)
    removed = auth.delete_team(app_id, group_id, user_id=user_id)
    if not removed or not removed.get("success"):
        return _refused(removed, "Could not delete the group")
    return {"groupId": group_id, "deleted": True}, 200


def list_members(auth, user_id, app_id, group_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _group_id(group_id)
    if invalid:
        return invalid
    listed = auth.list_team_members(app_id, group_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list members")
    return {"members": [_member_view(item) for item in listed.get("document") or []]}, 200


def add_member(auth, user_id, app_id, group_id, member_id=None, email=None):
    """Add an existing user by id or by email. Adding twice changes nothing."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _group_id(group_id)
    if invalid:
        return invalid
    member_id = str(member_id or "").strip()
    email = str(email or "").strip()
    if not member_id and not email:
        return fail("InvalidMember", "A user id or an email is required", 400)
    if member_id and email:
        return fail("InvalidMember", "Pass a user id or an email, not both", 400)
    added = auth.add_team_member(
        app_id, group_id, member_id=member_id, email=email, user_id=user_id
    )
    if not added or not added.get("success"):
        return _refused(added, "Could not add the member", invalid="InvalidMember")
    return _member_view(added.get("document") or {}), 200


def remove_member(auth, user_id, app_id, group_id, member_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _group_id(group_id)
    if invalid:
        return invalid
    member_id = str(member_id or "").strip()
    if not member_id:
        return fail("InvalidMember", "User id is required", 400)
    removed = auth.remove_team_member(app_id, group_id, member_id, user_id=user_id)
    if not removed or not removed.get("success"):
        return _refused(removed, "Could not remove the member", invalid="InvalidMember")
    return {"userId": member_id, "removed": True}, 200


def contract_access(auth, user_id, app_id, write):
    """None when the caller may use an app's contracts, else the refusal.

    The owner and maintainers change contracts. Members of any group read them.
    """
    _managed, hidden = _manager_or_hidden(auth, user_id, app_id)
    if hidden is None or write or not user_id:
        return hidden
    if auth._caller_in_portfolio(user_id, app_id) and _entity_document(
        auth, "portfolio", portfolio_id=app_id
    ) is not None:
        return None
    return hidden
