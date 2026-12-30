"""/v1 document translation: query operators and document writes."""
from __future__ import annotations

import unittest

from renglo.auth.entity_status import ENTITY_STATUS_DELETED, entity_is_deleted
from renglo_api.client.data_types import create_data_type, get_data_type, update_data_type
from renglo_api.client.document_query import DocumentQueryError, translate_document_query
from renglo_api.client.documents import (
    create_document,
    get_document,
    list_documents,
    query_documents,
)


BLUEPRINT = {
    "name": "projects",
    "fields": [
        {"name": "status", "type": "string", "index": "a"},
        {"name": "ownerId", "type": "string", "index": "b"},
        {"name": "createdAt", "type": "string"},
        {"name": "location", "type": "string"},
    ],
}


class QueryTranslationTests(unittest.TestCase):
    def test_path_prefix_becomes_begins_with_and_sort_desc_passes_through(self):
        translated = translate_document_query(BLUEPRINT, {
            "index": "status",
            "prefix": "active",
            "sort": [{"field": "createdAt", "direction": "desc"}],
        })
        self.assertEqual(translated["operator"], "begins_with")
        self.assertEqual(translated["value"], "active")
        self.assertEqual(translated["index"], "status")
        self.assertEqual(translated["sort"], "desc")
        named = translate_document_query(BLUEPRINT, {"index": "ownerId", "prefix": "user-1", "sort": "asc"})
        self.assertEqual(named["value"], "user-1")
        self.assertEqual(named["sort"], "asc")

    def test_one_indexed_field_can_omit_the_name(self):
        schema = {"fields": [{"name": "status", "index": "a"}, {"name": "ownerId"}]}
        translated = translate_document_query(schema, {"prefix": "act"})
        self.assertEqual(translated["index"], "status")
        self.assertEqual(translated["value"], "act")

    def test_a_field_that_is_not_indexed_is_rejected(self):
        with self.assertRaises(DocumentQueryError) as caught:
            translate_document_query(BLUEPRINT, {"index": "location", "prefix": "9.1"})
        self.assertEqual(caught.exception.error_type, "UnindexedFilter")
        self.assertIn("status", str(caught.exception))
        self.assertIn("ownerId", str(caught.exception))


class _Auth:
    def __init__(self):
        self.collections = {}
        self.links = []

    def get_entity(self, entity_type, **kwargs):
        self.assert_collection = entity_type
        key = (kwargs["portfolio_id"], kwargs["org_id"], kwargs["collection_id"])
        document = self.collections.get(key)
        if not document or (entity_is_deleted(document) and not kwargs.get("include_deleted")):
            return {"success": False, "message": "Entity not found", "status": 404}
        return {"success": True, "document": document, "status": 200}

    def create_entity(self, entity_type, **kwargs):
        key = (kwargs["portfolio_id"], kwargs["org_id"], kwargs["name"])
        current = self.collections.get(key)
        if current and not entity_is_deleted(current):
            return {"success": False, "message": "Collection already exists", "status": 409}
        if current and entity_is_deleted(current):
            current["status"] = "active"
            current["type"] = entity_type
            return {"success": True, "document": current, "status": 200}
        document = {
            "_id": kwargs["name"],
            "name": kwargs["name"],
            "type": entity_type,
            "status": "active",
            "document_count": 0,
        }
        self.collections[key] = document
        return {"success": True, "document": document, "status": 200}

    def create_rel(self, reltype, **data):
        self.links.append((reltype, data))
        return {"success": True, "status": 200}

    def list_entity(self, entity_type, **kwargs):
        items = []
        for (portfolio, org, _name), document in self.collections.items():
            if portfolio != kwargs["portfolio_id"] or org != kwargs["org_id"]:
                continue
            if document.get("type") != entity_type or entity_is_deleted(document):
                continue
            if kwargs.get("team_id"):
                linked = any(
                    reltype == "team:collection"
                    and data.get("team_id") == kwargs["team_id"]
                    and data.get("collection_name") == document["name"]
                    for reltype, data in self.links
                )
                if not linked:
                    continue
            items.append(document)
        return {"success": True, "document": {"items": items}, "status": 200}


