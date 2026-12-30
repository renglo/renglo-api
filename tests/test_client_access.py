"""Grants, the access model, and the guards around documents and contracts."""
from __future__ import annotations

import inspect
import unittest
from unittest.mock import MagicMock, patch

from flask import Blueprint, Flask

from renglo_api.client.documents import authorize_documents
from renglo_api.client.groups import contract_access
from renglo_api.client.policies import get_access_model, grant, list_grants, migrate_access_model, revoke, set_mode
from renglo_api.client.projects import assign_extension, create_app
from renglo_api.legacy_guard import install_legacy_guard
from test_client_policies import _Auth, _ok, _refusal


class Auth(_Auth):
    def require_portfolio_owner(self, user_id, portfolio_id):
        return _ok() if user_id in self.owners else _refusal("Unauthorized", 403)

    def _caller_in_portfolio(self, user_id, portfolio_id):
        return user_id == "member"

    def get_entity(self, entity_type, **kwargs):
        found = super().get_entity(entity_type, **kwargs)
        if found["success"]:
            found["document"]["access_model"] = "policy"
        return found

    def create_governed_portfolio(self, name, user_id):
        return {**_ok({"_id": "new"}), "defaults": {"team_id": "t1", "policy_id": "p1"}}

    def list_grants(self, portfolio_id, team_id, user_id=None):
        return _ok([{"team_id": team_id, "namespace": "_app", "org_id": "_all"}])

    def grant_namespace(self, portfolio_id, team_id, namespace, org_id, user_id=None):
        if namespace != "_app":
            return _refusal(f"Extension '{namespace}' cannot be granted", 404)
        return _ok({"team_id": team_id, "namespace": namespace, "org_id": org_id})

    def revoke_namespace(self, portfolio_id, team_id, namespace, org_id, user_id=None):
        return _ok() if org_id == "_all" else _refusal("Grant not found", 404)

    def get_access_model(self, portfolio_id, user_id=None):
        return _ok({"access_model": "legacy"})

    def migrate_to_policy_access(self, portfolio_id, user_id=None):
        if user_id != "owner":
            return _refusal("Unauthorized", 403)
        return {**_ok({"access_model": "policy"}), "defaults": {"team_id": "t1", "policy_id": "p1"}}

    def set_policy_mode(self, portfolio_id, mode, user_id=None):
        return _refusal("This portfolio always enforces policies", 409, code="mode_locked")


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.auth = Auth()

    def test_create_app_reports_defaults(self):
        self.assertEqual(create_app(self.auth, "owner", "A"), (
            {"appId": "new", "name": "A", "defaults": {"groupId": "t1", "policyId": "p1"}}, 201))

    def test_grants(self):
        view = {"groupId": "t1", "extension": "_app", "instanceId": "all"}
        self.assertEqual(list_grants(self.auth, "maint", "porta", "t1"), ({"grants": [view]}, 200))
        self.assertEqual(grant(self.auth, "owner", "porta", "t1", "_app", "all"), (view, 200))
        self.assertEqual(revoke(self.auth, "owner", "porta", "t1", "_app", "all"), ({**view, "revoked": True}, 200))
        self.assertEqual(grant(self.auth, "owner", "porta", "t1", "x", "all")[0]["error"]["type"], "ExtensionNotFound")
        self.assertEqual(revoke(self.auth, "owner", "porta", "t1", "_app", "o1")[0]["error"]["type"], "GrantNotFound")
        self.assertEqual(grant(self.auth, "bob", "porta", "t1", "_app", "all")[0]["error"]["type"], "AppNotFound")

    def test_access_model(self):
        self.assertEqual(get_access_model(self.auth, "owner", "porta"), ({"accessModel": "legacy"}, 200))
        body, status = migrate_access_model(self.auth, "owner", "porta")
        self.assertEqual((status, body["accessModel"], body["defaults"]["groupId"]), (200, "policy", "t1"))
        self.assertEqual(migrate_access_model(self.auth, "maint", "porta")[1], 403)
        self.assertEqual(set_mode(self.auth, "owner", "porta", {"mode": "off"})[0]["error"]["type"], "ModeLocked")
        self.assertEqual(assign_extension(self.auth, None, "owner", "porta", "data")[1], 409)

    def test_contract_access(self):
        self.assertIsNone(contract_access(self.auth, "maint", "porta", write=True))
        self.assertIsNone(contract_access(self.auth, "member", "porta", write=False))
        self.assertEqual(contract_access(self.auth, "member", "porta", write=True)[1], 404)
        self.assertEqual(contract_access(self.auth, "bob", "porta", write=False)[1], 404)

    def test_document_guard(self):
        data = MagicMock()
        data.authorize_collection.return_value = _refusal("Access denied", 403)
        self.assertEqual(authorize_documents(data, "a", "o", "s", "post")[1], 403)
        data.authorize_collection.return_value = _ok()
        self.assertIsNone(authorize_documents(data, "a", "o", "s", "post"))


