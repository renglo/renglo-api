"""Apps, instances, and extension assignment."""
from __future__ import annotations

import unittest

from renglo_api.client.projects import (
    assign_extension,
    create_app,
    create_instance,
    delete_instance,
    delete_portfolio,
    get_app,
    get_instance,
    list_apps,
    list_instances,
    rename_instance,
    update_app,
)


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


class AppListTests(unittest.TestCase):
    def test_apps_come_from_ownership_and_instances_from_org_rels(self):
        auth = _Auth()
        body, status = list_apps(auth, "user1")
        self.assertEqual(status, 200)
        self.assertEqual(body["apps"], [{
            "appId": "porta",
            "name": "Alpha",
            "extensions": ["data"],
        }])
        instances, instance_status = list_instances(auth, "user1", "porta")
        self.assertEqual(instance_status, 200)
        self.assertEqual(
            [(item["instanceId"], item["name"]) for item in instances["instances"]],
            [("orga", "Alpha"), ("orgb", "Beta")],
        )

    def test_a_caller_without_an_id_is_rejected(self):
        body, status = list_apps(_Auth(), "")
        self.assertEqual(status, 403)
        self.assertFalse(body["success"])


class ExtensionAssignmentTests(unittest.TestCase):
    def test_schd_is_installed_on_the_app_and_granted_to_every_instance(self):
        auth = _Auth()
        schd = _Schd()
        auth.installed.add(("porta", "schd"))
        body, status = assign_extension(auth, schd, "user1", "porta", "schd")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"appId": "porta", "handle": "schd"})
        self.assertEqual(schd.calls, [("schd/schd_onboardings", {"portfolio": "porta"})])
        kinds = [item[0] for item in auth.grants]
        self.assertEqual(kinds, ["tool", "role", "org", "org"])
        self.assertEqual(auth.grants[1][1]["role_id"], "viewer")
        self.assertEqual(
            [item[1]["org_id"] for item in auth.grants if item[0] == "org"],
            ["orga", "orgb"],
        )

    def test_a_non_owner_does_not_install(self):
        auth = _Auth()
        auth.owner = False
        schd = _Schd()
        body, status = assign_extension(auth, schd, "user1", "porta", "data")
        self.assertEqual(status, 403)
        self.assertFalse(body["success"])
        self.assertEqual(schd.calls, [])

    def test_an_unknown_handle_is_rejected(self):
        body, status = assign_extension(_Auth(), _Schd(), "user1", "porta", "breakdown")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "InvalidExtension")


