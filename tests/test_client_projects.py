"""High-level project list and extension assignment."""
from __future__ import annotations

import unittest

from renglo_api.client.projects import assign_extension, list_projects


class _Auth:
    def __init__(self):
        self.rels = {
            ("user:portfolio", "user1"): ["porta"],
            ("portfolio:org", "porta"): ["orga", "orgb"],
        }
        self.names = {
            ("portfolio", "porta"): "Alpha",
            ("org", "porta", "orga"): "Alpha",
            ("org", "porta", "orgb"): "Beta",
        }
        self.installed = {("porta", "data")}
        self.owner = True
        self.grants = []

    def list_rel(self, reltype, **kwargs):
        if reltype == "user:portfolio":
            key = (reltype, kwargs["user_id"])
        else:
            key = (reltype, kwargs["portfolio_id"])
        ids = self.rels.get(key, [])
        return {
            "success": True,
            "document": {"items": [{"rel": item} for item in ids]},
            "status": 200,
        }

    def get_entity(self, entity_type, **kwargs):
        if entity_type == "portfolio":
            name = self.names.get(("portfolio", kwargs["portfolio_id"]))
        else:
            name = self.names.get(("org", kwargs["portfolio_id"], kwargs["org_id"]))
        if name is None:
            return {"success": False, "status": 404}
        return {"success": True, "document": {"name": name}, "status": 200}

    def find_installable_by_handle(self, portfolio_id, handle):
        if (portfolio_id, handle) not in self.installed:
            return None
        return {
            "kind": "extension",
            "document": {"_id": handle + "-id", "handle": handle, "roles": ["viewer"]},
        }

    def require_portfolio_owner(self, user_id, portfolio_id):
        if self.owner and user_id == "user1" and portfolio_id == "porta":
            return {"success": True, "status": 200}
        return {"success": False, "message": "Unauthorized", "status": 403}

    def core_teams_for_member(self, portfolio_id, user_id):
        return {
            "success": True,
            "status": 200,
            "document": {"admin": {"team_id": "team-admin", "name": "Alpha Admin"}},
        }

    def assign_team_tools(self, **kwargs):
        self.grants.append(("tool", kwargs))
        return {"success": True, "status": 200}

    def assign_team_tool_orgs(self, **kwargs):
        self.grants.append(("org", kwargs))
        return {"success": True, "status": 200}

    def assign_team_tool_roles(self, **kwargs):
        self.grants.append(("role", kwargs))
        return {"success": True, "status": 200}


class _Schd:
    def __init__(self):
        self.calls = []

    def direct_run(self, handler, payload):
        self.calls.append((handler, payload))
        return [{"success": True}], 200


class ProjectListTests(unittest.TestCase):
    def test_projects_come_from_ownership_and_org_rels(self):
        body, status = list_projects(_Auth(), "user1")
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["projectId"] for item in body["projects"]],
            ["porta-orga", "porta-orgb"],
        )
        self.assertEqual(body["projects"][0]["name"], "Alpha")
        self.assertEqual(body["projects"][0]["extensions"], ["data"])
        self.assertEqual(body["projects"][1]["name"], "Beta")

    def test_a_caller_without_an_id_is_rejected(self):
        body, status = list_projects(_Auth(), "")
        self.assertEqual(status, 403)
        self.assertFalse(body["success"])


class ExtensionAssignmentTests(unittest.TestCase):
    def test_schd_is_installed_and_granted_to_the_admin_team(self):
        auth = _Auth()
        schd = _Schd()
        auth.installed.add(("porta", "schd"))
        body, status = assign_extension(auth, schd, "user1", "porta-orga", "schd")
        self.assertEqual(status, 200)
        self.assertEqual(body["handle"], "schd")
        self.assertEqual(schd.calls, [("schd/schd_onboardings", {"portfolio": "porta"})])
        kinds = [item[0] for item in auth.grants]
        self.assertEqual(kinds, ["tool", "org", "role"])
        self.assertEqual(auth.grants[1][1]["org_id"], "orga")
        self.assertEqual(auth.grants[2][1]["role_id"], "viewer")

    def test_a_non_owner_does_not_install(self):
        auth = _Auth()
        auth.owner = False
        schd = _Schd()
        body, status = assign_extension(auth, schd, "user1", "porta-orga", "data")
        self.assertEqual(status, 403)
        self.assertFalse(body["success"])
        self.assertEqual(schd.calls, [])

    def test_an_unknown_handle_is_rejected(self):
        body, status = assign_extension(_Auth(), _Schd(), "user1", "porta-orga", "breakdown")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "InvalidExtension")
