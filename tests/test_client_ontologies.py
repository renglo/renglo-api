"""Ontology drafts and publish."""
from __future__ import annotations

import unittest

from renglo_api.client.ontologies import (
    deprecate_ontology,
    get_ontology,
    list_ontologies,
    list_ontology_versions,
    new_ontology,
    publish_ontology,
    transform_ontology,
)


class _Ontologies:
    def __init__(self):
        self.docs = {}

    def list_ontology_versions(self, handle, name):
        items = [
            document
            for (stored_handle, stored_name, _version), document in self.docs.items()
            if stored_handle == handle and stored_name == name
        ]
        return {"success": True, "items": items, "status": 200}

    def list_ontology_names(self, handle):
        names = sorted({
            name
            for (stored_handle, name, _version) in self.docs
            if stored_handle == handle
        })
        return {"success": True, "items": names, "status": 200}

    def get_ontology(self, handle, name, version):
        document = self.docs.get((handle, name, version))
        if document is None:
            return {"success": False, "message": "Document not found"}
        return document

    def put_ontology_document(self, handle, name, document):
        stored = dict(document)
        stored["handle"] = handle
        stored["name"] = name
        stored["irn"] = f"irn:ontology:{handle}:{name}"
        self.docs[(handle, name, stored["version"])] = stored
        return {"success": True, "document": stored, "status": 200}

    def delete_ontology(self, handle, name, version):
        self.docs.pop((handle, name, version), None)
        return {"success": True, "status": 200}


def _type(name, semantic, parent=None, abstract=False):
    item = {
        "type": name,
        "semantic": semantic,
        "description": name,
        "examples": [],
    }
    if parent:
        item["parent_type"] = parent
    if abstract:
        item["abstract"] = True
    return item


def _food(extra_type=False):
    types = [
        _type("Food", "food.item", abstract=True),
        _type("Fruit", "food.fruit", parent="Food"),
    ]
    domains = [{
        "id": "sweet",
        "label": "Sweet",
        "semantic": "food.domain.sweet",
        "root_type": "Food",
        "types": ["Fruit"],
    }]
    if extra_type:
        types.append(_type("Vegetable", "food.vegetable", parent="Food"))
        domains.append({
            "id": "savory",
            "label": "Savory",
            "semantic": "food.domain.savory",
            "root_type": "Food",
            "types": ["Vegetable"],
        })
    return {"description": "Edible things.", "node_types": types, "functional_domains": domains}


