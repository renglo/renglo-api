"""Keep the legacy routes away from apps under the policy access model.

Those apps are served only by /v1. Many legacy routes predate policies and
some do not check access, so any legacy request that names such an app, or
one of its groups, is refused before the route runs.
"""

from __future__ import annotations

from flask import jsonify, request

_PORTFOLIO_KEYS = {"portfolio", "portfolio_id", "portfolioid", "app_id", "appid", "handle", "blueprint_handle"}
_TEAM_KEYS = {"team", "team_id", "teamid", "group_id", "groupid"}
_COMPOSED_KEYS = {"portfolio_org_id", "portfolio_team_id"}

def _collect(value, portfolios, teams, key=""):
    if isinstance(value, dict):
        for name, item in value.items():
            _collect(item, portfolios, teams, str(name).lower())
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect(item, portfolios, teams, key)
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if key in _PORTFOLIO_KEYS:
            portfolios.add(text)
        elif key in _TEAM_KEYS:
            teams.add(text)
        elif key in _COMPOSED_KEYS:
            head, _, tail = text.partition("-")
            portfolios.add(head)
            if key == "portfolio_team_id" and tail:
                teams.add(tail)


def names_governed_app(auth, view_args, query, body):
    portfolios, teams = set(), set()
    _collect(view_args, portfolios, teams)
    _collect(query, portfolios, teams)
    _collect(body, portfolios, teams)
    return any(auth.is_policy_governed(item) for item in sorted(portfolios)) or any(
        auth.team_is_policy_governed(item) for item in sorted(teams)
    )


def _refuse(message, status):
    return jsonify({"success": False, "message": message, "status": status}), status


def install_legacy_guard(app, controller):
    """``controller`` returns the AuthController to ask."""

    @app.before_request
    def refuse_governed_apps():
        if request.method == "OPTIONS" or not request.blueprint or request.blueprint == "app_client":
            return None
        view_args = dict(request.view_args or {})
        if request.blueprint != "app_blueprint":
            view_args.pop("handle", None)
        query = {key: request.args.getlist(key) for key in request.args}
        body = None
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.mimetype in ("multipart/form-data", "application/x-www-form-urlencoded"):
                body = {key: request.form.getlist(key) for key in request.form}
            else:
                body = request.get_json(force=True, silent=True)
        try:
            governed = names_governed_app(controller(), view_args, query, body)
        except Exception as exc:
            app.logger.error("Legacy guard could not check the request: %s", exc)
            return _refuse("Access could not be checked", 503)
        if governed:
            return _refuse("This app is available only through the /v1 API", 403)
        return None