class _Directory:
    """Portfolios, orgs, and the rels that survive a soft delete."""

    def __init__(self):
        self.owner = True
        self.portfolios = {"porta": "Shell"}
        self.orgs = {("porta", "orga"): "Alpha", ("porta", "orgb"): "Beta"}
        self.links = {"porta": ["orga", "orgb"]}
        self.installed = {("porta", "data")}
        self.calls = []
        self.tags = {}
        self.preferences = {}
        self.org_tags = {}
        self.org_preferences = {}
        self._seq = 0

    def require_portfolio_owner(self, user_id, portfolio_id):
        if self.owner and user_id == "user1" and portfolio_id in self.portfolios:
            return {"success": True, "status": 200}
        return {"success": False, "message": "Unauthorized", "status": 403}

    def get_entity(self, entity_type, **kwargs):
        if entity_type == "portfolio":
            name = self.portfolios.get(kwargs["portfolio_id"])
            if name is None:
                return {"success": False, "status": 404}
            portfolio_id = kwargs["portfolio_id"]
            return {
                "success": True,
                "document": {
                    "name": name,
                    "tags": self.tags.get(portfolio_id, {}),
                    "preferences": self.preferences.get(portfolio_id, {}),
                },
                "status": 200,
            }
        name = self.orgs.get((kwargs["portfolio_id"], kwargs["org_id"]))
        if name is None:
            return {"success": False, "status": 404}
        key = (kwargs["portfolio_id"], kwargs["org_id"])
        return {
            "success": True,
            "document": {
                "name": name,
                "tags": self.org_tags.get(key, {}),
                "preferences": self.org_preferences.get(key, {}),
            },
            "status": 200,
        }

    def list_rel(self, reltype, **kwargs):
        if reltype != "portfolio:org":
            return {"success": False, "message": "unexpected rel", "status": 400}
        ids = self.links.get(kwargs["portfolio_id"], [])
        return {
            "success": True,
            "document": {"items": [{"rel": item} for item in ids]},
            "status": 200,
        }

    def update_entity(self, entity_type, **kwargs):
        self.calls.append(("update", entity_type, kwargs.get("payload")))
        payload = kwargs.get("payload") or {}
        if entity_type == "portfolio":
            portfolio_id = kwargs["portfolio_id"]
            if portfolio_id not in self.portfolios:
                return {"success": False, "message": "Nothing to update.", "status": 400}
            if "name" in payload:
                self.portfolios[portfolio_id] = payload["name"]
            if "tags" in payload:
                self.tags[portfolio_id] = payload["tags"]
            if "preferences" in payload:
                self.preferences[portfolio_id] = payload["preferences"]
            return {
                "success": True,
                "status": 200,
                "document": {
                    "name": self.portfolios[portfolio_id],
                    "tags": self.tags.get(portfolio_id, {}),
                    "preferences": self.preferences.get(portfolio_id, {}),
                },
            }
        key = (kwargs["portfolio_id"], kwargs["org_id"])
        if entity_type != "org" or key not in self.orgs:
            return {"success": False, "message": "Nothing to update.", "status": 400}
        if "name" in payload:
            self.orgs[key] = payload["name"]
        if "tags" in payload:
            self.org_tags[key] = payload["tags"]
        if "preferences" in payload:
            self.org_preferences[key] = payload["preferences"]
        return {
            "success": True,
            "status": 200,
            "document": {
                "name": self.orgs[key],
                "tags": self.org_tags.get(key, {}),
                "preferences": self.org_preferences.get(key, {}),
            },
        }

    def _funnel(self, entity_type, ident):
        return {
            "success": True,
            "status": 200,
            "document": [{"document": {"type": entity_type, "_id": ident}}],
        }

    def create_governed_portfolio(self, **kwargs):
        self._seq += 1
        portfolio_id = "p" + str(self._seq)
        self.calls.append(("portfolio", kwargs["name"]))
        self.portfolios[portfolio_id] = kwargs["name"]
        self.links[portfolio_id] = []
        return {
            "success": True,
            "status": 200,
            "document": {"type": "portfolio", "_id": portfolio_id, "name": kwargs["name"]},
        }

    def create_org_funnel(self, **kwargs):
        self._seq += 1
        org_id = "o" + str(self._seq)
        self.calls.append(("org", kwargs["portfolio_id"], kwargs["name"]))
        self.orgs[(kwargs["portfolio_id"], org_id)] = kwargs["name"]
        self.links.setdefault(kwargs["portfolio_id"], []).append(org_id)
        return self._funnel("org", org_id)

    def remove_org_funnel(self, **kwargs):
        self.calls.append(("delete-org", kwargs["org_id"]))
        self.orgs.pop((kwargs["portfolio_id"], kwargs["org_id"]), None)
        return {"success": True, "status": 200, "message": "Org deleted"}

    def remove_portfolio_funnel(self, **kwargs):
        self.calls.append(("delete-portfolio", kwargs["portfolio_id"]))
        self.portfolios.pop(kwargs["portfolio_id"], None)
        return {"success": True, "status": 200, "message": "Portfolio deleted"}

    def find_installable_by_handle(self, portfolio_id, handle):
        if (portfolio_id, handle) not in self.installed:
            return None
        return {"document": {"_id": handle + "-id", "handle": handle, "roles": ["viewer"]}}

class AppCreateTests(unittest.TestCase):
    def test_creating_an_app_opens_a_portfolio(self):
        auth = _Directory()
        body, status = create_app(auth, "user1", "Film app")
        self.assertEqual(status, 201)
        self.assertEqual(body, {"appId": "p1", "name": "Film app"})
        self.assertEqual(auth.calls, [("portfolio", "Film app")])
        self.assertEqual(auth.links["p1"], [])
        found, found_status = get_app(auth, "user1", "p1")
        self.assertEqual(found_status, 200)
        self.assertEqual(found["name"], "Film app")

    def test_update_changes_the_name_tags_and_preferences(self):
        auth = _Directory()
        body, status = update_app(auth, "user1", "porta", {
            "name": "Buildings",
            "tags": {"city": ["Paris"]},
            "preferences": {"language": "en"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "Buildings")
        self.assertEqual(body["tags"], {"city": ["Paris"]})
        self.assertEqual(body["preferences"], {"language": "en"})
        self.assertEqual(body["extensions"], ["data"])
        found, found_status = get_app(auth, "user1", "porta")
        self.assertEqual(found_status, 200)
        self.assertEqual(found["name"], "Buildings")
        self.assertEqual(found["tags"], {"city": ["Paris"]})
        self.assertEqual(found["preferences"], {"language": "en"})

    def test_a_name_change_leaves_tags_in_place(self):
        auth = _Directory()
        auth.tags["porta"] = {"city": ["Paris"]}
        body, status = update_app(auth, "user1", "porta", {"name": "Buildings"})
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "Buildings")
        self.assertEqual(body["tags"], {"city": ["Paris"]})
        found, _found_status = get_app(auth, "user1", "porta")
        self.assertEqual(found["tags"], {"city": ["Paris"]})

    def test_tags_must_be_an_object(self):
        body, status = update_app(_Directory(), "user1", "porta", {"tags": ["Paris"]})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "InvalidApp")

    def test_an_update_of_an_app_the_caller_does_not_own_is_hidden(self):
        auth = _Directory()
        auth.owner = False
        body, status = update_app(auth, "user1", "porta", {"name": "Buildings"})
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["type"], "AppNotFound")
        self.assertEqual(auth.calls, [])

    def test_movie_x_and_movie_y_are_instances_of_one_app(self):
        auth = _Directory()
        movie_x, status_x = create_instance(auth, "user1", "porta", "Movie X")
        movie_y, status_y = create_instance(auth, "user1", "porta", "Movie Y")
        self.assertEqual(status_x, 201)
        self.assertEqual(status_y, 201)
        self.assertEqual(movie_x["name"], "Movie X")
        self.assertEqual(movie_y["name"], "Movie Y")
        self.assertNotEqual(movie_x["instanceId"], movie_y["instanceId"])
        self.assertEqual(
            auth.calls,
            [("org", "porta", "Movie X"), ("org", "porta", "Movie Y")],
        )
        listed, listed_status = list_instances(auth, "user1", "porta")
        self.assertEqual(listed_status, 200)
        names = [item["name"] for item in listed["instances"]]
        self.assertIn("Movie X", names)
        self.assertIn("Movie Y", names)

    def test_an_instance_of_an_app_the_caller_does_not_own_is_hidden(self):
        auth = _Directory()
        auth.owner = False
        body, status = create_instance(auth, "user1", "porta", "Movie Y")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["type"], "InstanceNotFound")
        self.assertEqual(auth.calls, [])


