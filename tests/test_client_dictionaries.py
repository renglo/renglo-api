"""Dictionary drafts and publish."""
from __future__ import annotations

import unittest

from renglo_api.client.dictionaries import (
    deprecate_dictionary,
    get_dictionary,
    list_dictionaries,
    list_dictionary_versions,
    new_dictionary,
    publish_dictionary,
    transform_dictionary,
)


class _Dictionaries:
    def __init__(self):
        self.docs = {}

    def list_dictionary_versions(self, handle, name):
        items = [
            document
            for (stored_handle, stored_name, _version), document in self.docs.items()
            if stored_handle == handle and stored_name == name
        ]
        return {"success": True, "items": items, "status": 200}

    def list_dictionary_names(self, handle):
        names = sorted({
            name
            for (stored_handle, name, _version) in self.docs
            if stored_handle == handle
        })
        return {"success": True, "items": names, "status": 200}

    def get_dictionary(self, handle, name, version):
        document = self.docs.get((handle, name, version))
        if document is None:
            return {"success": False, "message": "Document not found"}
        return document

    def put_dictionary_document(self, handle, name, document):
        stored = dict(document)
        stored["handle"] = handle
        stored["name"] = name
        stored["irn"] = f"irn:dictionary:{handle}:{name}"
        self.docs[(handle, name, stored["version"])] = stored
        return {"success": True, "document": stored, "status": 200}

    def delete_dictionary(self, handle, name, version):
        self.docs.pop((handle, name, version), None)
        return {"success": True, "status": 200}


def _term(dictionary, key, label, inverse=None, mappings=None):
    item = {
        "label": label,
        "description": label,
        "external_mappings": list(mappings or []),
        "status": "active",
    }
    if inverse:
        item["inverse"] = f"{dictionary}.{inverse}"
    return item


def _food(extra=False):
    terms = {
        "food": _term("food", "food", "Food"),
        "contains": _term("food", "contains", "Contains", inverse="belongs_to"),
        "belongs_to": _term("food", "belongs_to", "Belongs To", inverse="contains"),
    }
    if extra:
        terms["fruit"] = _term("food", "fruit", "Fruit", mappings=["apple"])
    return {"description": "Edible things.", "terms": terms}


