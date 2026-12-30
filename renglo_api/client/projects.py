"""Create and list apps, and open instances under an app.

An app is a portfolio. An instance is an org under that portfolio. Creating
an app creates that portfolio. Creating an instance creates that org.
Schemas, teams, and extensions belong to the app. Each instance keeps its
own documents.

The caller's apps are the portfolios named by user:portfolio rows. Instances
are the orgs joined to one portfolio by portfolio:org.
"""

from renglo.auth.policies import is_policy_governed

from .documents import fail


PROJECT_EXTENSIONS = ("data", "schd")


def _funnel_ids(result, entity_type):
    found = []
    for step in (result or {}).get("document") or []:
        document = step.get("document") if isinstance(step, dict) else None
        if (
            isinstance(document, dict)
            and document.get("type") == entity_type
            and document.get("_id")
        ):
            found.append(document["_id"])
    return found


def _rejected(result, fallback, missing="AppNotFound", rejected="AppRejected"):
    status = (result or {}).get("status") or 400
    message = (result or {}).get("message") or fallback
    if status == 404:
        error_type = missing
    elif status in (401, 403):
        error_type = "Unauthorized"
    else:
        error_type = rejected
    return fail(error_type, message, status)


def _app_view(app_id, name, extensions=None, tags=None, preferences=None):
    view = {
        "appId": app_id,
        "name": name,
    }
    if extensions is not None:
        view["extensions"] = extensions
    if tags is not None:
        view["tags"] = tags
    if preferences is not None:
        view["preferences"] = preferences
    return view


def _instance_view(instance_id, name, tags=None, preferences=None):
    view = {
        "instanceId": instance_id,
        "name": name,
    }
    if tags is not None:
        view["tags"] = tags
    if preferences is not None:
        view["preferences"] = preferences
    return view


def _profile_changes(data, error_type, empty_name, bad_object):
    """Name, tags, and preferences from an update. A sent map replaces that map."""
    if not isinstance(data, dict):
        return None, fail(error_type, bad_object, 400)
    payload = {}
    if "name" in data:
        label = str(data.get("name") or "").strip()
        if not label:
            return None, fail(error_type, empty_name, 400)
        payload["name"] = label
    if "tags" in data:
        if not isinstance(data.get("tags"), dict):
            return None, fail(error_type, "Tags must be an object", 400)
        payload["tags"] = data["tags"]
    if "preferences" in data:
        if not isinstance(data.get("preferences"), dict):
            return None, fail(error_type, "Preferences must be an object", 400)
        payload["preferences"] = data["preferences"]
    if not payload:
        return None, fail(error_type, "Name, tags, or preferences are required", 400)
    return payload, None


def _require_user(user_id):
    if not user_id:
        return fail("Unauthorized", "Unauthorized", 403)
    return None


def _owner_or_hidden(auth, user_id, app_id, missing="AppNotFound", message="App was not found"):
    """Hide an app the caller does not own. Do not say that it exists."""
    owner = auth.require_portfolio_owner(user_id, app_id)
    if not owner or not owner.get("success"):
        return fail(missing, message, 404)
    return None


def _confirm_name(actual, confirm_name, label):
    if confirm_name is None:
        return None
    typed = str(confirm_name).strip()
    if not typed:
        return None
    if typed != str(actual or "").strip():
        return fail("NameMismatch", "That name does not match this " + label, 400)
    return None


def _open_org(auth, user_id, portfolio_id, org_label):
    opened = auth.create_org_funnel(
        name=org_label,
        portfolio_id=portfolio_id,
        user_id=user_id,
    )
    if not opened or not opened.get("success"):
        return None, _rejected(
            opened,
            "Could not create the instance",
            missing="InstanceNotFound",
            rejected="InstanceRejected",
        )
    org_ids = _funnel_ids(opened, "org")
    if not org_ids:
        return None, fail("InstanceRejected", "Could not create the instance", 500)
    return org_ids[0], None