class InstanceMaintenanceTests(unittest.TestCase):
    def test_rename_changes_the_instance_and_leaves_the_app(self):
        auth = _Directory()
        body, status = rename_instance(auth, "user1", "porta", "orga", {"name": "Movie X"})
        self.assertEqual(status, 200)
        self.assertEqual(body["instanceId"], "orga")
        self.assertEqual(body["name"], "Movie X")
        self.assertEqual(body["tags"], {})
        self.assertEqual(body["preferences"], {})
        self.assertEqual(auth.orgs[("porta", "orga")], "Movie X")
        self.assertEqual(auth.portfolios["porta"], "Shell")
        self.assertEqual(auth.calls, [("update", "org", {"name": "Movie X"})])

    def test_update_changes_instance_tags_and_preferences(self):
        auth = _Directory()
        body, status = rename_instance(auth, "user1", "porta", "orga", {
            "tags": {"city": ["Paris"]},
            "preferences": {"language": "en"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "Alpha")
        self.assertEqual(body["tags"], {"city": ["Paris"]})
        self.assertEqual(body["preferences"], {"language": "en"})
        found, found_status = get_instance(auth, "user1", "porta", "orga")
        self.assertEqual(found_status, 200)
        self.assertEqual(found["tags"], {"city": ["Paris"]})
        self.assertEqual(found["preferences"], {"language": "en"})
        self.assertEqual(auth.portfolios["porta"], "Shell")

    def test_deleting_one_instance_leaves_the_app(self):
        auth = _Directory()
        body, status = delete_instance(auth, "user1", "porta", "orga")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"instanceId": "orga", "deleted": True})
        self.assertNotIn(("porta", "orga"), auth.orgs)
        self.assertIn("porta", auth.portfolios)
        self.assertEqual(auth.calls, [("delete-org", "orga")])

    def test_deleting_the_last_instance_leaves_the_app(self):
        auth = _Directory()
        auth.orgs.pop(("porta", "orgb"))
        body, status = delete_instance(auth, "user1", "porta", "orga")
        self.assertEqual(status, 200)
        self.assertEqual(body["deleted"], True)
        self.assertNotIn("portfolioDeleted", body)
        self.assertIn("porta", auth.portfolios)
        self.assertEqual(auth.calls, [("delete-org", "orga")])

    def test_a_wrong_confirmation_name_deletes_nothing(self):
        auth = _Directory()
        body, status = delete_instance(auth, "user1", "porta", "orga", confirm_name="Nope")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "NameMismatch")
        self.assertIn(("porta", "orga"), auth.orgs)
        self.assertEqual(auth.calls, [])

    def test_deleting_a_portfolio_hides_its_orgs_first(self):
        auth = _Directory()
        body, status = delete_portfolio(auth, "user1", "porta", confirm_name="Shell")
        self.assertEqual(status, 200)
        self.assertEqual(body["orgsDeleted"], ["orga", "orgb"])
        self.assertEqual(auth.orgs, {})
        self.assertNotIn("porta", auth.portfolios)
        self.assertEqual(
            auth.calls,
            [("delete-org", "orga"), ("delete-org", "orgb"), ("delete-portfolio", "porta")],
        )

    def test_a_portfolio_delete_stops_before_any_org_when_the_name_is_wrong(self):
        auth = _Directory()
        body, status = delete_portfolio(auth, "user1", "porta", confirm_name="Other")
        self.assertEqual(status, 400)
        self.assertEqual(auth.calls, [])
        self.assertEqual(len(auth.orgs), 2)