class LegacyGuardTests(unittest.TestCase):
    def setUp(self):
        auth = MagicMock()
        auth.is_policy_governed.side_effect = lambda item: item == "new"
        auth.team_is_policy_governed.side_effect = lambda item: item == "tnew"
        self.auth = auth
        app = Flask("guard")
        legacy = Blueprint("app_auth", "legacy")
        legacy.add_url_rule("/d/<portfolio>", "d", lambda portfolio: "ok")
        legacy.add_url_rule("/o/<portfolio_org_id>", "o", lambda portfolio_org_id: "ok")
        legacy.add_url_rule("/t/<team_id>", "t", lambda team_id: "ok")
        legacy.add_url_rule("/b", "b", lambda: "ok", methods=["POST"])
        client = Blueprint("app_client", "client")
        client.add_url_rule("/v1/<app_id>", "c", lambda app_id: "ok")
        app.register_blueprint(legacy)
        app.register_blueprint(client)
        install_legacy_guard(app, lambda: auth)
        self.http = app.test_client()

    def test_governed_apps_are_refused_on_legacy_routes(self):
        for path in ("/d/new", "/o/new-o1", "/t/tnew", "/d/old?portfolio=new"):
            self.assertEqual(self.http.get(path).status_code, 403, path)
        self.assertEqual(self.http.post("/b", json={"input": {"team_id": "tnew"}}).status_code, 403)
        self.assertEqual(self.http.get("/d/old").status_code, 200)
        self.assertEqual(self.http.get("/v1/new").status_code, 200)

    def test_a_storage_failure_refuses(self):
        self.auth.is_policy_governed.side_effect = RuntimeError("down")
        self.assertEqual(self.http.get("/d/old").status_code, 503)


class RouteGuardTests(unittest.TestCase):
    def test_every_contract_and_document_route_is_guarded(self):
        from renglo_api.routes import client_routes

        app = Flask("routes")
        app.renglo_config = {}
        with patch.object(client_routes, "DataController"), patch.object(
            client_routes, "AuthController"
        ), patch.object(client_routes, "BlueprintController"), patch.object(client_routes, "SchdController"):
            app.register_blueprint(client_routes.app_client)
        checked = 0
        for rule in app.url_map.iter_rules():
            if rule.rule.startswith("/v1/"):
                inspect.signature(app.view_functions[rule.endpoint]).bind(**dict.fromkeys(rule.arguments, "x"))
            if any(part in rule.rule for part in ("/contracts/", "/data-types", "/documents/")):
                view = app.view_functions[rule.endpoint]
                while hasattr(view, "__wrapped__") and "guard" not in view.__code__.co_qualname:
                    view = view.__wrapped__
                self.assertIn("guard", view.__code__.co_qualname, rule.rule)
                checked += 1
        self.assertEqual(checked, 30)


if __name__ == "__main__":
    unittest.main()
