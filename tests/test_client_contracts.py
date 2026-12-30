"""Schema drafts and publish."""
from __future__ import annotations

import unittest
from decimal import Decimal

from renglo_api.client.contracts import (
    deprecate_schema,
    get_schema,
    list_schemas,
    list_versions,
    new_schema,
    publish_schema,
    transform_schema,
)


class _Blueprints:
    def __init__(self):
        self.docs = {}

    def list_blueprint_versions(self, handle, name):
        items = [
            document
            for (stored_handle, stored_name, _version), document in self.docs.items()
            if stored_handle == handle and stored_name == name
        ]
        return {"success": True, "items": items, "status": 200}

    def list_blueprint_names(self, handle):
        names = sorted({
            name
            for (stored_handle, name, _version) in self.docs
            if stored_handle == handle
        })
        return {"success": True, "items": names, "status": 200}

    def get_blueprint(self, handle, name, version):
        document = self.docs.get((handle, name, version))
        if document is None:
            return {"success": False, "message": "Document not found"}
        return document

    def put_blueprint_document(self, handle, name, document):
        stored = dict(document)
        stored["handle"] = handle
        stored["name"] = name
        stored["irn"] = f"irn:blueprint:{handle}:{name}"
        self.docs[(handle, name, stored["version"])] = stored
        return {"success": True, "document": stored, "status": 200}

    def delete_blueprint(self, handle, name, version):
        self.docs.pop((handle, name, version), None)
        return {"success": True, "status": 200}


