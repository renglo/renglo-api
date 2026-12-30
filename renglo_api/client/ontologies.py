"""Portfolio ontologies.

An ontology is a versioned document of types, functional domains, and
relationships. It follows the same draft and version lifecycle as a schema:
see ``renglo.blueprint.lifecycle``. The first write is ``0.0.0+draft.0``, each
edit is a new ``+draft.N`` snapshot made by ``transformOntology``, and
publishing assigns the next semantic version.

The document shape is domain agnostic. Cloud infrastructure is one example
of the same fields.
"""

from __future__ import annotations

from renglo.blueprint import lifecycle
from renglo.blueprint.ontology_format import ontology_errors, ontology_skeleton
from renglo.blueprint.ontology_steps import apply_steps
from renglo.blueprint.ontology_version import classify_ontology_change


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


def _saved(document):
    return isinstance(document, dict) and document.get("success") is not False and (
        document.get("irn")
        or document.get("node_types") is not None
        or document.get("version")
        or document.get("name")
    )


def public_ontology(document):
    body = {
        key: value
        for key, value in (document or {}).items()
        if key not in _HIDDEN
    }
    body["name"] = (document or {}).get("name")
    body["version"] = (document or {}).get("version")
    body["status"] = (document or {}).get("status") or "draft"
    body["origin"] = (document or {}).get("origin") or ""
    return body


def _versions(blueprints, portfolio, name):
    listed = blueprints.list_ontology_versions(portfolio, name)
    if not isinstance(listed, dict) or listed.get("success") is False:
        return None, fail(
            "RequestFailed",
            (listed or {}).get("message") if isinstance(listed, dict) else "Ontologies could not be listed",
            (listed or {}).get("status") if isinstance(listed, dict) else 400,
        )
    items = [item for item in (listed.get("items") or []) if isinstance(item, dict)]
    return items, None


def _ensure_skeleton(name, document):
    """Fill keys an empty body leaves out. Values already on the document stay."""
    body = ontology_skeleton(name)
    body.update(document or {})
    body["name"] = name
    return body


def _template(name, ontology=None):
    body = ontology_skeleton(name)
    for key, value in (ontology or {}).items():
        if key in _LOCKED:
            continue
        body[key] = value
    body["name"] = name
    body["version"] = lifecycle.first_version()
    body["status"] = "draft"
    body["origin"] = ""
    body["transformations"] = []
    return body


def _copy_published(name, published):
    """A working copy of the last final ontology. The next edit stores its own version."""
    return lifecycle.working_copy(_template(name), published)


def _store(blueprints, portfolio, name, document):
    document = _ensure_skeleton(name, document)
    invalid = ontology_errors(document)
    if invalid:
        return None, fail("InvalidOntology", invalid, 400)
    saved = blueprints.put_ontology_document(portfolio, name, document)
    if not isinstance(saved, dict) or saved.get("success") is False:
        return None, fail(
            "OntologyRejected",
            (saved or {}).get("message") if isinstance(saved, dict) else "Ontology was not saved",
            (saved or {}).get("status") if isinstance(saved, dict) else 400,
        )
    return saved.get("document") or document, None


def new_ontology(blueprints, portfolio, name, ontology=None):
    """Create the first draft. An existing name is refused."""
    ontology_name = str(name or "").strip()
    if not ontology_name:
        return fail("InvalidOntology", "Ontology name is required", 400)
    versions, error = _versions(blueprints, portfolio, ontology_name)
    if error:
        return error
    if versions:
        return fail(
            "OntologyExists",
            "Ontology already exists. Change it with transformOntology.",
            409,
        )
    document, error = _store(blueprints, portfolio, ontology_name, _template(ontology_name, ontology))
    if error:
        return error
    return public_ontology(document), 201