class _Blueprints:
    def __init__(self):
        self.docs = {}

    def create_blueprint(self, data, user_handle=None):
        document = dict(data)
        document["handle"] = user_handle
        document["version"] = "1.0.0"
        self.docs[(user_handle, data["name"])] = document
        return {"success": True, "document": document, "status": 201}

    def update_blueprint(self, handle, name, data=None):
        document = dict(self.docs[(handle, name)])
        document.update(data or {})
        document["version"] = "1.0.1"
        self.docs[(handle, name)] = document
        return {"success": True, "document": document, "status": 200}

    def get_blueprint(self, handle, name, version):
        return self.docs.get((handle, name), {"success": False, "message": "Document not found"})


class _Data:
    def __init__(self):
        self.docs = {}
        self.deleted = False
        self.seq = 0

    def ring_is_deleted(self, portfolio, org, ring):
        return self.deleted

    def post_a_b(self, portfolio, org, ring, payload, document_id=None):
        self.seq += 1
        doc_id = document_id or f"id-{self.seq}"
        item = {"_id": doc_id, "attributes": dict(payload), "blueprint_version": "1.0.0"}
        self.docs[(portfolio, org, ring, doc_id)] = item
        return {"success": True, "item": item}, 200

    def get_a_b_c(self, portfolio, org, ring, idx):
        item = self.docs.get((portfolio, org, ring, idx))
        if not item:
            return {"success": False, "message": "Item could not be retrieved"}
        body = dict(item.get("attributes") or {})
        body["_id"] = item["_id"]
        body["blueprint_version"] = item.get("blueprint_version") or ""
        return body

    def get_a_b(self, portfolio, org, ring, limit=20, lastkey=None, sort=None):
        rows = [
            item for key, item in self.docs.items()
            if key[0] == portfolio and key[1] == org and key[2] == ring
        ]
        rows.sort(key=lambda item: item["_id"])
        if lastkey:
            rows = [item for item in rows if item["_id"] > lastkey]
        page = rows[:limit]
        last_id = page[-1]["_id"] if len(rows) > limit else None
        return {"success": True, "items": [dict(item) for item in page], "last_id": last_id}

    def get_a_b_query(self, query):
        self.last_query = query
        return {"success": True, "items": [], "last_id": None}