def _field(name, field_type="string"):
    return {
        "name": name,
        "label": name.replace("_", " ").title(),
        "type": field_type,
        "widget": "number" if field_type == "number" else "text",
        "cardinality": "single",
        "layer": "0",
        "required": False,
        "default": 0 if field_type == "number" else "",
    }


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.blueprints = _Blueprints()

    def test_a_new_schema_is_a_draft_and_an_empty_body_still_creates_one(self):
        created, status = new_schema(self.blueprints, "portfolio", "projects", {})
        self.assertEqual(status, 201)
        self.assertEqual(created["name"], "projects")
        self.assertEqual(created["label"], "projects")
        self.assertEqual(created["description"], "")
        self.assertEqual(created["fields"], [])
        self.assertEqual(created["dictionaries"], [])
        self.assertEqual(created["license"], "CC BY")
        self.assertIs(created["public"], True)
        self.assertIs(created["singleton"], False)
        self.assertEqual(created["blueprint_origin"], "")
        self.assertEqual(created["uri"], "")
        self.assertEqual(created["version"], "0.0.0+draft.0")
        self.assertEqual(created["status"], "draft")
        self.assertEqual(created["origin"], "")
        self.assertEqual(self.blueprints.docs[("portfolio", "projects", "0.0.0+draft.0")]["handle"], "portfolio")
        custom, custom_status = new_schema(self.blueprints, "portfolio", "shots", {
            "public": False,
            "singleton": True,
            "license": "MIT",
        })
        self.assertEqual(custom_status, 201)
        self.assertIs(custom["public"], False)
        self.assertIs(custom["singleton"], True)
        self.assertEqual(custom["license"], "MIT")
        self.assertEqual(custom["fields"], [])
        self.assertEqual(custom["status"], "draft")
        again, again_status = new_schema(self.blueprints, "portfolio", "projects", {"fields": []})
        self.assertEqual(again_status, 409)
        self.assertEqual(again["error"]["type"], "SchemaExists")
        self.assertIn("transformSchema", again["message"])

    def test_transform_updates_the_draft_and_publish_assigns_the_version(self):
        new_schema(self.blueprints, "portfolio", "projects", {})
        edited, edit_status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "addField", "field": _field("title")},
        ])
        self.assertEqual(edit_status, 200)
        self.assertEqual(edited["version"], "0.0.0+draft.1")
        self.assertEqual(edited["status"], "draft")
        self.assertEqual(edited["fields"][0]["name"], "title")
        self.assertEqual(self.blueprints.docs[("portfolio", "projects", "0.0.0+draft.0")]["fields"], [])

        published, publish_status = publish_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(publish_status, 200)
        self.assertEqual(published["version"], "1.0.0")
        self.assertEqual(published["status"], "final")
        current, _status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(current["version"], "1.0.0")
        self.assertEqual(current["status"], "final")
        self.assertEqual(current["fields"][0]["name"], "title")

        transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "addField", "field": _field("budget", "number")},
        ])
        second, _status = publish_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(second["version"], "1.1.0")
        self.assertEqual(second["status"], "final")
        listed, _status = list_versions(self.blueprints, "portfolio", "projects")
        versions = [item["version"] for item in listed["items"]]
        self.assertEqual(versions, [
            "0.0.0+draft.0", "0.0.0+draft.1", "1.0.0", "1.0.0+draft.1", "1.1.0",
        ])
        names, _status = list_schemas(self.blueprints, "portfolio")
        self.assertEqual(names, {"items": [{"name": "projects"}]})

    def test_transform_opens_a_draft_when_the_last_one_was_published(self):
        new_schema(self.blueprints, "portfolio", "projects", {
            "fields": [_field("title")],
        })
        publish_schema(self.blueprints, "portfolio", "projects")
        edited, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "addField", "field": _field("owner")},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "1.0.0+draft.1")
        self.assertEqual(edited["status"], "draft")
        self.assertEqual(edited["fields"][1]["name"], "owner")

    def test_deprecate_marks_one_version(self):
        new_schema(self.blueprints, "portfolio", "projects", {})
        publish_schema(self.blueprints, "portfolio", "projects")
        deprecated, status = deprecate_schema(self.blueprints, "portfolio", "projects", "1.0.0")
        self.assertEqual(status, 200)
        self.assertEqual(deprecated["status"], "deprecated")
        self.assertEqual(deprecated["version"], "1.0.0")
        draft, _status = get_schema(self.blueprints, "portfolio", "projects", "0.0.0+draft.0")
        self.assertEqual(draft["status"], "draft")

    def test_transform_refuses_a_step_that_breaks_the_schema_shape(self):
        new_schema(self.blueprints, "portfolio", "projects", {"fields": [_field("title")]})
        refused, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "setField", "name": "title", "key": "cardinality", "value": "many"},
            {"op": "setField", "name": "title", "key": "layer", "value": "9"},
        ])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidSchema")
        self.assertIn("cardinality", refused["message"])
        self.assertIn("layer", refused["message"])
        current, _status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(current["fields"][0]["cardinality"], "single")

    def test_transform_needs_at_least_one_step(self):
        new_schema(self.blueprints, "portfolio", "projects", {})
        refused, status = transform_schema(self.blueprints, "portfolio", "projects", [])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidSchema")

    def test_steps_accumulate_and_a_bad_step_leaves_the_draft(self):
        new_schema(self.blueprints, "portfolio", "projects", {"fields": [_field("title")]})
        first, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "set", "key": "singleton", "value": True},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(first["version"], "0.0.0+draft.1")
        self.assertIs(first["singleton"], True)
        self.assertEqual(first["transformations"], [
            {"op": "set", "key": "singleton", "value": True},
        ])
        second, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "setField", "name": "title", "key": "required", "value": True},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(second["version"], "0.0.0+draft.2")
        self.assertIs(second["fields"][0]["required"], True)
        self.assertEqual([step["op"] for step in second["transformations"]], ["set", "setField"])
        kept, _status = get_schema(self.blueprints, "portfolio", "projects", "0.0.0+draft.1")
        self.assertEqual(len(kept["transformations"]), 1)
        self.assertIs(kept["fields"][0]["required"], False)

        refused, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "setField", "name": "missing", "key": "label", "value": "Missing"},
        ])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidSchema")
        self.assertIn("missing", refused["message"])
        current, _status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(len(current["transformations"]), 2)
        self.assertIs(current["singleton"], True)
        self.assertIs(current["fields"][0]["required"], True)

    def test_rename_updates_indexes_and_publish_keeps_the_path(self):
        new_schema(self.blueprints, "portfolio", "projects", {
            "fields": [{**_field("title"), "index": "a"}, _field("budget", "number")],
        })
        first, status = publish_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(status, 200)
        self.assertEqual(first["version"], "1.0.0")
        self.assertEqual(first["transformations"], [])

        renamed, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "renameField", "from": "title", "to": "name"},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(renamed["version"], "1.0.0+draft.1")
        self.assertEqual(renamed["fields"][0]["name"], "name")
        self.assertEqual(renamed["fields"][0]["index"], "a")
        earlier, _status = get_schema(self.blueprints, "portfolio", "projects", "1.0.0")
        self.assertEqual(earlier["fields"][0]["name"], "title")

        published, status = publish_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(status, 200)
        self.assertEqual(published["version"], "2.0.0")
        self.assertEqual(published["transformations"], [
            {"op": "renameField", "from": "title", "to": "name"},
        ])
        current, _status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(current["version"], "2.0.0")
        snapshot, _status = get_schema(self.blueprints, "portfolio", "projects", "1.0.0+draft.1")
        self.assertEqual(snapshot["fields"][0]["name"], "name")
        self.assertEqual(snapshot["transformations"], published["transformations"])

    def _plant(self, name, version, **changes):
        new_schema(self.blueprints, "portfolio", name, {"fields": [_field("title")]})
        document = self.blueprints.docs.pop(("portfolio", name, "0.0.0+draft.0"))
        document["version"] = version
        document.update(changes)
        self.blueprints.docs[("portfolio", name, version)] = document
        return document

    def test_decimal_field_order_still_accepts_a_step(self):
        new_schema(self.blueprints, "portfolio", "trees", {"fields": [_field("node_type")]})
        document = self.blueprints.docs[("portfolio", "trees", "0.0.0+draft.0")]
        document["fields"][0]["order"] = Decimal("0")
        document["fields"][0]["required"] = True
        edited, status = transform_schema(self.blueprints, "portfolio", "trees", [
            {"op": "setField", "name": "node_type", "key": "required", "value": False},
        ])
        self.assertEqual(status, 200)
        self.assertIs(edited["fields"][0]["required"], False)
        self.assertEqual(edited["fields"][0]["order"], 0)
        self.assertIsInstance(edited["fields"][0]["order"], int)

    def test_placeholder_version_is_neutral_and_the_next_draft_is_one(self):
        self._plant("projects", "x.y.z")
        current, status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], "x.y.z")
        self.assertEqual(current["fields"][0]["name"], "title")

        edited, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "set", "key": "singleton", "value": True},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "0.0.0+draft.1")
        self.assertIs(edited["singleton"], True)
        self.assertEqual(edited["fields"][0]["name"], "title")
        kept, _status = get_schema(self.blueprints, "portfolio", "projects", "x.y.z")
        self.assertIs(kept["singleton"], False)
        self.assertEqual(kept["fields"][0]["name"], "title")

        published, status = publish_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(status, 200)
        self.assertEqual(published["version"], "1.0.0")
        current, _status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(current["version"], "1.0.0")
        listed, _status = list_versions(self.blueprints, "portfolio", "projects")
        self.assertEqual([item["version"] for item in listed["items"]], [
            "x.y.z", "0.0.0+draft.1", "1.0.0",
        ])

    def test_placeholder_edited_after_a_release_opens_that_release_draft(self):
        self._plant("projects", "1.0.0", status="final", modified="2026-01-01T00:00:00")
        self._plant("shots", "x.y.z")
        legacy = self.blueprints.docs.pop(("portfolio", "shots", "x.y.z"))
        legacy["name"] = "projects"
        legacy["label"] = "Renamed"
        legacy["modified"] = "2026-06-01T00:00:00"
        self.blueprints.docs[("portfolio", "projects", "x.y.z")] = legacy

        current, _status = get_schema(self.blueprints, "portfolio", "projects")
        self.assertEqual(current["version"], "x.y.z")
        self.assertEqual(current["label"], "Renamed")
        edited, status = transform_schema(self.blueprints, "portfolio", "projects", [
            {"op": "set", "key": "singleton", "value": True},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "1.0.0+draft.1")
        self.assertEqual(edited["label"], "Renamed")
        self.assertIs(edited["singleton"], True)
        kept, _status = get_schema(self.blueprints, "portfolio", "projects", "x.y.z")
        self.assertIs(kept["singleton"], False)
        listed, _status = list_versions(self.blueprints, "portfolio", "projects")
        self.assertEqual([item["version"] for item in listed["items"]], [
            "1.0.0", "x.y.z", "1.0.0+draft.1",
        ])


if __name__ == "__main__":
    unittest.main()
