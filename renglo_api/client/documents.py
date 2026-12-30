"""/v1 document calls.

The route parses the client API request and calls AuthController,
BlueprintController, and DataController. This module is that translation.
It does not store anything itself.

Every document names the schema it follows. Saving the first document for a
schema writes an entity of type ``collection``. That entity keeps the count.
Callers do not declare it, and this module does not write a schema.
"""

from __future__ import annotations

from renglo.auth.entity_status import entity_is_deleted
from renglo.blueprint.app_schemas import app_schema
from renglo_api.client.document_query import DocumentQueryError, translate_document_query


_HIDDEN = {
    "_id",
    "_modified",
    "_index",
    "portfolio",
    "org",
    "ring",
    "blueprint",
    "blueprint_version",
    "license",
    "public",
    "added",
    "path_index",
    "index_a",
    "index_b",
    "index_c",
    "index_d",
    "index_e",
    "index",
    "irn",
    "attributes",
}


def fail(error_type, message, status):
    return {
        "success": False,
        "message": message,
        "error": {"type": error_type, "message": message},
    }, status


def public_document(item):
    """Return a document keyed by id, without portfolio, org, or ring."""
    if not isinstance(item, dict):
        return item
    if item.get("success") is False:
        return item
    attributes = item.get("attributes")
    if isinstance(attributes, dict):
        body = dict(attributes)
    else:
        body = {key: value for key, value in item.items() if key not in _HIDDEN}
    body["id"] = item.get("_id") or item.get("id")
    if item.get("_modified"):
        body["modified"] = item["_modified"]
    body["schemaVersion"] = str(item.get("blueprint_version") or "")
    return body


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def public_collection(document):
    """The count entity: its name is the schema, and it tracks the count."""
    if not isinstance(document, dict):
        return document
    name = document.get("name") or document.get("_id")
    return {
        "name": name,
        "count": _as_int(document.get("document_count")),
    }


def _controller_error(result, status):
    if not isinstance(result, dict) or result.get("success") is not False:
        return None
    code = status or result.get("status") or 400
    error = result.get("error")
    if isinstance(error, dict) and error.get("type"):
        return fail(error["type"], error.get("message") or result.get("message") or "Request failed", code)
    message = result.get("message") or (error if isinstance(error, str) else "") or "Request failed"
    error_type = "CollectionDeleted" if code == 409 else "RequestFailed"
    if code in (401, 403):
        error_type = "Unauthorized"
    return fail(error_type, message, code)


def _saved(blueprint):
    return isinstance(blueprint, dict) and blueprint.get("success") is not False and (
        blueprint.get("irn") or blueprint.get("fields") is not None or blueprint.get("version")
    )


def authorize_documents(data, portfolio, org, schema, verb):
    """None when the caller may act, else the refusal. Runs before any lookup or write."""
    result = data.authorize_collection(portfolio, org, schema, verb)
    if isinstance(result, dict) and result.get("success"):
        return None
    code = (result or {}).get("status") or 403
    return fail("Unauthorized", (result or {}).get("message") or "Access denied", code)


def _latest_blueprint(blueprints, portfolio, name):
    if hasattr(blueprints, "list_blueprint_versions"):
        return app_schema(blueprints, portfolio, name)
    loaded = blueprints.get_blueprint(portfolio, name, "last")
    if not _saved(loaded):
        return None
    return loaded


def _read_collection(auth, portfolio, org, name, include_deleted=False):
    return auth.get_entity(
        "collection",
        portfolio_id=portfolio,
        org_id=org,
        collection_id=name,
        include_deleted=include_deleted,
    )


def _link_team(auth, team_id, org, name):
    if not team_id:
        return None
    linked = auth.create_rel(
        "team:collection",
        team_id=team_id,
        org_id=org,
        collection_name=name,
    )
    if not linked or not linked.get("success"):
        return fail(
            "DocumentRejected",
            (linked or {}).get("message") or "Team access was not saved",
            (linked or {}).get("status") or 400,
        )
    return None


def ensure_collection(auth, blueprints, portfolio, org, name, team_id=None):
    """Record the count entity for this schema, or return the one already there.

    A missing schema is refused. This does not write a schema, and callers do
    not declare the entity. A deleted entity is restored on the next save.
    """
    schema_name = str(name or "").strip()
    if not schema_name:
        return fail("InvalidSchema", "Schema name is required", 400)
    if _latest_blueprint(blueprints, portfolio, schema_name) is None:
        return fail("SchemaNotFound", "Schema was not found", 404)
    found = _read_collection(auth, portfolio, org, schema_name, include_deleted=True)
    document = (found or {}).get("document") if found and found.get("success") else None
    if isinstance(document, dict) and not entity_is_deleted(document):
        return public_collection(document), 200
    created = auth.create_entity(
        "collection",
        name=schema_name,
        portfolio_id=portfolio,
        org_id=org,
    )
    if not created or not created.get("success"):
        return fail(
            "DocumentRejected",
            (created or {}).get("message") or "Documents for this schema could not be recorded",
            (created or {}).get("status") or 400,
        )
    refused = _link_team(auth, team_id, org, schema_name)
    if refused:
        return refused
    return public_collection(created.get("document") or {"name": schema_name}), 201


def _refuse_if_deleted(data, portfolio, org, schema):
    checker = getattr(data, "ring_is_deleted", None)
    if checker and checker(portfolio, org, schema):
        return fail("CollectionDeleted", "Documents for this schema are unavailable", 409)
    return None