def _admin_team(auth, user_id, portfolio_id):
    teams = auth.core_teams_for_member(portfolio_id, user_id)
    if not teams or not teams.get("success"):
        return None, _rejected(teams, "Could not find the admin team", rejected="ExtensionRejected")
    admin = ((teams.get("document") or {}).get("admin") or {}).get("team_id")
    if not admin:
        return None, fail("ExtensionRejected", "The admin team was not found", 500)
    return admin, None


def _grant_one_org(auth, user_id, admin, entity_id, org_id):
    linked = auth.assign_team_tool_orgs(
        team_id=admin,
        tool_id=entity_id,
        user_id=user_id,
        org_id=org_id,
        method="POST",
    )
    if not linked or not linked.get("success"):
        return fail(
            "ExtensionRejected",
            (linked or {}).get("message") or "Could not grant the extension to the instance",
            (linked or {}).get("status") or 400,
        )
    return None


def create_app(auth, user_id, name):
    """Open a portfolio the caller owns, governed by policies.

    The app starts with a default group and a default policy.
    """
    denied = _require_user(user_id)
    if denied:
        return denied
    portfolio_name = str(name or "").strip()
    if not portfolio_name:
        return fail("InvalidApp", "App name is required", 400)

    created = auth.create_governed_portfolio(name=portfolio_name, user_id=user_id)
    if not created or not created.get("success"):
        return _rejected(created, "Could not create the app")
    app_id = str((created.get("document") or {}).get("_id") or "").strip()
    if not app_id:
        return fail("AppRejected", "Could not create the app", 500)
    view = _app_view(app_id, portfolio_name)
    defaults = created.get("defaults")
    if defaults:
        view["defaults"] = defaults_view(defaults)
    return view, 201


def defaults_view(defaults):
    return {"groupId": defaults.get("team_id"), "policyId": defaults.get("policy_id")}


