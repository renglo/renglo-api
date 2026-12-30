"""Groups and maintainers through the client API."""
from __future__ import annotations

import unittest

from renglo_api.client.groups import (
    add_member,
    create_group,
    delete_group,
    get_group,
    list_groups,
    list_members,
    remove_member,
    update_group,
)
from renglo_api.client.maintainers import (
    add_maintainer,
    list_maintainers,
    remove_maintainer,
)


def _refusal(message, status):
    return {"success": False, "message": message, "status": status}


class _Auth:
    """The AuthController surface the handlers call, with its refusals."""

    def __init__(self):
        self.managers = {"owner", "maint"}
        self.owners = {"owner"}
        self.portfolios = {"porta": "Family"}
        self.teams = {}
        self.members = {}
        self.users = {
            "alice": {"name": "Alice", "email": "alice@example.com"},
            "bob": {"name": "Bob", "email": "bob@example.com"},
        }
        self.maintainers = set()
        self.calls = []
        self._seq = 0

    def require_portfolio_manager(self, user_id, portfolio_id):
        if user_id in self.managers and portfolio_id in self.portfolios:
            return {"success": True, "status": 200}
        return _refusal("Unauthorized", 403)

    def get_entity(self, entity_type, **kwargs):
        if entity_type == "portfolio" and kwargs["portfolio_id"] in self.portfolios:
            return {"success": True, "status": 200, "document": {"name": self.portfolios[kwargs["portfolio_id"]]}}
        return _refusal("Entity not found", 404)

    def _view(self, team_id):
        team = self.teams[team_id]
        return {
            "team_id": team_id,
            "name": team["name"],
            "about": team.get("about", ""),
            "tags": team.get("tags", {}),
            "preferences": team.get("preferences", {}),
            "member_count": len(self.members.get(team_id, [])),
        }

    def _taken(self, name, except_id=None):
        return any(
            other["name"].casefold() == name.casefold()
            for team_id, other in self.teams.items()
            if team_id != except_id
        )

    def list_teams(self, portfolio_id, user_id=None):
        self.calls.append(("list", user_id))
        return {"success": True, "status": 200, "document": [self._view(t) for t in self.teams]}

    def create_team(self, portfolio_id, name, about="", tags=None, preferences=None, user_id=None):
        self.calls.append(("create", name, user_id))
        if self._taken(name):
            return _refusal("A team with that name already exists", 409)
        self._seq += 1
        team_id = "t" + str(self._seq)
        self.teams[team_id] = {"name": name, "about": about, "tags": tags or {}, "preferences": preferences or {}}
        return {"success": True, "status": 201, "document": self._view(team_id)}

    def get_team(self, portfolio_id, team_id, user_id=None):
        if team_id not in self.teams:
            return _refusal("Team not found", 404)
        return {"success": True, "status": 200, "document": self._view(team_id)}

    def update_team(self, portfolio_id, team_id, payload, user_id=None):
        self.calls.append(("update", payload))
        if team_id not in self.teams:
            return _refusal("Team not found", 404)
        if "name" in payload and self._taken(payload["name"], except_id=team_id):
            return _refusal("A team with that name already exists", 409)
        self.teams[team_id].update(payload)
        return {"success": True, "status": 200, "document": self._view(team_id)}

    def delete_team(self, portfolio_id, team_id, user_id=None):
        self.calls.append(("delete", team_id))
        if team_id not in self.teams:
            return _refusal("Team not found", 404)
        self.teams.pop(team_id)
        self.members.pop(team_id, None)
        return {"success": True, "status": 200}

    def list_team_members(self, portfolio_id, team_id, user_id=None):
        if team_id not in self.teams:
            return _refusal("Team not found", 404)
        people = [
            {"user_id": uid, **self.users[uid]} for uid in self.members.get(team_id, [])
        ]
        return {"success": True, "status": 200, "document": people}

    def add_team_member(self, portfolio_id, team_id, member_id="", email="", user_id=None):
        self.calls.append(("add", member_id, email))
        if team_id not in self.teams:
            return _refusal("Team not found", 404)
        found = None
        for uid, user in self.users.items():
            if uid == member_id or (email and user["email"] == email):
                found = uid
        if found is None:
            return _refusal("User not found", 404)
        bucket = self.members.setdefault(team_id, [])
        if found not in bucket:
            bucket.append(found)
        return {"success": True, "status": 200, "document": {"user_id": found, **self.users[found]}}

    def remove_team_member(self, portfolio_id, team_id, member_id, user_id=None):
        if team_id not in self.teams:
            return _refusal("Team not found", 404)
        if member_id not in self.members.get(team_id, []):
            return _refusal("Member not found", 404)
        self.members[team_id].remove(member_id)
        return {"success": True, "status": 200}

    def list_portfolio_maintainers(self, portfolio_id, user_id=None):
        if user_id not in self.owners:
            return _refusal("Unauthorized", 403)
        people = [{"user_id": uid, **self.users[uid]} for uid in sorted(self.maintainers)]
        return {"success": True, "status": 200, "document": people}

    def assign_portfolio_maintainer(self, portfolio_id, maintainer_id="", email="", user_id=None):
        if user_id not in self.owners:
            return _refusal("Unauthorized", 403)
        for uid, user in self.users.items():
            if uid == maintainer_id or (email and user["email"] == email):
                self.maintainers.add(uid)
                return {"success": True, "status": 200, "document": {"user_id": uid, **user}}
        return _refusal("User not found", 404)

    def remove_portfolio_maintainer(self, portfolio_id, maintainer_id="", email="", user_id=None):
        if user_id not in self.owners:
            return _refusal("Unauthorized", 403)
        self.maintainers.discard(maintainer_id)
        return {"success": True, "status": 200, "document": {"user_id": maintainer_id}}