class DocumentRouteTests(unittest.TestCase):
    def setUp(self):
        self.auth = _Auth()
        self.blueprints = _Blueprints()
        self.data = _Data()

    def test_two_instances_keep_separate_documents_for_one_schema(self):
        create_data_type(self.blueprints, "film-app", "scenes", {"fields": BLUEPRINT["fields"]})
        movie_x, status_x = create_document(
            self.data, self.auth, self.blueprints, "film-app", "movie-x", "scenes",
            {"status": "active"},
        )
        movie_y, status_y = create_document(
            self.data, self.auth, self.blueprints, "film-app", "movie-y", "scenes",
            {"status": "active"},
        )
        self.assertEqual(status_x, 200)
        self.assertEqual(status_y, 200)
        self.assertNotEqual(movie_x["id"], movie_y["id"])
        stored = {(portfolio, org) for portfolio, org, _ring, _doc in self.data.docs}
        self.assertEqual(stored, {("film-app", "movie-x"), ("film-app", "movie-y")})
        self.assertIn(("film-app", "movie-x", "scenes"), self.auth.collections)
        self.assertIn(("film-app", "movie-y", "scenes"), self.auth.collections)

    def test_a_document_names_a_schema_and_records_the_count_entity(self):
        missing, missing_status = create_document(
            self.data, self.auth, self.blueprints, "portfolio", "org", "projects",
            {"status": "active"},
        )
        self.assertEqual(missing_status, 404)
        self.assertEqual(missing["error"]["type"], "SchemaNotFound")
        self.assertEqual(self.blueprints.docs, {})
        self.assertEqual(self.auth.collections, {})

        create_data_type(self.blueprints, "portfolio", "projects", {"fields": BLUEPRINT["fields"]})
        saved, status = create_document(
            self.data, self.auth, self.blueprints, "portfolio", "org", "projects",
            {"status": "active"}, team_id="team-1",
        )
        self.assertEqual(status, 200)
        self.assertEqual(saved["id"], "id-1")
        self.assertEqual(saved["schemaVersion"], "1.0.0")
        self.assertNotIn("blueprint_version", saved)
        entity = self.auth.collections[("portfolio", "org", "projects")]
        self.assertEqual(entity["type"], "collection")
        self.assertEqual(entity["document_count"], 0)
        self.assertNotIn("blueprint", entity)
        self.assertEqual(self.auth.links[0][0], "team:collection")

        again, again_status = create_document(
            self.data, self.auth, self.blueprints, "portfolio", "org", "projects",
            {"status": "active"},
        )
        self.assertEqual(again_status, 200)
        self.assertEqual(len(self.auth.collections), 1)

        entity["status"] = ENTITY_STATUS_DELETED
        create_document(
            self.data, self.auth, self.blueprints, "portfolio", "org", "projects", {"status": "active"}
        )
        self.assertEqual(entity["status"], "active")

    def test_query_uses_the_schema_path_prefix(self):
        create_data_type(self.blueprints, "portfolio", "projects", BLUEPRINT)
        queried, _status = query_documents(self.data, self.blueprints, "portfolio", "org", "projects", {
            "index": "status",
            "prefix": "active",
            "sort": "desc",
            "limit": 5,
        })
        self.assertEqual(queried["items"], [])
        self.assertEqual(self.data.last_query["operator"], "begins_with")
        self.assertEqual(self.data.last_query["value"], "active")
        self.assertEqual(self.data.last_query["index"], "status")
        self.assertEqual(self.data.last_query["sort"], "desc")
        rejected, rejected_status = query_documents(self.data, self.blueprints, "portfolio", "org", "projects", {
            "index": "location",
            "prefix": "9.1",
        })
        self.assertEqual(rejected_status, 400)
        self.assertEqual(rejected["error"]["type"], "UnindexedFilter")

        created_type, type_status = create_data_type(self.blueprints, "portfolio", "character", {
            "fields": [{"name": "name", "type": "string"}],
        })
        self.assertEqual(type_status, 201)
        self.assertEqual(created_type["version"], "1.0.0")
        update_data_type(self.blueprints, "portfolio", "character", {
            "fields": [
                {"name": "name", "type": "string"},
                {"name": "age", "type": "number"},
            ],
            "migration": {"from": "1.0.0"},
        })
        current, _current_status = get_data_type(self.blueprints, "portfolio", "character")
        self.assertEqual(current["version"], "1.0.1")
        self.assertEqual(current["migration"]["from"], "1.0.0")

    def test_list_returns_schema_version_and_keeps_reading_for_a_match(self):
        versions = [
            ("a", "0.0.1"),
            ("b", "0.0.2"),
            ("c", "0.0.2+draft.2"),
            ("d", "x.y.z"),
            ("e", "0.0.3"),
            ("f", "0.0.4"),
        ]
        for doc_id, version in versions:
            self.data.docs[("portfolio", "org", "birds", doc_id)] = {
                "_id": doc_id,
                "attributes": {"name": doc_id},
                "blueprint_version": version,
            }
        first, status = list_documents(
            self.data, "portfolio", "org", "birds", limit=1, schema_version=">=0.0.3",
        )
        self.assertEqual(status, 200)
        self.assertEqual([(item["id"], item["schemaVersion"]) for item in first["items"]], [("e", "0.0.3")])
        self.assertEqual(first["cursor"], "e")
        second, _status = list_documents(
            self.data, "portfolio", "org", "birds", limit=1, cursor=first["cursor"], schema_version=">=0.0.3",
        )
        self.assertEqual([(item["id"], item["schemaVersion"]) for item in second["items"]], [("f", "0.0.4")])
        self.assertIsNone(second["cursor"])

        at_base, _status = list_documents(
            self.data, "portfolio", "org", "birds", limit=10, schema_version=">=0.0.2",
        )
        self.assertEqual([item["id"] for item in at_base["items"]], ["b", "c", "e", "f"])
        exact, _status = list_documents(
            self.data, "portfolio", "org", "birds", limit=10, schema_version="0.0.2+draft.2",
        )
        self.assertEqual([item["id"] for item in exact["items"]], ["c"])
        loaded, loaded_status = get_document(self.data, "portfolio", "org", "birds", "c")
        self.assertEqual(loaded_status, 200)
        self.assertEqual(loaded["schemaVersion"], "0.0.2+draft.2")
        self.assertEqual(loaded["name"], "c")


if __name__ == "__main__":
    unittest.main()
