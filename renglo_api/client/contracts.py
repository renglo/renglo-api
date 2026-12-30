"""Portfolio schemas.

A schema and a blueprint are the same document. The draft and version
lifecycle is shared with ontologies and dictionaries: see
``renglo.blueprint.lifecycle``.
``dictionaries`` names the semantic dictionaries this schema cites.
"""

from __future__ import annotations

from decimal import Decimal

from renglo.blueprint import lifecycle
from renglo.blueprint.schema_format import schema_errors
from renglo.blueprint.schema_steps import apply_steps
from renglo.blueprint.semver import classify_change
from renglo.data.collection_index import indexed_fields, slot_mapping


_HIDDEN = {
    "irn",
    "_id",
    "handle",
    "added",
    "modified",
    "success",
    "message",
    "document",
}

_LOCKED = lifecycle.LOCKED


def fail(error_type, message, status):
    return {
        "success": False,
        "message": message,
        "error": {"type": error_type, "message": message},
    }, status


def _saved(blueprint):
    return isinstance(blueprint, dict) and blueprint.get("success") is not False and (
        blueprint.get("irn") or blueprint.get("fields") is not None or blueprint.get("version") or blueprint.get("name")
    )


def _json_numbers(value):
    """DynamoDB numbers are Decimal. Callers receive int or float."""
    if isinstance(value, Decimal):
        whole = value.to_integral_value()
        if value == whole:
            return int(whole)
        return float(value)
    if isinstance(value, list):
        return [_json_numbers(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_numbers(item) for key, item in value.items()}
    return value


def public_schema(blueprint):
    body = _json_numbers({
        key: value
        for key, value in (blueprint or {}).items()
        if key not in _HIDDEN
    })
    body["name"] = (blueprint or {}).get("name")
    body["version"] = (blueprint or {}).get("version")
    body["status"] = (blueprint or {}).get("status") or "draft"
    body["origin"] = (blueprint or {}).get("origin") or ""
    body["indexed"] = indexed_fields(blueprint)
    mapping, error = slot_mapping(blueprint)
    if error:
        body["indexError"] = error
    return body


def _versions(blueprints, portfolio, name):
    listed = blueprints.list_blueprint_versions(portfolio, name)
    if not isinstance(listed, dict) or listed.get("success") is False:
        return None, fail(
            "RequestFailed",
            (listed or {}).get("message") if isinstance(listed, dict) else "Schemas could not be listed",
            (listed or {}).get("status") if isinstance(listed, dict) else 400,
        )
    items = [item for item in (listed.get("items") or []) if isinstance(item, dict)]
    return items, None


def _skeleton(name):
    """The blueprint envelope every schema starts from."""
    return {
        "name": name,
        "label": name,
        "description": "",
        "fields": [],
        "license": "CC BY",
        "dictionaries": [],
        "public": True,
        "singleton": False,
        "blueprint_origin": "",
        "uri": "",
        "version": lifecycle.first_version(),
        "status": "draft",
        "origin": "",
        "transformations": [],
    }


def _ensure_skeleton(name, document):
    """Fill keys an empty body leaves out. Values already on the document stay."""
    body = _skeleton(name)
    body.update(document or {})
    body["name"] = name
    return body


def _template(name, schema=None):
    body = _skeleton(name)
    for key, value in (schema or {}).items():
        if key in _LOCKED:
            continue
        body[key] = value
    body["name"] = name
    body["version"] = lifecycle.first_version()
    body["status"] = "draft"
    body["origin"] = ""
    body["transformations"] = []
    return body


def _store(blueprints, portfolio, name, document):
    document = _ensure_skeleton(name, document)
    invalid = schema_errors(document)
    if invalid:
        return None, fail("InvalidSchema", invalid, 400)
    saved = blueprints.put_blueprint_document(portfolio, name, document)
    if not isinstance(saved, dict) or saved.get("success") is False:
        return None, fail(
            "BlueprintRejected",
            (saved or {}).get("message") if isinstance(saved, dict) else "Schema was not saved",
            (saved or {}).get("status") if isinstance(saved, dict) else 400,
        )
    return saved.get("document") or document, None


def new_schema(blueprints, portfolio, name, schema=None):
    """Create the first draft. An existing name is refused."""
    schema_name = str(name or "").strip()
    if not schema_name:
        return fail("InvalidSchema", "Schema name is required", 400)
    versions, error = _versions(blueprints, portfolio, schema_name)
    if error:
        return error
    if versions:
        return fail(
            "SchemaExists",
            "Schema already exists. Change it with transformSchema.",
            409,
        )
    document, error = _store(blueprints, portfolio, schema_name, _template(schema_name, schema))
    if error:
        return error
    return public_schema(document), 201


def get_schema(blueprints, portfolio, name, version=None):
    schema_name = str(name or "").strip()
    if not schema_name:
        return fail("InvalidSchema", "Schema name is required", 400)
    if version:
        loaded = blueprints.get_blueprint(portfolio, schema_name, version)
        if not _saved(loaded):
            return fail("SchemaNotFound", "Schema was not found", 404)
        return public_schema(loaded), 200
    versions, error = _versions(blueprints, portfolio, schema_name)
    if error:
        return error
    current = lifecycle.current(versions)
    if current is None:
        return fail("SchemaNotFound", "Schema was not found", 404)
    return public_schema(current), 200


def transform_schema(blueprints, portfolio, name, steps):
    """Append steps to the draft. A bad step leaves the draft unchanged."""
    schema_name = str(name or "").strip()
    if not schema_name:
        return fail("InvalidSchema", "Schema name is required", 400)
    if not isinstance(steps, list) or not steps:
        return fail("InvalidSchema", "At least one step is required", 400)
    versions, error = _versions(blueprints, portfolio, schema_name)
    if error:
        return error
    if not versions:
        return fail("SchemaNotFound", "Schema was not found", 404)
    draft = lifecycle.draft(versions)
    if draft is None:
        draft = _copy_published(schema_name, lifecycle.published(versions))
    edited, message = apply_steps(draft, steps)
    if message:
        return fail("InvalidSchema", message, 400)
    edited["name"] = schema_name
    lifecycle.edited_draft(versions, draft, edited, steps)
    document, error = _store(blueprints, portfolio, schema_name, edited)
    if error:
        return error
    return public_schema(document), 200


def _copy_published(name, published):
    """A working copy of the last final schema. The next edit stores its own version."""
    return lifecycle.working_copy(_template(name), published)


def publish_schema(blueprints, portfolio, name):
    """Freeze the latest draft as the next semantic version. The draft row stays."""
    schema_name = str(name or "").strip()
    if not schema_name:
        return fail("InvalidSchema", "Schema name is required", 400)
    versions, error = _versions(blueprints, portfolio, schema_name)
    if error:
        return error
    if not versions:
        return fail("SchemaNotFound", "Schema was not found", 404)
    draft = lifecycle.draft(versions)
    if draft is None:
        return fail("DraftNotFound", "There is no draft to publish.", 404)
    previous = lifecycle.published(versions)
    final = lifecycle.published_document(draft, previous)
    final["name"] = schema_name
    final["version"] = lifecycle.assigned_version(previous, draft, classify_change)
    published, error = _store(blueprints, portfolio, schema_name, final)
    if error:
        return error
    return public_schema(published), 200


def list_schemas(blueprints, portfolio):
    listed = blueprints.list_blueprint_names(portfolio)
    if not isinstance(listed, dict) or listed.get("success") is False:
        return fail(
            "RequestFailed",
            (listed or {}).get("message") if isinstance(listed, dict) else "Schemas could not be listed",
            (listed or {}).get("status") if isinstance(listed, dict) else 400,
        )
    items = [{"name": name} for name in (listed.get("items") or []) if str(name or "").strip()]
    return {"items": items}, 200


def list_versions(blueprints, portfolio, name):
    schema_name = str(name or "").strip()
    versions, error = _versions(blueprints, portfolio, schema_name)
    if error:
        return error
    if not versions:
        return fail("SchemaNotFound", "Schema was not found", 404)
    items = lifecycle.version_items(versions)
    return {"items": items}, 200


def deprecate_schema(blueprints, portfolio, name, version):
    schema_name = str(name or "").strip()
    schema_version = str(version or "").strip()
    if not schema_name or not schema_version:
        return fail("InvalidSchema", "Schema name and version are required", 400)
    loaded = blueprints.get_blueprint(portfolio, schema_name, schema_version)
    if not _saved(loaded):
        return fail("SchemaNotFound", "Schema was not found", 404)
    document = dict(loaded)
    document["status"] = "deprecated"
    stored, error = _store(blueprints, portfolio, schema_name, document)
    if error:
        return error
    return public_schema(stored), 200