class CreateGroupTests(unittest.TestCase):
    def test_the_owner_creates_a_group_and_gets_the_client_shape(self):
        auth = _Auth()
        body, status = create_group(auth, "owner", "porta", {"name": " Parents ", "about": "Adults"})
        self.assertEqual(status, 201)
        self.assertEqual(body, {
            "groupId": "t1",
            "name": "Parents",
            "about": "Adults",
            "memberCount": 0,
            "tags": {},
            "preferences": {},
        })
        self.assertEqual(auth.calls, [("create", "Parents", "owner")])

    def test_a_maintainer_can_create_a_group(self):
        _body, status = create_group(_Auth(), "maint", "porta", {"name": "Children"})
        self.assertEqual(status, 201)

    def test_an_outsider_is_told_the_app_does_not_exist(self):
        auth = _Auth()
        for call in (
            lambda: create_group(auth, "bob", "porta", {"name": "X"}),
            lambda: list_groups(auth, "bob", "porta"),
            lambda: get_group(auth, "bob", "porta", "t1"),
            lambda: update_group(auth, "bob", "porta", "t1", {"name": "X"}),
            lambda: delete_group(auth, "bob", "porta", "t1"),
            lambda: list_members(auth, "bob", "porta", "t1"),
            lambda: add_member(auth, "bob", "porta", "t1", member_id="bob"),
            lambda: remove_member(auth, "bob", "porta", "t1", "bob"),
            lambda: list_maintainers(auth, "bob", "porta"),
        ):
            body, status = call()
            self.assertEqual(status, 404)
            self.assertEqual(body["error"]["type"], "AppNotFound")
        self.assertEqual(auth.calls, [])

    def test_a_missing_caller_is_unauthorized(self):
        body, status = create_group(_Auth(), "", "porta", {"name": "X"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["type"], "Unauthorized")

    def test_a_missing_app_is_not_found(self):
        auth = _Auth()
        auth.managers.add("ghost")
        _body, status = create_group(auth, "owner", "nope", {"name": "X"})
        self.assertEqual(status, 404)

    def test_a_blank_name_and_bad_fields_are_refused_before_the_library(self):
        auth = _Auth()
        for body in ({}, {"name": "  "}, {"name": "A", "about": 5}, {"name": "A", "tags": []}, [], None):
            result, status = create_group(auth, "owner", "porta", body)
            self.assertEqual(status, 400, body)
            self.assertEqual(result["error"]["type"], "InvalidGroup")
        self.assertEqual(auth.calls, [])

    def test_a_duplicate_name_is_a_conflict_named_for_groups(self):
        auth = _Auth()
        create_group(auth, "owner", "porta", {"name": "Parents"})
        body, status = create_group(auth, "owner", "porta", {"name": "parents"})
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["type"], "GroupExists")
        self.assertEqual(body["message"], "A group with that name already exists")


class ManageGroupTests(unittest.TestCase):
    def _auth(self):
        auth = _Auth()
        create_group(auth, "owner", "porta", {"name": "Parents"})
        create_group(auth, "owner", "porta", {"name": "Children"})
        auth.calls.clear()
        return auth

    def test_list_and_get(self):
        auth = self._auth()
        listed, status = list_groups(auth, "owner", "porta")
        self.assertEqual(status, 200)
        self.assertEqual([g["name"] for g in listed["groups"]], ["Parents", "Children"])
        found, found_status = get_group(auth, "maint", "porta", "t2")
        self.assertEqual(found_status, 200)
        self.assertEqual(found["name"], "Children")

    def test_an_unknown_group_is_a_group_not_found(self):
        auth = self._auth()
        body, status = get_group(auth, "owner", "porta", "zzz")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["type"], "GroupNotFound")
        self.assertEqual(body["message"], "Group not found")

    def test_update_changes_only_what_was_sent(self):
        auth = self._auth()
        body, status = update_group(auth, "owner", "porta", "t1", {"about": "Adults", "tags": {"k": ["v"]}})
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "Parents")
        self.assertEqual(body["about"], "Adults")
        self.assertEqual(body["tags"], {"k": ["v"]})
        self.assertEqual(auth.calls, [("update", {"about": "Adults", "tags": {"k": ["v"]}})])

    def test_renaming_onto_another_group_conflicts(self):
        auth = self._auth()
        body, status = update_group(auth, "owner", "porta", "t1", {"name": "Children"})
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["type"], "GroupExists")

    def test_an_empty_update_is_refused(self):
        body, status = update_group(self._auth(), "owner", "porta", "t1", {})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "InvalidGroup")

    def test_delete(self):
        auth = self._auth()
        body, status = delete_group(auth, "owner", "porta", "t1")
        self.assertEqual((status, body), (200, {"groupId": "t1", "deleted": True}))
        self.assertNotIn("t1", auth.teams)

    def test_a_wrong_confirmation_name_deletes_nothing(self):
        auth = self._auth()
        body, status = delete_group(auth, "owner", "porta", "t1", confirm_name="Nope")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "NameMismatch")
        self.assertIn("t1", auth.teams)
        ok, ok_status = delete_group(auth, "owner", "porta", "t1", confirm_name="Parents")
        self.assertEqual(ok_status, 200)

    def test_deleting_an_unknown_group_is_not_found(self):
        _body, status = delete_group(self._auth(), "owner", "porta", "zzz")
        self.assertEqual(status, 404)