class OntologyContractTests(unittest.TestCase):
    def setUp(self):
        self.blueprints = _Ontologies()

    def test_a_new_ontology_is_a_draft_and_an_empty_body_still_creates_one(self):
        created, status = new_ontology(self.blueprints, "portfolio", "food.groups", {})
        self.assertEqual(status, 201)
        self.assertEqual(created["name"], "food.groups")
        self.assertEqual(created["description"], "")
        self.assertEqual(created["dictionaries"], [])
        self.assertEqual(created["node_types"], [])
        self.assertEqual(created["functional_domains"], [])
        self.assertEqual(created["relationship_types"], [])
        self.assertEqual(created["rules"], [])
        self.assertEqual(created["edge_taxonomies"], [])
        self.assertEqual(created["classification_policy"], {"description": "", "derivation": ""})
        self.assertEqual(created["version"], "0.0.0+draft.0")
        self.assertEqual(created["status"], "draft")
        self.assertEqual(created["origin"], "")
        self.assertEqual(created["transformations"], [])
        self.assertEqual(
            self.blueprints.docs[("portfolio", "food.groups", "0.0.0+draft.0")]["irn"],
            "irn:ontology:portfolio:food.groups",
        )
        again, again_status = new_ontology(self.blueprints, "portfolio", "food.groups", {})
        self.assertEqual(again_status, 409)
        self.assertEqual(again["error"]["type"], "OntologyExists")
        self.assertIn("transformOntology", again["message"])

    def test_transform_updates_the_draft_and_publish_bumps_from_the_change(self):
        new_ontology(self.blueprints, "portfolio", "food.groups", _food())

        published, publish_status = publish_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(publish_status, 200)
        self.assertEqual(published["version"], "1.0.0")
        self.assertEqual(published["status"], "final")
        self.assertEqual(published["transformations"], [])
        current, _status = get_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(current["version"], "1.0.0")
        self.assertEqual(current["status"], "final")

        patch_steps = [{"op": "set", "key": "description", "value": "A menu ontology."}]
        edited, status = transform_ontology(self.blueprints, "portfolio", "food.groups", patch_steps)
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "1.0.0+draft.1")
        self.assertEqual(edited["status"], "draft")
        self.assertEqual(edited["description"], "A menu ontology.")
        patched, _status = publish_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(patched["version"], "1.0.1")
        self.assertEqual(patched["transformations"], patch_steps)

        minor_steps = [
            {"op": "addNodeType", "node": _type("Vegetable", "food.vegetable", parent="Food")},
            {"op": "addDomain", "domain": {
                "id": "savory",
                "label": "Savory",
                "semantic": "food.domain.savory",
                "root_type": "Food",
                "types": ["Vegetable"],
            }},
        ]
        transform_ontology(self.blueprints, "portfolio", "food.groups", minor_steps)
        added, _status = publish_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(added["version"], "1.1.0")
        self.assertEqual(added["transformations"], minor_steps)

        transform_ontology(self.blueprints, "portfolio", "food.groups", [
            {"op": "removeNodeType", "type": "Vegetable"},
            {"op": "removeDomain", "id": "savory"},
        ])
        major, _status = publish_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(major["version"], "2.0.0")

        listed, _status = list_ontology_versions(self.blueprints, "portfolio", "food.groups")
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
        names, _status = list_ontologies(self.blueprints, "portfolio")
        self.assertEqual(names, {"items": [{"name": "food.groups"}]})

    def test_steps_accumulate_and_a_bad_step_leaves_the_draft(self):
        new_ontology(self.blueprints, "portfolio", "food.groups", _food())
        first, status = transform_ontology(self.blueprints, "portfolio", "food.groups", [
            {"op": "set", "key": "description", "value": "One."},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(first["version"], "0.0.0+draft.1")
        second, status = transform_ontology(self.blueprints, "portfolio", "food.groups", [
            {"op": "setPolicy", "key": "derivation", "value": "By plant part."},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(second["version"], "0.0.0+draft.2")
        self.assertEqual([step["op"] for step in second["transformations"]], ["set", "setPolicy"])
        kept, _status = get_ontology(self.blueprints, "portfolio", "food.groups", "0.0.0+draft.1")
        self.assertEqual(len(kept["transformations"]), 1)
        self.assertEqual(kept["classification_policy"]["derivation"], "")

        refused, status = transform_ontology(self.blueprints, "portfolio", "food.groups", [
            {"op": "setNodeType", "type": "Missing", "key": "description", "value": "x"},
        ])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidOntology")
        self.assertIn("Missing", refused["message"])
        current, _status = get_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(current["version"], "0.0.0+draft.2")
        self.assertEqual(len(current["transformations"]), 2)

    def test_a_type_with_no_domain_is_refused(self):
        new_ontology(self.blueprints, "portfolio", "food.groups", _food())
        refused, status = transform_ontology(self.blueprints, "portfolio", "food.groups", [
            {"op": "addNodeType", "node": _type("Vegetable", "food.vegetable", parent="Food")},
        ])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidOntology")
        self.assertIn("functional domain", refused["message"])
        current, _status = get_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(len(current["node_types"]), 2)

    def test_transform_needs_at_least_one_step(self):
        new_ontology(self.blueprints, "portfolio", "food.groups", {})
        refused, status = transform_ontology(self.blueprints, "portfolio", "food.groups", [])
        self.assertEqual(status, 400)
        self.assertEqual(refused["error"]["type"], "InvalidOntology")
        missing, status = transform_ontology(self.blueprints, "portfolio", "nothing", [
            {"op": "set", "key": "description", "value": "x"},
        ])
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"]["type"], "OntologyNotFound")

    def test_deprecate_marks_one_version(self):
        new_ontology(self.blueprints, "portfolio", "food.groups", {})
        publish_ontology(self.blueprints, "portfolio", "food.groups")
        deprecated, status = deprecate_ontology(self.blueprints, "portfolio", "food.groups", "1.0.0")
        self.assertEqual(status, 200)
        self.assertEqual(deprecated["status"], "deprecated")
        self.assertEqual(deprecated["version"], "1.0.0")
        draft, _status = get_ontology(self.blueprints, "portfolio", "food.groups", "0.0.0+draft.0")
        self.assertEqual(draft["status"], "draft")

    def test_a_placeholder_draft_from_an_older_release_is_the_neutral_version(self):
        new_ontology(self.blueprints, "portfolio", "food.groups", _food())
        document = self.blueprints.docs.pop(("portfolio", "food.groups", "0.0.0+draft.0"))
        document["version"] = "x.y.z"
        self.blueprints.docs[("portfolio", "food.groups", "x.y.z")] = document

        current, status = get_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], "x.y.z")
        edited, status = transform_ontology(self.blueprints, "portfolio", "food.groups", [
            {"op": "set", "key": "description", "value": "Moved on."},
        ])
        self.assertEqual(status, 200)
        self.assertEqual(edited["version"], "0.0.0+draft.1")
        kept, _status = get_ontology(self.blueprints, "portfolio", "food.groups", "x.y.z")
        self.assertEqual(kept["description"], "Edible things.")
        published, _status = publish_ontology(self.blueprints, "portfolio", "food.groups")
        self.assertEqual(published["version"], "1.0.0")
        listed, _status = list_ontology_versions(self.blueprints, "portfolio", "food.groups")
        self.assertEqual([item["version"] for item in listed["items"]], ["x.y.z", "0.0.0+draft.1", "1.0.0"])


if __name__ == "__main__":
    unittest.main()