class DictionaryContractTests(unittest.TestCase):
    def setUp(self):
        self.blueprints = _Dictionaries()

    def test_a_new_dictionary_is_a_draft_and_an_empty_body_still_creates_one(self):
        created, status = new_dictionary(self.blueprints, "portfolio", "food", {})
        self.assertEqual(status, 201)
        self.assertEqual(created["name"], "food")
        self.assertEqual(created["id"], "food.0.0.0+draft.0")
        self.assertEqual(created["description"], "")
        self.assertEqual(created["terms"], {})
        self.assertEqual(created["version"], "0.0.0+draft.0")
        self.assertEqual(created["status"], "draft")
        self.assertEqual(created["origin"], "")
        self.assertEqual(created["transformations"], [])
        self.assertEqual(
            self.blueprints.docs[("portfolio", "food", "0.0.0+draft.0")]["irn"],
            "irn:dictionary:portfolio:food",
        )
        again, again_status = new_dictionary(self.blueprints, "portfolio", "food", {})
        self.assertEqual(again_status, 409)
        self.assertEqual(again["error"]["type"], "DictionaryExists")
        self.assertIn("transformDictionary", again["message"])

    def test_transform_updates_the_draft_and_publish_bumps_from_the_change(self):
        new_dictionary(self.blueprints, "portfolio", "food", _food())

        published, publish_status = publish_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(publish_status, 200)
        self.assertEqual(published["version"], "1.0.0")
        self.assertEqual(published["id"], "food.1.0.0")
        self.assertEqual(published["status"], "final")
        self.assertEqual(published["transformations"], [])
        self.assertEqual(published["terms"]["food"]["id"], "food.food")
        current, _status = get_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(current["version"], "1.0.0")
        self.assertEqual(current["status"], "final")

        patch_steps = [{"op": "set", "key": "description", "value": "A menu dictionary."}]
        edited, status = transform_dictionary(self.blueprints, "portfolio", "food", patch_steps)
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "1.0.0+draft.1")
        self.assertEqual(edited["id"], "food.1.0.0+draft.1")
        self.assertEqual(edited["status"], "draft")
        patched, _status = publish_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(patched["version"], "1.0.1")
        self.assertEqual(patched["id"], "food.1.0.1")
        self.assertEqual(patched["transformations"], patch_steps)

        minor_steps = [
            {"op": "addTerm", "key": "fruit", "term": {"label": "Fruit", "description": "Fruit."}},
            {"op": "addMapping", "term": "fruit", "value": "apple"},
        ]
        transform_dictionary(self.blueprints, "portfolio", "food", minor_steps)
        added, _status = publish_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(added["version"], "1.1.0")
        self.assertEqual(added["terms"]["fruit"]["id"], "food.fruit")
        self.assertEqual(added["terms"]["fruit"]["external_mappings"], ["apple"])
        self.assertEqual(added["transformations"], minor_steps)

        transform_dictionary(self.blueprints, "portfolio", "food", [{"op": "removeTerm", "key": "fruit"}])
        major, _status = publish_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(major["version"], "2.0.0")

        listed, _status = list_dictionary_versions(self.blueprints, "portfolio", "food")
        versions = [item["version"] for item in listed["items"]]
        self.assertEqual(versions, [
            "0.0.0+draft.0",
            "1.0.0",
            "1.0.0+draft.1",
            "1.0.1",
            "1.0.1+draft.1",
            "1.1.0",
            "1.1.0+draft.1",
            "2.0.0",
        ])
        names, _status = list_dictionaries(self.blueprints, "portfolio")
        self.assertEqual(names, {"items": [{"name": "food"}]})

    def test_renaming_a_term_keeps_the_pair_of_inverses(self):
        new_dictionary(self.blueprints, "portfolio", "food", _food())
        publish_dictionary(self.blueprints, "portfolio", "food")
        renamed, status = transform_dictionary(self.blueprints, "portfolio", "food", [
            {"op": "renameTerm", "from": "contains", "to": "includes"},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(renamed["terms"]["includes"]["id"], "food.includes")
        self.assertEqual(renamed["terms"]["belongs_to"]["inverse"], "food.includes")
        major, _status = publish_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(major["version"], "2.0.0")
        self.assertEqual(major["transformations"], [{"op": "renameTerm", "from": "contains", "to": "includes"}])

    def test_steps_accumulate_and_a_bad_step_leaves_the_draft(self):
        new_dictionary(self.blueprints, "portfolio", "food", _food())
        first, status = transform_dictionary(self.blueprints, "portfolio", "food", [
            {"op": "set", "key": "description", "value": "One."},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(first["version"], "0.0.0+draft.1")
        second, status = transform_dictionary(self.blueprints, "portfolio", "food", [
            {"op": "setTerm", "key": "food", "field": "label", "value": "Foods"},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(second["version"], "0.0.0+draft.2")
        self.assertEqual([step["op"] for step in second["transformations"]], ["set", "setTerm"])
        kept, _status = get_dictionary(self.blueprints, "portfolio", "food", "0.0.0+draft.1")
        self.assertEqual(kept["terms"]["food"]["label"], "Food")

        refused, status = transform_dictionary(self.blueprints, "portfolio", "food", [
            {"op": "setTerm", "key": "missing", "field": "label", "value": "x"},
        ])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidDictionary")
        self.assertIn("missing", refused["message"])
        current, _status = get_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(current["version"], "0.0.0+draft.2")

    def test_a_one_sided_inverse_is_refused(self):
        new_dictionary(self.blueprints, "portfolio", "food", _food())
        refused, status = transform_dictionary(self.blueprints, "portfolio", "food", [
            {"op": "setTerm", "key": "contains", "field": "inverse", "value": "food.food"},
        ])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidDictionary")
        self.assertIn("do not reverse each other", refused["message"])

    def test_transform_needs_at_least_one_step(self):
        new_dictionary(self.blueprints, "portfolio", "food", {})
        refused, status = transform_dictionary(self.blueprints, "portfolio", "food", [])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidDictionary")
        missing, status = transform_dictionary(self.blueprints, "portfolio", "nothing", [
            {"op": "set", "key": "description", "value": "x"},
        ])
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"]["type"], "DictionaryNotFound")

    def test_deprecate_marks_one_version(self):
        new_dictionary(self.blueprints, "portfolio", "food", {})
        publish_dictionary(self.blueprints, "portfolio", "food")
        deprecated, status = deprecate_dictionary(self.blueprints, "portfolio", "food", "1.0.0")
        self.assertEqual(status, 200)
        self.assertEqual(deprecated["status"], "deprecated")
        self.assertEqual(deprecated["version"], "1.0.0")
        self.assertEqual(deprecated["id"], "food.1.0.0")
        draft, _status = get_dictionary(self.blueprints, "portfolio", "food", "0.0.0+draft.0")
        self.assertEqual(draft["status"], "draft")

    def test_a_placeholder_draft_from_an_older_release_is_the_neutral_version(self):
        new_dictionary(self.blueprints, "portfolio", "food", _food())
        document = self.blueprints.docs.pop(("portfolio", "food", "0.0.0+draft.0"))
        document["version"] = "x.y.z"
        document["id"] = "food.x.y.z"
        self.blueprints.docs[("portfolio", "food", "x.y.z")] = document

        current, status = get_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], "x.y.z")
        edited, status = transform_dictionary(self.blueprints, "portfolio", "food", [
            {"op": "set", "key": "description", "value": "Moved on."},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "0.0.0+draft.1")
        self.assertEqual(edited["id"], "food.0.0.0+draft.1")
        published, _status = publish_dictionary(self.blueprints, "portfolio", "food")
        self.assertEqual(published["version"], "1.0.0")
        listed, _status = list_dictionary_versions(self.blueprints, "portfolio", "food")
        self.assertEqual([item["version"] for item in listed["items"]], ["x.y.z", "0.0.0+draft.1", "1.0.0"])


if __name__ == "__main__":
    unittest.main()