def create_instance(auth, user_id, app_id, name):
    """Open an org under an app the caller owns."""
    denied = _require_user(user_id)
    if denied:
        return denied
    label = str(name or "").strip()
    if not label:
        return fail("InvalidInstance", "Instance name is required", 400)
    app_id = str(app_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    hidden = _owner_or_hidden(
        auth, user_id, app_id, missing="InstanceNotFound", message="Instance was not found"
    )
    if hidden:
        return hidden
    if _entity_name(auth, "portfolio", portfolio_id=app_id) is None:
        return fail("InstanceNotFound", "Instance was not found", 404)
    org_id, error = _open_org(auth, user_id, app_id, label)
    if error:
        return error
    return _instance_view(org_id, label), 201


def _rel_ids(auth, reltype, **kwargs):
    listed = auth.list_rel(reltype, **kwargs)
    if not listed or not listed.get("success"):
        return None, listed
    items = ((listed.get("document") or {}).get("items") or [])
    return [item.get("rel") for item in items if item.get("rel")], None


def _entity_document(auth, entity_type, **kwargs):
    found = auth.get_entity(entity_type, **kwargs)
    if not found or not found.get("success"):
        return None
    document = found.get("document")
    return document if isinstance(document, dict) else None


def _entity_name(auth, entity_type, **kwargs):
    document = _entity_document(auth, entity_type, **kwargs)
    if document is None:
        return None
    return str(document.get("name") or "")


def _string_map(value):
    if not isinstance(value, dict):
        return {}
    return value


def _installed_handles(auth, portfolio_id):
    installed = []
    for handle in PROJECT_EXTENSIONS:
        found = auth.find_installable_by_handle(portfolio_id, handle)
        if found:
            installed.append(handle)
    return installed


def list_apps(auth, user_id):
    """Apps the caller owns, from user:portfolio."""
    if not user_id:
        return fail("Unauthorized", "Unauthorized", 403)
    portfolio_ids, error = _rel_ids(auth, "user:portfolio", user_id=user_id)
    if error is not None:
        return fail(
            "AppRejected",
            (error or {}).get("message") or "Could not list apps",
            (error or {}).get("status") or 400,
        )

    apps = []
    for app_id in portfolio_ids:
        name = _entity_name(auth, "portfolio", portfolio_id=app_id)
        if name is None:
            continue
        apps.append(_app_view(app_id, name, _installed_handles(auth, app_id)))
    return {"apps": apps}, 200


def list_instances(auth, user_id, app_id):
    """Instances of one app the caller owns."""
    denied = _require_user(user_id)
    if denied:
        return denied
    app_id = str(app_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    hidden = _owner_or_hidden(auth, user_id, app_id)
    if hidden:
        return hidden
    if _entity_name(auth, "portfolio", portfolio_id=app_id) is None:
        return fail("AppNotFound", "App was not found", 404)
    org_ids, error = _rel_ids(auth, "portfolio:org", portfolio_id=app_id)
    if error is not None:
        return fail(
            "InstanceRejected",
            (error or {}).get("message") or "Could not list instances",
            (error or {}).get("status") or 400,
        )
    instances = []
    for org_id in org_ids:
        name = _entity_name(auth, "org", portfolio_id=app_id, org_id=org_id)
        if name is None:
            continue
        instances.append(_instance_view(org_id, name))
    return {"instances": instances}, 200


def _live_org_ids(auth, portfolio_id):
    org_ids, error = _rel_ids(auth, "portfolio:org", portfolio_id=portfolio_id)
    if error is not None:
        return None, _rejected(
            error,
            "Could not list instances",
            missing="InstanceNotFound",
            rejected="InstanceRejected",
        )
    live = []
    for org_id in org_ids:
        if _entity_name(auth, "org", portfolio_id=portfolio_id, org_id=org_id) is not None:
            live.append(org_id)
    return live, None


def _remove_org(auth, user_id, portfolio_id, org_id):
    removed = auth.remove_org_funnel(
        portfolio_id=portfolio_id,
        org_id=org_id,
        user_id=user_id,
    )
    if not removed or not removed.get("success"):
        return _rejected(
            removed,
            "Could not delete the instance",
            missing="InstanceNotFound",
            rejected="InstanceRejected",
        )
    return None


def _remove_portfolio_row(auth, user_id, portfolio_id):
    removed = auth.remove_portfolio_funnel(
        portfolio_id=portfolio_id,
        user_id=user_id,
    )
    if not removed or not removed.get("success"):
        return _rejected(removed, "Could not delete the app")
    return None


def get_app(auth, user_id, app_id):
    """One app the caller owns."""
    denied = _require_user(user_id)
    if denied:
        return denied
    app_id = str(app_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    hidden = _owner_or_hidden(auth, user_id, app_id)
    if hidden:
        return hidden
    document = _entity_document(auth, "portfolio", portfolio_id=app_id)
    if document is None:
        return fail("AppNotFound", "App was not found", 404)
    return _app_profile(auth, app_id, document), 200


def _app_profile(auth, app_id, document):
    return _app_view(
        app_id,
        str(document.get("name") or ""),
        _installed_handles(auth, app_id),
        tags=_string_map(document.get("tags")),
        preferences=_string_map(document.get("preferences")),
    )


def update_app(auth, user_id, app_id, data):
    """Change the name, tags, or preferences. A sent map replaces that map."""
    denied = _require_user(user_id)
    if denied:
        return denied
    app_id = str(app_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    hidden = _owner_or_hidden(auth, user_id, app_id)
    if hidden:
        return hidden
    if _entity_document(auth, "portfolio", portfolio_id=app_id) is None:
        return fail("AppNotFound", "App was not found", 404)

    payload, invalid = _profile_changes(
        data,
        "InvalidApp",
        "App name is required",
        "App update must be an object",
    )
    if invalid:
        return invalid

    updated = auth.update_entity(
        "portfolio",
        portfolio_id=app_id,
        user_id=user_id,
        payload=payload,
    )
    if not updated or not updated.get("success"):
        return _rejected(updated, "Could not update the app")
    document = updated.get("document") or {}
    if not document.get("name"):
        document = _entity_document(auth, "portfolio", portfolio_id=app_id) or document
    return _app_profile(auth, app_id, document), 200


def get_instance(auth, user_id, app_id, instance_id):
    """One instance of an app the caller owns."""
    denied = _require_user(user_id)
    if denied:
        return denied
    app_id = str(app_id or "").strip()
    instance_id = str(instance_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    if not instance_id:
        return fail("InvalidInstance", "Instance id is required", 400)
    hidden = _owner_or_hidden(
        auth, user_id, app_id, missing="InstanceNotFound", message="Instance was not found"
    )
    if hidden:
        return hidden
    document = _entity_document(auth, "org", portfolio_id=app_id, org_id=instance_id)
    if document is None:
        return fail("InstanceNotFound", "Instance was not found", 404)
    return _instance_profile(instance_id, document), 200


def _instance_profile(instance_id, document):
    return _instance_view(
        instance_id,
        str(document.get("name") or ""),
        tags=_string_map(document.get("tags")),
        preferences=_string_map(document.get("preferences")),
    )


def rename_instance(auth, user_id, app_id, instance_id, data):
    """Change the instance name, tags, or preferences. The app stays as it is."""
    denied = _require_user(user_id)
    if denied:
        return denied
    app_id = str(app_id or "").strip()
    instance_id = str(instance_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    if not instance_id:
        return fail("InvalidInstance", "Instance id is required", 400)
    hidden = _owner_or_hidden(
        auth, user_id, app_id, missing="InstanceNotFound", message="Instance was not found"
    )
    if hidden:
        return hidden
    if _entity_document(auth, "org", portfolio_id=app_id, org_id=instance_id) is None:
        return fail("InstanceNotFound", "Instance was not found", 404)
    payload, invalid = _profile_changes(
        data,
        "InvalidInstance",
        "Instance name is required",
        "Instance update must be an object",
    )
    if invalid:
        return invalid
    updated = auth.update_entity(
        "org",
        portfolio_id=app_id,
        org_id=instance_id,
        user_id=user_id,
        payload=payload,
    )
    if not updated or not updated.get("success"):
        return _rejected(
            updated,
            "Could not update the instance",
            missing="InstanceNotFound",
            rejected="InstanceRejected",
        )
    document = updated.get("document") or {}
    if not document.get("name"):
        document = _entity_document(auth, "org", portfolio_id=app_id, org_id=instance_id) or document
    return _instance_profile(instance_id, document), 200


def delete_instance(auth, user_id, app_id, instance_id, confirm_name=None):
    """Hide one instance. The app stays, even when no instances remain.

    Relationships and stored data stay. A deleted row is not listed again.
    """
    denied = _require_user(user_id)
    if denied:
        return denied
    app_id = str(app_id or "").strip()
    instance_id = str(instance_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    if not instance_id:
        return fail("InvalidInstance", "Instance id is required", 400)
    hidden = _owner_or_hidden(
        auth, user_id, app_id, missing="InstanceNotFound", message="Instance was not found"
    )
    if hidden:
        return hidden
    org_name = _entity_name(auth, "org", portfolio_id=app_id, org_id=instance_id)
    if org_name is None:
        return fail("InstanceNotFound", "Instance was not found", 404)
    mismatch = _confirm_name(org_name, confirm_name, "instance")
    if mismatch:
        return mismatch
    failed = _remove_org(auth, user_id, app_id, instance_id)
    if failed:
        return failed
    return {
        "instanceId": instance_id,
        "deleted": True,
    }, 200


def delete_portfolio(auth, user_id, portfolio_id, confirm_name=None):
    """Hide a portfolio and every org still open under it.

    The owner check runs before any org is touched. A typed name, when the
    caller sent one, has to match the portfolio before anything is hidden.
    Used by the console portfolio route, not by the client app API.
    """
    portfolio_id = str(portfolio_id or "").strip()
    if not portfolio_id:
        return fail("InvalidApp", "App id is required", 400)
    denied = _require_user(user_id)
    if denied:
        return denied
    portfolio_name = _entity_name(auth, "portfolio", portfolio_id=portfolio_id)
    if portfolio_name is None:
        return fail("AppNotFound", "App was not found", 404)
    owner = auth.require_portfolio_owner(user_id, portfolio_id)
    if not owner or not owner.get("success"):
        return fail(
            "Unauthorized",
            (owner or {}).get("message") or "Unauthorized",
            (owner or {}).get("status") or 403,
        )
    mismatch = _confirm_name(portfolio_name, confirm_name, "portfolio")
    if mismatch:
        return mismatch
    org_ids, error = _live_org_ids(auth, portfolio_id)
    if error:
        return error
    deleted = []
    for org_id in org_ids:
        failed = _remove_org(auth, user_id, portfolio_id, org_id)
        if failed:
            return failed
        deleted.append(org_id)
    failed = _remove_portfolio_row(auth, user_id, portfolio_id)
    if failed:
        return failed
    return {
        "portfolioId": portfolio_id,
        "deleted": True,
        "orgsDeleted": deleted,
    }, 200


def _handler_message(body):
    steps = body if isinstance(body, list) else []
    for step in steps:
        if not isinstance(step, dict):
            continue
        output = step.get("output")
        if isinstance(output, dict):
            message = output.get("message") or output.get("output")
            if message:
                return str(message)
    return "Could not install the extension"


def assign_extension(auth, schd, user_id, app_id, handle):
    """Install one extension on the app and grant it to every instance.

    The Admin team created with the portfolio receives the extension and its
    roles. Each existing instance receives the org grant. data and schd are
    the extensions this deployment ships.
    """
    chosen = str(handle or "").strip().lower()
    if chosen not in PROJECT_EXTENSIONS:
        return fail("InvalidExtension", "Choose data or schd", 400)
    app_id = str(app_id or "").strip()
    if not app_id:
        return fail("InvalidApp", "App id is required", 400)
    if not user_id:
        return fail("Unauthorized", "Unauthorized", 403)
    owner = auth.require_portfolio_owner(user_id, app_id)
    if not owner or not owner.get("success"):
        return fail(
            "Unauthorized",
            (owner or {}).get("message") or "Unauthorized",
            (owner or {}).get("status") or 403,
        )

    if is_policy_governed(_entity_document(auth, "portfolio", portfolio_id=app_id)):
        return fail(
            "ExtensionsUnavailable",
            "Extensions cannot be installed on an app that uses the policy access model yet",
            409,
        )

    ran = schd.direct_run(chosen + "/" + chosen + "_onboardings", {"portfolio": app_id})
    body, status = ran if isinstance(ran, tuple) and len(ran) == 2 else (ran, 200)
    if not isinstance(status, int) or status >= 400:
        return fail("ExtensionRejected", _handler_message(body), status if isinstance(status, int) else 400)

    found = auth.find_installable_by_handle(app_id, chosen)
    document = (found or {}).get("document") or {}
    entity_id = document.get("_id")
    if not entity_id:
        return fail("ExtensionRejected", "The extension is not on the app yet", 500)

    admin, error = _admin_team(auth, user_id, app_id)
    if error:
        return error

    grant = {
        "team_id": admin,
        "tool_id": entity_id,
        "user_id": user_id,
        "method": "POST",
    }
    assigned = auth.assign_team_tools(**grant)
    if not assigned or not assigned.get("success"):
        return fail(
            "ExtensionRejected",
            (assigned or {}).get("message") or "Could not grant the extension",
            (assigned or {}).get("status") or 400,
        )
    roles = document.get("roles") if isinstance(document.get("roles"), list) else []
    for role_id in roles:
        role = auth.assign_team_tool_roles(**grant, role_id=role_id)
        if not role or not role.get("success"):
            return fail(
                "ExtensionRejected",
                (role or {}).get("message") or "Could not grant an extension role",
                (role or {}).get("status") or 400,
            )
    org_ids, error = _live_org_ids(auth, app_id)
    if error:
        return error
    for org_id in org_ids:
        failed = _grant_one_org(auth, user_id, admin, entity_id, org_id)
        if failed:
            return failed
    return {"appId": app_id, "handle": chosen}, 200