def create_document(data, auth, blueprints, portfolio, org, schema, fields, team_id=None):
    refused = _refuse_if_deleted(data, portfolio, org, schema)
    if refused:
        return refused
    opened, status = ensure_collection(
        auth, blueprints, portfolio, org, schema, team_id=team_id
    )
    if status >= 400:
        return opened, status
    result, status = data.post_a_b(portfolio, org, schema, fields or {})
    failed = _controller_error(result, status)
    if failed:
        return failed
    return public_document((result or {}).get("item") or {}), status


def get_document(data, portfolio, org, schema, doc_id):
    refused = _refuse_if_deleted(data, portfolio, org, schema)
    if refused:
        return refused
    result = data.get_a_b_c(portfolio, org, schema, doc_id)
    failed = _controller_error(result, None)
    if failed:
        body, code = failed
        return body, 404 if "could not be retrieved" in (body.get("message") or "").lower() else code
    return public_document(result), 200


def list_documents(data, portfolio, org, schema, limit=20, cursor=None, schema_version=None):
    refused = _refuse_if_deleted(data, portfolio, org, schema)
    if refused:
        return refused
    comparison, invalid = _schema_version_filter(schema_version)
    if invalid:
        return fail("InvalidSchemaVersion", invalid, 400)
    if comparison is None:
        result = data.get_a_b(portfolio, org, schema, limit=limit, lastkey=cursor)
        failed = _controller_error(result, None)
        if failed:
            return failed
        items = [public_document(item) for item in (result or {}).get("items") or []]
        return {"items": items, "cursor": (result or {}).get("last_id")}, 200
    page_size = limit if isinstance(limit, int) and limit > 0 else 20
    matched = []
    resume = cursor or None
    while len(matched) < page_size:
        started = resume
        result = data.get_a_b(portfolio, org, schema, limit=page_size, lastkey=resume)
        failed = _controller_error(result, None)
        if failed:
            return failed
        rows = (result or {}).get("items") or []
        if not rows:
            resume = None
            break
        filled = False
        for row in rows:
            resume = row.get("_id") or row.get("id")
            if _schema_version_matches(row.get("blueprint_version"), comparison):
                matched.append(public_document(row))
                if len(matched) >= page_size:
                    filled = True
                    break
        if filled:
            last_id = (result or {}).get("last_id")
            last_row = rows[-1].get("_id") or rows[-1].get("id")
            if not last_id and resume == last_row:
                resume = None
            break
        last_id = (result or {}).get("last_id")
        if not last_id or last_id == started:
            resume = None
            break
        resume = last_id
    return {"items": matched, "cursor": resume}, 200


_VERSION_OPERATORS = (">=", "<=", ">", "<", "=")


def _schema_version_filter(expression):
    """Return (operator, version) or an error message. None means no filter."""
    text = str(expression or "").strip()
    if not text:
        return None, None
    for operator in _VERSION_OPERATORS:
        if text.startswith(operator):
            version = text[len(operator):].strip()
            if not version:
                return None, "schemaVersion needs a version"
            return (operator, version), None
    return ("=", text), None


def _version_triple(version):
    """Major, minor, and patch. A draft suffix compares as its base version."""
    base = str(version or "").split("+", 1)[0]
    parts = base.split(".")
    if len(parts) != 3:
        return None
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def _schema_version_matches(stored, comparison):
    operator, target = comparison
    if operator == "=":
        return str(stored or "") == target
    left = _version_triple(stored)
    right = _version_triple(target)
    if left is None or right is None:
        return False
    if operator == ">=":
        return left >= right
    if operator == "<=":
        return left <= right
    if operator == ">":
        return left > right
    return left < right


def query_documents(data, blueprints, portfolio, org, schema, query):
    refused = _refuse_if_deleted(data, portfolio, org, schema)
    if refused:
        return refused
    blueprint = _latest_blueprint(blueprints, portfolio, schema)
    if blueprint is None:
        return fail("SchemaNotFound", "Schema was not found", 404)
    try:
        translated = translate_document_query(blueprint, query or {})
    except DocumentQueryError as exc:
        return fail(exc.error_type, str(exc), 400)
    limit = (query or {}).get("limit") or 20
    cursor = (query or {}).get("cursor") or (query or {}).get("lastkey")
    result = data.get_a_b_query({
        "portfolio": portfolio,
        "org": org,
        "ring": schema,
        "operator": translated["operator"],
        "value": translated.get("value"),
        "index": translated.get("index"),
        "filter": translated.get("filter") or {},
        "limit": int(limit),
        "lastkey": cursor,
        "sort": translated.get("sort"),
    })
    failed = _controller_error(result, None)
    if failed:
        return failed
    items = [public_document(item) for item in (result or {}).get("items") or []]
    return {"items": items, "cursor": (result or {}).get("last_id")}, 200


def update_document(data, portfolio, org, schema, doc_id, fields):
    refused = _refuse_if_deleted(data, portfolio, org, schema)
    if refused:
        return refused
    result, status = data.put_a_b_c(portfolio, org, schema, doc_id, fields or {})
    failed = _controller_error(result, status)
    if failed:
        return failed
    loaded = data.get_a_b_c(portfolio, org, schema, doc_id)
    if isinstance(loaded, dict) and loaded.get("success") is False:
        return {"id": doc_id}, status
    return public_document(loaded), status


def delete_document(data, portfolio, org, schema, doc_id):
    refused = _refuse_if_deleted(data, portfolio, org, schema)
    if refused:
        return refused
    result, status = data.delete_a_b_c(portfolio, org, schema, doc_id)
    failed = _controller_error(result, status)
    if failed:
        return failed
    return {"id": doc_id, "deleted": True}, status
