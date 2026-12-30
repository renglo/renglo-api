"""Policies for an app, and giving them to groups.

A policy is a list of statements: allow or deny, a subject, and actions. It
belongs to the app and says nothing about which instance it applies in. A
group gets a policy in one instance, or in `all` of them, through an
attachment. A policy that came from an extension only works while the group
has that extension in the instance.

The owner and the app's maintainers manage policies. Anyone else is told the
app does not exist. Only the owner sets the policy mode.

Groups are teams and instances are orgs underneath. The library keeps those
words, and this module is where the client API says group and instance.
"""

import re

from .documents import fail
from .groups import _manager_or_hidden, _public_message
from .projects import defaults_view

ALL_INSTANCES = "all"
_LIBRARY_ALL = "_all"
MODES = ("off", "shadow", "enforce")
_SKIP_REASONS = {"other_org": "other_instance"}
_CONFLICTS = {
    "mode_locked": "ModeLocked",
    "already_migrated": "AlreadyMigrated",
    "legacy_access_model": "LegacyAccessModel",
}


def _public(message):
    """The library says team and org. The client API says group and instance."""
    text = _public_message(message)
    return re.sub(r"\b([Oo])rg(s?)\b", lambda m: ("I" if m.group(1) == "O" else "i") + "nstance" + m.group(2), text)


def _refused(result, fallback, invalid="InvalidPolicy"):
    status = (result or {}).get("status") or 400
    message = _public((result or {}).get("message") or fallback)
    lowered = message.lower()
    extra = {}
    if status in (401, 403):
        error_type = "Unauthorized"
    elif status == 404:
        if lowered.startswith("grant"):
            error_type = "GrantNotFound"
        elif lowered.startswith("policy is not attached"):
            error_type = "AttachmentNotFound"
        elif lowered.startswith("policy"):
            error_type = "PolicyNotFound"
        elif lowered.startswith("template"):
            error_type = "TemplateNotFound"
        elif lowered.startswith("extension"):
            error_type = "ExtensionNotFound"
        elif lowered.startswith("instance"):
            error_type = "InstanceNotFound"
        elif lowered.startswith(("user", "the user")):
            error_type = "UserNotFound"
        elif lowered.startswith("portfolio"):
            error_type = "AppNotFound"
        else:
            error_type = "GroupNotFound"
    elif status == 409:
        if (result or {}).get("code") in _CONFLICTS:
            error_type = _CONFLICTS[result["code"]]
        elif lowered.startswith("policy is attached"):
            error_type = "PolicyInUse"
            extra["groups"] = list((result or {}).get("teams") or [])
        else:
            error_type = "GroupLacksExtension"
    elif status == 400:
        error_type = invalid
        problems = (result or {}).get("problems")
        if problems:
            extra["problems"] = [_problem_view(item) for item in problems]
    else:
        error_type = "PolicyRejected"
    body, code = fail(error_type, message, status)
    body["error"].update(extra)
    return body, code


def _problem_view(item):
    return {
        "path": str(item.get("path") or ""),
        "message": _public(item.get("message") or ""),
        "level": str(item.get("level") or "error"),
    }


def _origin_view(origin):
    origin = origin if isinstance(origin, dict) else {}
    if origin.get("extension"):
        return {
            "extension": origin.get("extension"),
            "template": origin.get("template") or "",
            "templateVersion": origin.get("template_version") or "",
        }
    return {"author": origin.get("author") or ""}


def _policy_view(document):
    return {
        "policyId": document.get("policy_id"),
        "name": document.get("name") or "",
        "description": document.get("description") or "",
        "version": document.get("version") or 1,
        "origin": _origin_view(document.get("origin")),
        "diverged": bool(document.get("diverged")),
        "statements": document.get("statements") or [],
        "added": document.get("added"),
        "modified": document.get("modified"),
    }


def _instance_out(org_id):
    return ALL_INSTANCES if org_id == _LIBRARY_ALL else org_id


def _instance_in(instance_id):
    text = str(instance_id or "").strip()
    if not text:
        return None, fail("InvalidInstance", "Instance id is required", 400)
    if text == _LIBRARY_ALL:
        return None, fail("InvalidInstance", "Use 'all' for every instance", 400)
    return (_LIBRARY_ALL if text == ALL_INSTANCES else text), None


