"""Policies through the client API: the shapes, the words, and who may call."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from renglo_api.client.groups import list_groups
from renglo_api.client.policies import (
    attach_policy,
    create_policy,
    delete_policy,
    detach_policy,
    explain,
    get_mode,
    get_policy,
    instantiate_template,
    list_group_policies,
    list_policies,
    list_policy_groups,
    list_templates,
    set_mode,
    update_policy,
)

STATEMENT = {"effect": "allow", "subject": "handler:schd/*", "actions": ["handler:run"]}


def _refusal(message, status, **extra):
    return {"success": False, "message": message, "status": status, **extra}


def _ok(document=None, status=200):
    return {"success": True, "status": status, "document": document}


class _Auth:
    """The AuthController surface the handlers call, with its refusals."""

    def __init__(self):
        self.owners = {"owner"}
        self.managers = {"owner", "maint"}
        self.portfolios = {"porta"}
        self.calls = []

    def require_portfolio_manager(self, user_id, portfolio_id):
        if user_id in self.managers and portfolio_id in self.portfolios:
            return _ok()
        return _refusal("Unauthorized", 403)

    def get_entity(self, entity_type, **kwargs):
        if entity_type == "portfolio" and kwargs["portfolio_id"] in self.portfolios:
            return _ok({"name": "Family"})
        return _refusal("Entity not found", 404)

    def _record(self, *call):
        self.calls.append(call)

    def list_policies(self, portfolio_id, user_id=None):
        self._record("list", user_id)
        return _ok([{
            "policy_id": "p1", "name": "Staff", "description": "d", "version": 2,
            "origin": {"extension": "schd", "template": "staff", "template_version": "abc"},
            "diverged": True, "statements": [STATEMENT], "added": "a", "modified": "m",
        }])

    def create_policy(self, portfolio_id, name, statements, description="", user_id=None):
        self._record("create", name, statements, description, user_id)
        if name == "Broken":
            return _refusal("Policy is not valid", 400, problems=[
                {"path": "policy.statements[0]", "message": "'effect' must be one of allow, deny", "level": "error"},
                {"path": "policy.statements[1]", "message": "an org is named here", "level": "warning"},
            ])
        return _ok({
            "policy_id": "p2", "name": name, "description": description, "version": 1,
            "origin": {"author": user_id}, "diverged": False, "statements": statements,
            "added": "a", "modified": "a",
        }, 201)

    def get_policy(self, portfolio_id, policy_id, user_id=None):
        if policy_id != "p1":
            return _refusal("Policy not found", 404)
        return _ok(self.list_policies(portfolio_id, user_id)["document"][0])

    def update_policy(self, portfolio_id, policy_id, name=None, description=None, statements=None, user_id=None):
        self._record("update", policy_id, name, description, statements)
        if policy_id != "p1":
            return _refusal("Policy not found", 404)
        return _ok({"policy_id": "p1", "name": name or "Staff", "version": 3, "origin": {"author": "x"},
                    "statements": statements or []})

    def delete_policy(self, portfolio_id, policy_id, user_id=None):
        self._record("delete", policy_id)
        if policy_id == "busy":
            return _refusal("Policy is attached to a team. Detach it first", 409, teams=["t1", "t2"])
        if policy_id != "p1":
            return _refusal("Policy not found", 404)
        return _ok()

    def list_policy_templates(self, portfolio_id, user_id=None):
        return _ok([{"extension": "schd", "template": "staff", "description": "Staff", "statements": [STATEMENT]}])

    def instantiate_policy_template(self, portfolio_id, extension, template, name=None, user_id=None):
        self._record("instantiate", extension, template, name)
        if extension != "schd":
            return _refusal("Extension is not installed in this portfolio", 404)
        if template != "staff":
            return _refusal("Template not found", 404)
        return _ok({
            "policy_id": "p3", "name": name or "schd: staff", "version": 1,
            "origin": {"extension": "schd", "template": "staff", "template_version": "abc"},
            "statements": [STATEMENT],
        }, 200)

    def get_team(self, portfolio_id, team_id, user_id=None):
        if team_id in ("t1", "t2"):
            return _ok({"team_id": team_id})
        return _refusal("Team not found", 404)

    def list_policy_attachments(self, portfolio_id, policy_id=None, team_id=None, user_id=None):
        self._record("attachments", policy_id, team_id)
        return _ok([
            {"team_id": "t1", "policy_id": "p1", "org_id": "org-1"},
            {"team_id": "t1", "policy_id": "p1", "org_id": "_all"},
        ])

    def attach_policy(self, portfolio_id, team_id, policy_id, org_id, user_id=None):
        self._record("attach", team_id, policy_id, org_id)
        if team_id != "t1":
            return _refusal("Team not found", 404)
        if policy_id != "p1":
            return _refusal("Policy not found", 404)
        if org_id == "org-9":
            return _refusal("Org not found", 404)
        if org_id == "org-2":
            return _refusal("The team does not hold extension 'schd' in this org", 409)
        return _ok({"team_id": team_id, "policy_id": policy_id, "org_id": org_id})

    def detach_policy(self, portfolio_id, team_id, policy_id, org_id, user_id=None):
        self._record("detach", team_id, policy_id, org_id)
        if org_id == "org-2":
            return _refusal("Policy is not attached in this org", 404)
        return _ok()

    def get_policy_mode(self, portfolio_id, user_id=None):
        return _ok({"mode": "shadow"})

    def set_policy_mode(self, portfolio_id, mode, user_id=None):
        self._record("mode", mode, user_id)
        if user_id not in self.owners:
            return _refusal("Unauthorized", 403)
        return _ok({"mode": mode})

    def explain_access(self, portfolio_id, org_id, subject, action, target_user_id=None, user_id=None):
        self._record("explain", org_id, subject, action, target_user_id)
        if target_user_id == "nobody":
            return _refusal("The user is not on this portfolio", 404)
        return _ok({
            "allowed": False, "reason": "deny_statement", "mode": "shadow", "user_id": target_user_id or user_id,
            "request": {"portfolio": portfolio_id, "org": org_id, "subject": "irn:res:handler:porta:o1:schd/x", "action": action},
            "matched": [{
                "team_id": "t1", "policy_id": "p1", "attachment_org": "_all", "policy_name": "Staff",
                "sid": "no", "effect": "deny", "subject": "handler:schd/x", "actions": ["handler:run"],
            }],
            "skipped": [{"team_id": "t2", "policy_id": "p1", "attachment_org": "o9", "reason": "other_org"}],
            "dropped": [{
                "team_id": "t1", "policy_id": "p4", "attachment_org": "o1", "policy_name": "Odd", "sid": "",
                "reason": "subject is outside extension 'schd'",
            }],
        })


class ReadTests(unittest.TestCase):
    def test_a_policy_has_the_client_shape(self):
        body, status = list_policies(_Auth(), "owner", "porta")
        self.assertEqual(status, 200)
        self.assertEqual(body["policies"], [{
            "policyId": "p1",
            "name": "Staff",
            "description": "d",
            "version": 2,
            "origin": {"extension": "schd", "template": "staff", "templateVersion": "abc"},
            "diverged": True,
            "statements": [STATEMENT],
            "added": "a",
            "modified": "m",
        }])

    def test_an_authored_policy_shows_its_author(self):
        body, status = create_policy(_Auth(), "maint", "porta", {"name": " Mine ", "statements": [STATEMENT], "description": "x"})
        self.assertEqual(status, 201)
        self.assertEqual(body["origin"], {"author": "maint"})
        self.assertEqual(body["policyId"], "p2")

    def test_get_and_missing(self):
        self.assertEqual(get_policy(_Auth(), "owner", "porta", "p1")[1], 200)
        body, status = get_policy(_Auth(), "owner", "porta", "zzz")
        self.assertEqual((status, body["error"]["type"]), (404, "PolicyNotFound"))

    def test_templates(self):
        body, status = list_templates(_Auth(), "owner", "porta")
        self.assertEqual(status, 200)
        self.assertEqual(body["templates"][0]["extension"], "schd")


class WriteTests(unittest.TestCase):
    def test_a_bad_policy_comes_back_with_its_problems(self):
        body, status = create_policy(_Auth(), "owner", "porta", {"name": "Broken", "statements": [{}]})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "InvalidPolicy")
        problems = body["error"]["problems"]
        self.assertEqual(problems[0]["path"], "policy.statements[0]")
        self.assertEqual(problems[1]["level"], "warning")
        self.assertIn("instance", problems[1]["message"])
        self.assertNotIn(" org ", problems[1]["message"])

    def test_the_body_is_checked_before_the_library_is_called(self):
        auth = _Auth()
        for data, message in (
            ("nope", "must be an object"),
            ({"statements": [STATEMENT]}, "name is required"),
            ({"name": "x"}, "must be a list"),
            ({"name": "x", "statements": "no"}, "must be a list"),
            ({"name": "x", "statements": [], "color": 1}, "Unknown field 'color'"),
            ({"name": 5, "statements": []}, "name is required"),
        ):
            body, status = create_policy(auth, "owner", "porta", data)
            self.assertEqual(status, 400, data)
            self.assertIn(message, body["message"])
        self.assertEqual(auth.calls, [])

    def test_an_update_passes_only_what_was_sent(self):
        auth = _Auth()
        body, status = update_policy(auth, "owner", "porta", "p1", {"name": "Crew"})
        self.assertEqual(status, 200)
        self.assertEqual(auth.calls[-1], ("update", "p1", "Crew", None, None))
        update_policy(auth, "owner", "porta", "p1", {"statements": [STATEMENT]})
        self.assertEqual(auth.calls[-1], ("update", "p1", None, None, [STATEMENT]))
        self.assertEqual(update_policy(auth, "owner", "porta", "p1", {})[1], 400)
        self.assertEqual(update_policy(auth, "owner", "porta", "zzz", {"name": "a"})[1], 404)

    def test_delete_and_a_policy_still_in_use(self):
        self.assertEqual(delete_policy(_Auth(), "owner", "porta", "p1")[0], {"policyId": "p1", "deleted": True})
        body, status = delete_policy(_Auth(), "owner", "porta", "busy")
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["type"], "PolicyInUse")
        self.assertEqual(body["error"]["groups"], ["t1", "t2"])
        self.assertIn("group", body["message"])
        self.assertNotIn("team", body["message"])

    def test_instantiating_a_template(self):
        auth = _Auth()
        body, status = instantiate_template(auth, "owner", "porta", "schd", "staff", {"name": "Crew"})
        self.assertEqual(status, 201)
        self.assertEqual(body["origin"]["extension"], "schd")
        self.assertEqual(auth.calls[-1], ("instantiate", "schd", "staff", "Crew"))
        instantiate_template(auth, "owner", "porta", "schd", "staff")
        self.assertEqual(auth.calls[-1], ("instantiate", "schd", "staff", None))
        for extension, template, error_type in (("data", "staff", "ExtensionNotFound"), ("schd", "x", "TemplateNotFound")):
            body, status = instantiate_template(auth, "owner", "porta", extension, template)
            self.assertEqual((status, body["error"]["type"]), (404, error_type))
        self.assertEqual(instantiate_template(auth, "owner", "porta", "schd", "staff", {"name": " "})[1], 400)


class AttachmentTests(unittest.TestCase):
    def test_all_is_the_public_word_for_every_instance(self):
        auth = _Auth()
        body, status = attach_policy(auth, "owner", "porta", "t1", "p1", "all")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"groupId": "t1", "policyId": "p1", "instanceId": "all"})
        self.assertEqual(auth.calls[-1], ("attach", "t1", "p1", "_all"))
        attach_policy(auth, "owner", "porta", "t1", "p1", "org-1")
        self.assertEqual(auth.calls[-1], ("attach", "t1", "p1", "org-1"))

    def test_the_library_spelling_is_not_accepted(self):
        body, status = attach_policy(_Auth(), "owner", "porta", "t1", "p1", "_all")
        self.assertEqual((status, body["error"]["type"]), (400, "InvalidInstance"))
        self.assertEqual(attach_policy(_Auth(), "owner", "porta", "t1", "p1", " ")[1], 400)

    def test_attach_errors(self):
        auth = _Auth()
        cases = (
            (("zzz", "p1", "org-1"), 404, "GroupNotFound"),
            (("t1", "zzz", "org-1"), 404, "PolicyNotFound"),
            (("t1", "p1", "org-9"), 404, "InstanceNotFound"),
            (("t1", "p1", "org-2"), 409, "GroupLacksExtension"),
        )
        for args, status, error_type in cases:
            body, code = attach_policy(auth, "owner", "porta", *args)
            self.assertEqual((code, body["error"]["type"]), (status, error_type), args)
        body, _ = attach_policy(auth, "owner", "porta", "t1", "p1", "org-2")
        self.assertIn("group", body["message"])
        self.assertIn("instance", body["message"])

    def test_detach(self):
        body, status = detach_policy(_Auth(), "owner", "porta", "t1", "p1", "all")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"groupId": "t1", "policyId": "p1", "instanceId": "all", "detached": True})
        body, status = detach_policy(_Auth(), "owner", "porta", "t1", "p1", "org-2")
        self.assertEqual((status, body["error"]["type"]), (404, "AttachmentNotFound"))

    def test_listing_by_policy_and_by_group(self):
        auth = _Auth()
        body, status = list_policy_groups(auth, "owner", "porta", "p1")
        self.assertEqual(status, 200)
        self.assertEqual(
            body["attachments"],
            [
                {"groupId": "t1", "policyId": "p1", "instanceId": "org-1"},
                {"groupId": "t1", "policyId": "p1", "instanceId": "all"},
            ],
        )
        self.assertEqual(auth.calls[-1], ("attachments", "p1", None))
        list_group_policies(auth, "owner", "porta", "t1")
        self.assertEqual(auth.calls[-1], ("attachments", None, "t1"))
        self.assertEqual(list_group_policies(auth, "owner", "porta", "zzz")[0]["error"]["type"], "GroupNotFound")
        self.assertEqual(list_policy_groups(auth, "owner", "porta", "zzz")[0]["error"]["type"], "PolicyNotFound")


class ModeAndExplainTests(unittest.TestCase):
    def test_the_mode(self):
        self.assertEqual(get_mode(_Auth(), "maint", "porta"), ({"mode": "shadow"}, 200))
        self.assertEqual(set_mode(_Auth(), "owner", "porta", {"mode": "enforce"}), ({"mode": "enforce"}, 200))

    def test_a_maintainer_cannot_set_it(self):
        body, status = set_mode(_Auth(), "maint", "porta", {"mode": "enforce"})
        self.assertEqual((status, body["error"]["type"]), (403, "Unauthorized"))

    def test_a_bad_mode_never_reaches_the_library(self):
        auth = _Auth()
        for data in ({"mode": "loud"}, {}, None, "off"):
            body, status = set_mode(auth, "owner", "porta", data)
            self.assertEqual((status, body["error"]["type"]), (400, "InvalidMode"))
        self.assertEqual(auth.calls, [])

    def test_explain_uses_the_client_words(self):
        auth = _Auth()
        body, status = explain(auth, "owner", "porta", {
            "instanceId": "all", "subject": "handler:schd/x", "action": "handler:run", "userId": "alice",
        })
        self.assertEqual(status, 200)
        self.assertEqual(auth.calls[-1], ("explain", "_all", "handler:schd/x", "handler:run", "alice"))
        self.assertFalse(body["allowed"])
        self.assertEqual(body["reason"], "deny_statement")
        self.assertEqual(body["userId"], "alice")
        self.assertEqual(body["request"]["instanceId"], "all")
        self.assertEqual(body["matched"][0], {
            "groupId": "t1", "policyId": "p1", "instanceId": "all", "policyName": "Staff",
            "sid": "no", "effect": "deny", "subject": "handler:schd/x", "actions": ["handler:run"],
        })
        self.assertEqual(body["skipped"][0], {"groupId": "t2", "policyId": "p1", "instanceId": "o9", "reason": "other_instance"})
        self.assertEqual(body["dropped"][0]["policyName"], "Odd")

    def test_explain_needs_the_whole_request_and_a_known_user(self):
        auth = _Auth()
        for data in (None, {}, {"instanceId": "o1", "subject": "handler:schd/x"}):
            self.assertEqual(explain(auth, "owner", "porta", data)[1], 400)
        body, status = explain(auth, "owner", "porta", {
            "instanceId": "o1", "subject": "handler:schd/x", "action": "handler:run", "userId": "nobody",
        })
        self.assertEqual((status, body["error"]["type"]), (404, "UserNotFound"))


class WhoMayCallTests(unittest.TestCase):
    def test_an_outsider_is_told_the_app_does_not_exist(self):
        auth = _Auth()
        for call in (
            lambda: list_policies(auth, "bob", "porta"),
            lambda: create_policy(auth, "bob", "porta", {"name": "x", "statements": []}),
            lambda: get_policy(auth, "bob", "porta", "p1"),
            lambda: update_policy(auth, "bob", "porta", "p1", {"name": "x"}),
            lambda: delete_policy(auth, "bob", "porta", "p1"),
            lambda: list_templates(auth, "bob", "porta"),
            lambda: instantiate_template(auth, "bob", "porta", "schd", "staff"),
            lambda: list_policy_groups(auth, "bob", "porta", "p1"),
            lambda: list_group_policies(auth, "bob", "porta", "t1"),
            lambda: attach_policy(auth, "bob", "porta", "t1", "p1", "all"),
            lambda: detach_policy(auth, "bob", "porta", "t1", "p1", "all"),
            lambda: get_mode(auth, "bob", "porta"),
            lambda: set_mode(auth, "bob", "porta", {"mode": "off"}),
            lambda: explain(auth, "bob", "porta", {}),
        ):
            body, status = call()
            self.assertEqual(status, 404)
            self.assertEqual(body["error"]["type"], "AppNotFound")
        self.assertEqual(auth.calls, [])

    def test_a_missing_caller_is_unauthorized(self):
        body, status = list_policies(_Auth(), "", "porta")
        self.assertEqual((status, body["error"]["type"]), (403, "Unauthorized"))

    def test_an_unknown_app_is_not_found_for_the_owner_too(self):
        body, status = list_policies(_Auth(), "owner", "other")
        self.assertEqual((status, body["error"]["type"]), (404, "AppNotFound"))

    def test_groups_still_work_beside_policies(self):
        self.assertEqual(list_groups.__module__, "renglo_api.client.groups")


class RouteTests(unittest.TestCase):
    def test_every_policy_route_is_registered(self):
        from flask import Flask

        from renglo_api.routes import client_routes

        app = Flask("routes")
        app.renglo_config = {}
        with patch.object(client_routes, "DataController"), patch.object(
            client_routes, "AuthController"
        ), patch.object(client_routes, "BlueprintController"), patch.object(client_routes, "SchdController"):
            app.register_blueprint(client_routes.app_client)
        base = "/v1/apps/<string:app_id>/authorization"
        have = {
            (method, rule.rule.replace(base, ""))
            for rule in app.url_map.iter_rules()
            for method in rule.methods - {"HEAD", "OPTIONS"}
            if rule.rule.startswith(base)
        }
        group = "/groups/<string:group_id>/policies"
        want = {
            ("GET", "/policies"),
            ("POST", "/policies"),
            ("GET", "/policies/<string:policy_id>"),
            ("PATCH", "/policies/<string:policy_id>"),
            ("DELETE", "/policies/<string:policy_id>"),
            ("GET", "/policies/<string:policy_id>/attachments"),
            ("GET", "/policy-templates"),
            ("POST", "/policy-templates/<string:extension>/<string:template>/instances"),
            ("GET", group),
            ("PUT", group + "/<string:policy_id>/instances/<string:instance_id>"),
            ("DELETE", group + "/<string:policy_id>/instances/<string:instance_id>"),
            ("GET", "/policy-mode"),
            ("PUT", "/policy-mode"),
            ("POST", "/explain"),
        }
        self.assertEqual(want - have, set())
        self.assertFalse([item for item in have if "role" in item[1]])


if __name__ == "__main__":
    unittest.main()
