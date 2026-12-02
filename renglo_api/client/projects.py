"""Create and list projects, and assign an extension to one.

A project is one portfolio plus one org. The caller's projects are the
portfolios named by user:portfolio rows, each joined to its orgs by
portfolio:org. The auth tree is not that list.
"""

from .documents import fail, parse_project_id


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


def _team_names(teams):
    names = []
    for item in teams:
        if not isinstance(item, str):
            return None
        name = item.strip()
        if name:
            names.append(name)
    return names


def create_project(auth, user_id, name, org_name, teams=None):
    """Create the portfolio, then the org, then each named team.

    The Admin team is created with the portfolio. A failed later step leaves
    that portfolio in place.
    """
    portfolio_name = str(name or "").strip()
    org_label = str(org_name or "").strip()
    if not portfolio_name or not org_label:
        return fail("InvalidProject", "Portfolio name and org name are required", 400)
    if not user_id:
        return fail("Unauthorized", "Unauthorized", 403)
    extra = _team_names(teams or [])
    if extra is None:
        return fail("InvalidProject", "Team names must be strings", 400)

    created = auth.create_portfolio_funnel(name=portfolio_name, user_id=user_id)
    if not created or not created.get("success"):
        return fail(
            "ProjectRejected",
            (created or {}).get("message") or "Could not create the portfolio",
            (created or {}).get("status") or 400,
        )
    portfolio_ids = _funnel_ids(created, "portfolio")
    if not portfolio_ids:
        return fail("ProjectRejected", "Could not create the portfolio", 500)
    portfolio_id = portfolio_ids[0]
    team_ids = _funnel_ids(created, "team")

    opened = auth.create_org_funnel(
        name=org_label,
        portfolio_id=portfolio_id,
        user_id=user_id,
    )
    if not opened or not opened.get("success"):
        return fail(
            "ProjectRejected",
            (opened or {}).get("message") or "Could not create the org",
            (opened or {}).get("status") or 400,
        )
    org_ids = _funnel_ids(opened, "org")
    if not org_ids:
        return fail("ProjectRejected", "Could not create the org", 500)
    org_id = org_ids[0]

    for team_name in extra:
        made = auth.create_team_funnel(
            name=team_name,
            portfolio_id=portfolio_id,
            user_id=user_id,
        )
        if not made or not made.get("success"):
            return fail(
                "ProjectRejected",
                (made or {}).get("message") or "Could not create the team",
                (made or {}).get("status") or 400,
            )
        team_ids.extend(_funnel_ids(made, "team"))

    return {
        "projectId": portfolio_id + "-" + org_id,
        "portfolioId": portfolio_id,
        "orgId": org_id,
        "teamIds": team_ids,
    }, 201


def _rel_ids(auth, reltype, **kwargs):
    listed = auth.list_rel(reltype, **kwargs)
    if not listed or not listed.get("success"):
        return None, listed
    items = ((listed.get("document") or {}).get("items") or [])
    return [item.get("rel") for item in items if item.get("rel")], None


def _entity_name(auth, entity_type, **kwargs):
    found = auth.get_entity(entity_type, **kwargs)
    if not found or not found.get("success"):
        return None
    return str((found.get("document") or {}).get("name") or "")


def _installed_handles(auth, portfolio_id):
    installed = []
    for handle in PROJECT_EXTENSIONS:
        found = auth.find_installable_by_handle(portfolio_id, handle)
        if found:
            installed.append(handle)
    return installed


def list_projects(auth, user_id):
    """Projects the caller owns, from user:portfolio and portfolio:org."""
    if not user_id:
        return fail("Unauthorized", "Unauthorized", 403)
    portfolio_ids, error = _rel_ids(auth, "user:portfolio", user_id=user_id)
    if error is not None:
        return fail(
            "ProjectRejected",
            (error or {}).get("message") or "Could not list portfolios",
            (error or {}).get("status") or 400,
        )

    projects = []
    for portfolio_id in portfolio_ids:
        portfolio_name = _entity_name(auth, "portfolio", portfolio_id=portfolio_id)
        if portfolio_name is None:
            continue
        org_ids, error = _rel_ids(auth, "portfolio:org", portfolio_id=portfolio_id)
        if error is not None:
            return fail(
                "ProjectRejected",
                (error or {}).get("message") or "Could not list orgs",
                (error or {}).get("status") or 400,
            )
        extensions = _installed_handles(auth, portfolio_id)
        for org_id in org_ids:
            org_name = _entity_name(
                auth, "org", portfolio_id=portfolio_id, org_id=org_id
            )
            if org_name is None:
                continue
            projects.append({
                "projectId": portfolio_id + "-" + org_id,
                "portfolioId": portfolio_id,
                "orgId": org_id,
                "name": org_name or portfolio_name,
                "extensions": extensions,
            })
    return {"projects": projects}, 200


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


def assign_extension(auth, schd, user_id, project_id, handle):
    """Install one extension on the project's portfolio and grant it to the org.

    The Admin team created with the portfolio receives the extension, its
    roles, and the org. data and schd are the extensions this deployment ships.
    """
    chosen = str(handle or "").strip().lower()
    if chosen not in PROJECT_EXTENSIONS:
        return fail("InvalidExtension", "Choose data or schd", 400)
    parsed = parse_project_id(project_id)
    if parsed is None:
        return fail("InvalidProject", "projectId must be <portfolio>-<org>", 400)
    if not user_id:
        return fail("Unauthorized", "Unauthorized", 403)
    portfolio_id, org_id = parsed
    owner = auth.require_portfolio_owner(user_id, portfolio_id)
    if not owner or not owner.get("success"):
        return fail(
            "Unauthorized",
            (owner or {}).get("message") or "Unauthorized",
            (owner or {}).get("status") or 403,
        )

    ran = schd.direct_run(chosen + "/" + chosen + "_onboardings", {"portfolio": portfolio_id})
    body, status = ran if isinstance(ran, tuple) and len(ran) == 2 else (ran, 200)
    if not isinstance(status, int) or status >= 400:
        return fail("ExtensionRejected", _handler_message(body), status if isinstance(status, int) else 400)

    found = auth.find_installable_by_handle(portfolio_id, chosen)
    document = (found or {}).get("document") or {}
    entity_id = document.get("_id")
    if not entity_id:
        return fail("ExtensionRejected", "The extension is not on the portfolio yet", 500)

    teams = auth.core_teams_for_member(portfolio_id, user_id)
    if not teams or not teams.get("success"):
        return fail(
            "ExtensionRejected",
            (teams or {}).get("message") or "Could not find the admin team",
            (teams or {}).get("status") or 400,
        )
    admin = ((teams.get("document") or {}).get("admin") or {}).get("team_id")
    if not admin:
        return fail("ExtensionRejected", "The admin team was not found", 500)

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
    linked = auth.assign_team_tool_orgs(**grant, org_id=org_id)
    if not linked or not linked.get("success"):
        return fail(
            "ExtensionRejected",
            (linked or {}).get("message") or "Could not grant the extension to the project",
            (linked or {}).get("status") or 400,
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
    return {"projectId": portfolio_id + "-" + org_id, "handle": chosen}, 200