def _attachment_view(item):
    return {
        "groupId": item.get("team_id"),
        "policyId": item.get("policy_id"),
        "instanceId": _instance_out(item.get("org_id")),
    }


def _id(value, error_type, label):
    text = str(value or "").strip()
    if not text:
        return None, fail(error_type, f"{label} is required", 400)
    return text, None


def _statement_fields(data, require_statements, require_name):
    if not isinstance(data, dict):
        return None, fail("InvalidPolicy", "Policy must be an object", 400)
    allowed = {"name", "description", "statements"}
    unknown = sorted(set(data) - allowed)
    if unknown:
        return None, fail("InvalidPolicy", f"Unknown field '{unknown[0]}'", 400)
    fields = {}
    if "name" in data or require_name:
        if not isinstance(data.get("name"), str) or not data["name"].strip():
            return None, fail("InvalidPolicy", "Policy name is required", 400)
        fields["name"] = data["name"]
    if "description" in data:
        if not isinstance(data["description"], str):
            return None, fail("InvalidPolicy", "Description must be text", 400)
        fields["description"] = data["description"]
    if "statements" in data or require_statements:
        if not isinstance(data.get("statements"), list):
            return None, fail("InvalidPolicy", "Statements must be a list", 400)
        fields["statements"] = data["statements"]
    if not fields:
        return None, fail("InvalidPolicy", "Name, description, or statements are required", 400)
    return fields, None