class MemberTests(unittest.TestCase):
    def _auth(self):
        auth = _Auth()
        create_group(auth, "owner", "porta", {"name": "Parents"})
        auth.calls.clear()
        return auth

    def test_add_by_id_by_email_and_twice(self):
        auth = self._auth()
        first, status = add_member(auth, "owner", "porta", "t1", member_id="alice")
        self.assertEqual(status, 200)
        self.assertEqual(first, {"userId": "alice", "name": "Alice", "email": "alice@example.com"})
        add_member(auth, "owner", "porta", "t1", member_id="alice")
        by_email, email_status = add_member(auth, "maint", "porta", "t1", email="bob@example.com")
        self.assertEqual(email_status, 200)
        self.assertEqual(by_email["userId"], "bob")
        listed, _ = list_members(auth, "owner", "porta", "t1")
        self.assertEqual([m["userId"] for m in listed["members"]], ["alice", "bob"])
        group, _ = get_group(auth, "owner", "porta", "t1")
        self.assertEqual(group["memberCount"], 2)

    def test_a_request_needs_exactly_one_of_id_or_email(self):
        auth = self._auth()
        for kwargs in ({}, {"member_id": "alice", "email": "alice@example.com"}):
            body, status = add_member(auth, "owner", "porta", "t1", **kwargs)
            self.assertEqual(status, 400)
            self.assertEqual(body["error"]["type"], "InvalidMember")
        self.assertEqual(auth.calls, [])

    def test_an_unknown_user_is_a_user_not_found(self):
        body, status = add_member(self._auth(), "owner", "porta", "t1", member_id="ghost")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["type"], "UserNotFound")

    def test_adding_to_an_unknown_group_is_a_group_not_found(self):
        body, status = add_member(self._auth(), "owner", "porta", "zzz", member_id="alice")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["type"], "GroupNotFound")

    def test_remove(self):
        auth = self._auth()
        add_member(auth, "owner", "porta", "t1", member_id="alice")
        body, status = remove_member(auth, "owner", "porta", "t1", "alice")
        self.assertEqual((status, body), (200, {"userId": "alice", "removed": True}))
        missing, missing_status = remove_member(auth, "owner", "porta", "t1", "alice")
        self.assertEqual(missing_status, 404)
        self.assertEqual(missing["error"]["type"], "MemberNotFound")


class MaintainerTests(unittest.TestCase):
    def test_the_owner_appoints_lists_and_removes(self):
        auth = _Auth()
        appointed, status = add_maintainer(auth, "owner", "porta", member_id="alice")
        self.assertEqual(status, 200)
        self.assertEqual(appointed["userId"], "alice")
        by_email, _ = add_maintainer(auth, "owner", "porta", email="bob@example.com")
        self.assertEqual(by_email["userId"], "bob")
        listed, _ = list_maintainers(auth, "owner", "porta")
        self.assertEqual([m["userId"] for m in listed["maintainers"]], ["alice", "bob"])
        removed, removed_status = remove_maintainer(auth, "owner", "porta", "alice")
        self.assertEqual((removed_status, removed), (200, {"userId": "alice", "removed": True}))
        self.assertEqual(auth.maintainers, {"bob"})

    def test_a_maintainer_sees_the_app_but_cannot_appoint_or_list(self):
        auth = _Auth()
        for call in (
            lambda: add_maintainer(auth, "maint", "porta", member_id="alice"),
            lambda: list_maintainers(auth, "maint", "porta"),
            lambda: remove_maintainer(auth, "maint", "porta", "alice"),
        ):
            body, status = call()
            self.assertEqual(status, 403)
            self.assertEqual(body["error"]["type"], "Unauthorized")
        self.assertEqual(auth.maintainers, set())

    def test_an_unknown_user_and_a_bad_request(self):
        auth = _Auth()
        body, status = add_maintainer(auth, "owner", "porta", member_id="ghost")
        self.assertEqual((status, body["error"]["type"]), (404, "UserNotFound"))
        body, status = add_maintainer(auth, "owner", "porta")
        self.assertEqual((status, body["error"]["type"]), (400, "InvalidMaintainer"))


if __name__ == "__main__":
    unittest.main()