def get_ontology(blueprints, portfolio, name, version=None):
    ontology_name = str(name or "").strip()
    if not ontology_name:
        return fail("InvalidOntology", "Ontology name is required", 400)
    if version:
        loaded = blueprints.get_ontology(portfolio, ontology_name, version)
        if not _saved(loaded):
            return fail("OntologyNotFound", "Ontology was not found", 404)
        return public_ontology(loaded), 200
    versions, error = _versions(blueprints, portfolio, ontology_name)
    if error:
        return error
    current = lifecycle.current(versions)
    if current is None:
        return fail("OntologyNotFound", "Ontology was not found", 404)
    return public_ontology(current), 200


def transform_ontology(blueprints, portfolio, name, steps):
    """Append steps to the draft. A bad step leaves the draft unchanged."""
    ontology_name = str(name or "").strip()
    if not ontology_name:
        return fail("InvalidOntology", "Ontology name is required", 400)
    if not isinstance(steps, list) or not steps:
        return fail("InvalidOntology", "At least one step is required", 400)
    versions, error = _versions(blueprints, portfolio, ontology_name)
    if error:
        return error
    if not versions:
        return fail("OntologyNotFound", "Ontology was not found", 404)
    draft = lifecycle.draft(versions)
    if draft is None:
        draft = _copy_published(ontology_name, lifecycle.published(versions))
    edited, message = apply_steps(draft, steps)
    if message:
        return fail("InvalidOntology", message, 400)
    edited["name"] = ontology_name
    lifecycle.edited_draft(versions, draft, edited, steps)
    document, error = _store(blueprints, portfolio, ontology_name, edited)
    if error:
        return error
    return public_ontology(document), 200


def publish_ontology(blueprints, portfolio, name):
    """Freeze the latest draft as the next semantic version. The draft row stays."""
    ontology_name = str(name or "").strip()
    if not ontology_name:
        return fail("InvalidOntology", "Ontology name is required", 400)
    versions, error = _versions(blueprints, portfolio, ontology_name)
    if error:
        return error
    if not versions:
        return fail("OntologyNotFound", "Ontology was not found", 404)
    draft = lifecycle.draft(versions)
    if draft is None:
        return fail("DraftNotFound", "There is no draft to publish.", 404)
    previous = lifecycle.published(versions)
    final = lifecycle.published_document(draft, previous)
    final["name"] = ontology_name
    final["version"] = lifecycle.assigned_version(previous, draft, classify_ontology_change)
    published, error = _store(blueprints, portfolio, ontology_name, final)
    if error:
        return error
    return public_ontology(published), 200


def list_ontologies(blueprints, portfolio):
    listed = blueprints.list_ontology_names(portfolio)
    if not isinstance(listed, dict) or listed.get("success") is False:
        return fail(
            "RequestFailed",
            (listed or {}).get("message") if isinstance(listed, dict) else "Ontologies could not be listed",
            (listed or {}).get("status") if isinstance(listed, dict) else 400,
        )
    items = [{"name": name} for name in (listed.get("items") or []) if str(name or "").strip()]
    return {"items": items}, 200


def list_ontology_versions(blueprints, portfolio, name):
    ontology_name = str(name or "").strip()
    versions, error = _versions(blueprints, portfolio, ontology_name)
    if error:
        return error
    if not versions:
        return fail("OntologyNotFound", "Ontology was not found", 404)
    return {"items": lifecycle.version_items(versions)}, 200


def deprecate_ontology(blueprints, portfolio, name, version):
    ontology_name = str(name or "").strip()
    ontology_version = str(version or "").strip()
    if not ontology_name or not ontology_version:
        return fail("InvalidOntology", "Ontology name and version are required", 400)
    loaded = blueprints.get_ontology(portfolio, ontology_name, ontology_version)
    if not _saved(loaded):
        return fail("OntologyNotFound", "Ontology was not found", 404)
    document = dict(loaded)
    document["status"] = "deprecated"
    stored, error = _store(blueprints, portfolio, ontology_name, document)
    if error:
        return error
    return public_ontology(stored), 200