def list_policies(auth, user_id, app_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    listed = auth.list_policies(app_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list policies")
    return {"policies": [_policy_view(item) for item in listed.get("document") or []]}, 200


def create_policy(auth, user_id, app_id, data):
    """Write a policy. Its statements may name any extension."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    fields, invalid = _statement_fields(data, require_statements=True, require_name=True)
    if invalid:
        return invalid
    created = auth.create_policy(
        app_id,
        fields["name"],
        fields["statements"],
        description=fields.get("description", ""),
        user_id=user_id,
    )
    if not created or not created.get("success"):
        return _refused(created, "Could not create the policy")
    return _policy_view(created.get("document") or {}), 201


def get_policy(auth, user_id, app_id, policy_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    policy_id, invalid = _id(policy_id, "InvalidPolicy", "Policy id")
    if invalid:
        return invalid
    found = auth.get_policy(app_id, policy_id, user_id=user_id)
    if not found or not found.get("success"):
        return _refused(found, "Policy not found")
    return _policy_view(found.get("document") or {}), 200


def update_policy(auth, user_id, app_id, policy_id, data):
    """Change the name, description or statements. Every edit is a new version."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    policy_id, invalid = _id(policy_id, "InvalidPolicy", "Policy id")
    if invalid:
        return invalid
    fields, invalid = _statement_fields(data, require_statements=False, require_name=False)
    if invalid:
        return invalid
    updated = auth.update_policy(
        app_id,
        policy_id,
        name=fields.get("name"),
        description=fields.get("description"),
        statements=fields.get("statements"),
        user_id=user_id,
    )
    if not updated or not updated.get("success"):
        return _refused(updated, "Could not update the policy")
    return _policy_view(updated.get("document") or {}), 200


def delete_policy(auth, user_id, app_id, policy_id):
    """Delete a policy no group has. Detach it first."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    policy_id, invalid = _id(policy_id, "InvalidPolicy", "Policy id")
    if invalid:
        return invalid
    removed = auth.delete_policy(app_id, policy_id, user_id=user_id)
    if not removed or not removed.get("success"):
        return _refused(removed, "Could not delete the policy")
    return {"policyId": policy_id, "deleted": True}, 200


def list_templates(auth, user_id, app_id):
    """The policies each installed extension offers to start from."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    listed = auth.list_policy_templates(app_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list templates")
    return {
        "templates": [
            {
                "extension": item.get("extension"),
                "template": item.get("template"),
                "description": item.get("description") or "",
                "statements": item.get("statements") or [],
            }
            for item in listed.get("document") or []
        ]
    }, 200


def instantiate_template(auth, user_id, app_id, extension, template, data=None):
    """Copy an extension's template into the app as a policy."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    extension, invalid = _id(extension, "InvalidTemplate", "Extension")
    if invalid:
        return invalid
    template, invalid = _id(template, "InvalidTemplate", "Template")
    if invalid:
        return invalid
    data = data if isinstance(data, dict) else {}
    name = data.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        return fail("InvalidPolicy", "Policy name must be text", 400)
    created = auth.instantiate_policy_template(
        app_id, extension, template, name=name, user_id=user_id
    )
    if not created or not created.get("success"):
        return _refused(created, "Could not create the policy", invalid="InvalidTemplate")
    return _policy_view(created.get("document") or {}), 201


def list_policy_groups(auth, user_id, app_id, policy_id):
    """Where a policy is attached."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    policy_id, invalid = _id(policy_id, "InvalidPolicy", "Policy id")
    if invalid:
        return invalid
    found = auth.get_policy(app_id, policy_id, user_id=user_id)
    if not found or not found.get("success"):
        return _refused(found, "Policy not found")
    listed = auth.list_policy_attachments(app_id, policy_id=policy_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list attachments")
    return {"attachments": [_attachment_view(item) for item in listed.get("document") or []]}, 200


def list_group_policies(auth, user_id, app_id, group_id):
    """The policies a group has, and in which instances."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _id(group_id, "InvalidGroup", "Group id")
    if invalid:
        return invalid
    if not (auth.get_team(app_id, group_id, user_id=user_id) or {}).get("success"):
        return fail("GroupNotFound", "Group not found", 404)
    listed = auth.list_policy_attachments(app_id, team_id=group_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list attachments")
    return {"attachments": [_attachment_view(item) for item in listed.get("document") or []]}, 200


def attach_policy(auth, user_id, app_id, group_id, policy_id, instance_id):
    """Give a group a policy in one instance, or in `all` of them. Repeating it changes nothing."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _id(group_id, "InvalidGroup", "Group id")
    if invalid:
        return invalid
    policy_id, invalid = _id(policy_id, "InvalidPolicy", "Policy id")
    if invalid:
        return invalid
    org_id, invalid = _instance_in(instance_id)
    if invalid:
        return invalid
    attached = auth.attach_policy(app_id, group_id, policy_id, org_id, user_id=user_id)
    if not attached or not attached.get("success"):
        return _refused(attached, "Could not attach the policy")
    return _attachment_view(attached.get("document") or {}), 200


def detach_policy(auth, user_id, app_id, group_id, policy_id, instance_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    group_id, invalid = _id(group_id, "InvalidGroup", "Group id")
    if invalid:
        return invalid
    policy_id, invalid = _id(policy_id, "InvalidPolicy", "Policy id")
    if invalid:
        return invalid
    org_id, invalid = _instance_in(instance_id)
    if invalid:
        return invalid
    removed = auth.detach_policy(app_id, group_id, policy_id, org_id, user_id=user_id)
    if not removed or not removed.get("success"):
        return _refused(removed, "Could not detach the policy")
    return {
        "groupId": group_id,
        "policyId": policy_id,
        "instanceId": _instance_out(org_id),
        "detached": True,
    }, 200


def get_mode(auth, user_id, app_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    found = auth.get_policy_mode(app_id, user_id=user_id)
    if not found or not found.get("success"):
        return _refused(found, "Could not read the policy mode")
    return {"mode": (found.get("document") or {}).get("mode")}, 200


def set_mode(auth, user_id, app_id, data):
    """`off`, `shadow` or `enforce`. Owner only."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    mode = (data or {}).get("mode") if isinstance(data, dict) else None
    if mode not in MODES:
        return fail("InvalidMode", "Mode must be one of " + ", ".join(MODES), 400)
    written = auth.set_policy_mode(app_id, mode, user_id=user_id)
    if not written or not written.get("success"):
        return _refused(written, "Could not set the policy mode", invalid="InvalidMode")
    return {"mode": mode}, 200


def _decision_view(document):
    def where(item):
        return {
            "groupId": item.get("team_id"),
            "policyId": item.get("policy_id"),
            "instanceId": _instance_out(item.get("attachment_org")) if item.get("attachment_org") else None,
        }

    return {
        "allowed": bool(document.get("allowed")),
        "reason": document.get("reason"),
        "mode": document.get("mode"),
        "userId": document.get("user_id"),
        "request": {
            "instanceId": _instance_out((document.get("request") or {}).get("org")),
            "subject": (document.get("request") or {}).get("subject"),
            "action": (document.get("request") or {}).get("action"),
        },
        "matched": [
            {
                **where(item),
                "policyName": item.get("policy_name") or "",
                "sid": item.get("sid") or "",
                "effect": item.get("effect"),
                "subject": item.get("subject"),
                "actions": item.get("actions") or [],
            }
            for item in document.get("matched") or []
        ],
        "skipped": [
            {**where(item), "reason": _SKIP_REASONS.get(item.get("reason"), item.get("reason") or "")}
            for item in document.get("skipped") or []
        ],
        "dropped": [
            {
                **where(item),
                "policyName": item.get("policy_name") or "",
                "sid": item.get("sid") or "",
                "reason": item.get("reason") or "",
            }
            for item in document.get("dropped") or []
        ],
    }


def explain(auth, user_id, app_id, data):
    """Why a user can or cannot do an action. Works in every mode, including off.

    Body: `instanceId`, `subject` (such as `handler:schd/run_job`), `action`
    (such as `handler:run`) and optionally `userId` (default: the caller).
    """
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    if not isinstance(data, dict):
        return fail("InvalidRequest", "Request must be an object", 400)
    instance_id = str(data.get("instanceId") or "").strip()
    subject = str(data.get("subject") or "").strip()
    action = str(data.get("action") or "").strip()
    if not instance_id or not subject or not action:
        return fail("InvalidRequest", "instanceId, subject and action are required", 400)
    if instance_id == ALL_INSTANCES:
        instance_id = _LIBRARY_ALL
    explained = auth.explain_access(
        app_id,
        instance_id,
        subject,
        action,
        target_user_id=str(data.get("userId") or "").strip() or None,
        user_id=user_id,
    )
    if not explained or not explained.get("success"):
        return _refused(explained, "Could not explain", invalid="InvalidRequest")
    return _decision_view(explained.get("document") or {}), 200


def _grant_view(item):
    return {
        "groupId": item.get("team_id"),
        "extension": item.get("namespace"),
        "instanceId": _instance_out(item.get("org_id")),
    }


def list_grants(auth, user_id, app_id, group_id):
    """What a group is granted, and in which instances."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    listed = auth.list_grants(app_id, group_id, user_id=user_id)
    if not listed or not listed.get("success"):
        return _refused(listed, "Could not list grants", invalid="InvalidGrant")
    return {"grants": [_grant_view(item) for item in listed.get("document") or []]}, 200


def grant(auth, user_id, app_id, group_id, extension, instance_id):
    """Grant a group `_app` in one instance, or in `all` of them."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    org_id, invalid = _instance_in(instance_id)
    if invalid:
        return invalid
    granted = auth.grant_namespace(app_id, group_id, extension, org_id, user_id=user_id)
    if not granted or not granted.get("success"):
        return _refused(granted, "Could not save the grant", invalid="InvalidGrant")
    return _grant_view(granted.get("document") or {}), 200


def revoke(auth, user_id, app_id, group_id, extension, instance_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    org_id, invalid = _instance_in(instance_id)
    if invalid:
        return invalid
    removed = auth.revoke_namespace(app_id, group_id, extension, org_id, user_id=user_id)
    if not removed or not removed.get("success"):
        return _refused(removed, "Could not remove the grant", invalid="InvalidGrant")
    return {
        "groupId": group_id,
        "extension": extension,
        "instanceId": _instance_out(org_id),
        "revoked": True,
    }, 200


def get_access_model(auth, user_id, app_id):
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    found = auth.get_access_model(app_id, user_id=user_id)
    if not found or not found.get("success"):
        return _refused(found, "Could not read the access model")
    return {"accessModel": (found.get("document") or {}).get("access_model")}, 200


def migrate_access_model(auth, user_id, app_id):
    """Move a legacy app to the policy access model for good. Owner only."""
    app_id, error = _manager_or_hidden(auth, user_id, app_id)
    if error:
        return error
    moved = auth.migrate_to_policy_access(app_id, user_id=user_id)
    if not moved or not moved.get("success"):
        return _refused(moved, "Could not change the access model")
    return {
        "accessModel": (moved.get("document") or {}).get("access_model"),
        "defaults": defaults_view(moved.get("defaults") or {}),
    }, 200
