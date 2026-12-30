"""Portfolio semantic dictionaries.

A dictionary is a versioned vocabulary of terms. Ontologies and schemas
cite a published dictionary by its id, ``name.version``. It follows the same
draft and version lifecycle as a schema: see ``renglo.blueprint.lifecycle``.
The first write is ``0.0.0+draft.0``, each edit is a new ``+draft.N`` snapshot
made by ``transformDictionary``, and publishing assigns the next semantic
version. The document ``id`` follows the version, so only a published
dictionary has an id that another document can cite.
"""

from __future__ import annotations

from renglo.blueprint import lifecycle
from renglo.blueprint.dictionary_format import dictionary_errors, dictionary_skeleton
from renglo.blueprint.dictionary_steps import apply_steps
from renglo.blueprint.dictionary_version import classify_dictionary_change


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

_LOCKED = lifecycle.LOCKED | {"id"}


def fail(error_type, message, status):
    return {
        "success": False,
        "message": message,
        "error": {"type": error_type, "message": message},
    }, status


def _saved(document):
    return isinstance(document, dict) and document.get("success") is not False and (
        document.get("irn")
        or document.get("terms") is not None
        or document.get("version")
        or document.get("name")
    )


def public_dictionary(document):
    body = {
        key: value
        for key, value in (document or {}).items()
        if key not in _HIDDEN
    }
    body["name"] = (document or {}).get("name")
    body["version"] = (document or {}).get("version")
    body["status"] = (document or {}).get("status") or "draft"
    body["origin"] = (document or {}).get("origin") or ""
    body["id"] = (document or {}).get("id") or ""
    return body


def _versions(blueprints, portfolio, name):
    listed = blueprints.list_dictionary_versions(portfolio, name)
    if not isinstance(listed, dict) or listed.get("success") is False:
        return None, fail(
            "RequestFailed",
            (listed or {}).get("message") if isinstance(listed, dict) else "Dictionaries could not be listed",
            (listed or {}).get("status") if isinstance(listed, dict) else 400,
        )
    items = [item for item in (listed.get("items") or []) if isinstance(item, dict)]
    return items, None


def _refresh(name, document):
    """Fill the envelope and term ids. A term id is ``name.key`` and the document id is ``name.version``."""
    body = dictionary_skeleton(name)
    body.update(document or {})
    body["name"] = name
    version = body.get("version") or lifecycle.first_version()
    if not isinstance(version, str) or not version.strip():
        version = lifecycle.first_version()
    body["version"] = version
    body["id"] = f"{name}.{version}"
    terms = body.get("terms")
    if isinstance(terms, dict):
        refreshed = {}
        for key, term in terms.items():
            if isinstance(term, dict):
                item = dict(term)
                item["id"] = f"{name}.{key}"
                if "external_mappings" not in item:
                    item["external_mappings"] = []
                if "status" not in item:
                    item["status"] = "active"
                refreshed[key] = item
            else:
                refreshed[key] = term
        body["terms"] = refreshed
    return body


def _template(name, dictionary=None):
    body = dictionary_skeleton(name)
    for key, value in (dictionary or {}).items():
        if key in _LOCKED:
            continue
        body[key] = value
    body["name"] = name
    body["version"] = lifecycle.first_version()
    body["status"] = "draft"
    body["origin"] = ""
    body["transformations"] = []
    return _refresh(name, body)


def _copy_published(name, published):
    """A working copy of the last final dictionary. The next edit stores its own version."""
    return _refresh(name, lifecycle.working_copy(_template(name), published, _LOCKED))


def _store(blueprints, portfolio, name, document):
    document = _refresh(name, document)
    invalid = dictionary_errors(document)
    if invalid:
        return None, fail("InvalidDictionary", invalid, 400)
    saved = blueprints.put_dictionary_document(portfolio, name, document)
    if not isinstance(saved, dict) or saved.get("success") is False:
        return None, fail(
            "DictionaryRejected",
            (saved or {}).get("message") if isinstance(saved, dict) else "Dictionary was not saved",
            (saved or {}).get("status") if isinstance(saved, dict) else 400,
        )
    return saved.get("document") or document, None


def new_dictionary(blueprints, portfolio, name, dictionary=None):
    """Create the first draft. An existing name is refused."""
    dictionary_name = str(name or "").strip()
    if not dictionary_name:
        return fail("InvalidDictionary", "Dictionary name is required", 400)
    versions, error = _versions(blueprints, portfolio, dictionary_name)
    if error:
        return error
    if versions:
        return fail(
            "DictionaryExists",
            "Dictionary already exists. Change it with transformDictionary.",
            409,
        )
    document, error = _store(blueprints, portfolio, dictionary_name, _template(dictionary_name, dictionary))
    if error:
        return error
    return public_dictionary(document), 201


def get_dictionary(blueprints, portfolio, name, version=None):
    dictionary_name = str(name or "").strip()
    if not dictionary_name:
        return fail("InvalidDictionary", "Dictionary name is required", 400)
    if version:
        loaded = blueprints.get_dictionary(portfolio, dictionary_name, version)
        if not _saved(loaded):
            return fail("DictionaryNotFound", "Dictionary was not found", 404)
        return public_dictionary(loaded), 200
    versions, error = _versions(blueprints, portfolio, dictionary_name)
    if error:
        return error
    current = lifecycle.current(versions)
    if current is None:
        return fail("DictionaryNotFound", "Dictionary was not found", 404)
    return public_dictionary(current), 200


def transform_dictionary(blueprints, portfolio, name, steps):
    """Append steps to the draft. A bad step leaves the draft unchanged."""
    dictionary_name = str(name or "").strip()
    if not dictionary_name:
        return fail("InvalidDictionary", "Dictionary name is required", 400)
    if not isinstance(steps, list) or not steps:
        return fail("InvalidDictionary", "At least one step is required", 400)
    versions, error = _versions(blueprints, portfolio, dictionary_name)
    if error:
        return error
    if not versions:
        return fail("DictionaryNotFound", "Dictionary was not found", 404)
    draft = lifecycle.draft(versions)
    if draft is None:
        draft = _copy_published(dictionary_name, lifecycle.published(versions))
    edited, message = apply_steps(_refresh(dictionary_name, draft), steps)
    if message:
        return fail("InvalidDictionary", message, 400)
    edited["name"] = dictionary_name
    lifecycle.edited_draft(versions, draft, edited, steps)
    document, error = _store(blueprints, portfolio, dictionary_name, edited)
    if error:
        return error
    return public_dictionary(document), 200


def publish_dictionary(blueprints, portfolio, name):
    """Freeze the latest draft as the next semantic version. The draft row stays."""
    dictionary_name = str(name or "").strip()
    if not dictionary_name:
        return fail("InvalidDictionary", "Dictionary name is required", 400)
    versions, error = _versions(blueprints, portfolio, dictionary_name)
    if error:
        return error
    if not versions:
        return fail("DictionaryNotFound", "Dictionary was not found", 404)
    draft = lifecycle.draft(versions)
    if draft is None:
        return fail("DraftNotFound", "There is no draft to publish.", 404)
    previous = lifecycle.published(versions)
    final = lifecycle.published_document(draft, previous)
    final["name"] = dictionary_name
    final["version"] = lifecycle.assigned_version(previous, draft, classify_dictionary_change)
    published, error = _store(blueprints, portfolio, dictionary_name, final)
    if error:
        return error
    return public_dictionary(published), 200


def list_dictionaries(blueprints, portfolio):
    listed = blueprints.list_dictionary_names(portfolio)
    if not isinstance(listed, dict) or listed.get("success") is False:
        return fail(
            "RequestFailed",
            (listed or {}).get("message") if isinstance(listed, dict) else "Dictionaries could not be listed",
            (listed or {}).get("status") if isinstance(listed, dict) else 400,
        )
    items = [{"name": name} for name in (listed.get("items") or []) if str(name or "").strip()]
    return {"items": items}, 200


def list_dictionary_versions(blueprints, portfolio, name):
    dictionary_name = str(name or "").strip()
    versions, error = _versions(blueprints, portfolio, dictionary_name)
    if error:
        return error
    if not versions:
        return fail("DictionaryNotFound", "Dictionary was not found", 404)
    return {"items": lifecycle.version_items(versions)}, 200


def deprecate_dictionary(blueprints, portfolio, name, version):
    dictionary_name = str(name or "").strip()
    dictionary_version = str(version or "").strip()
    if not dictionary_name or not dictionary_version:
        return fail("InvalidDictionary", "Dictionary name and version are required", 400)
    loaded = blueprints.get_dictionary(portfolio, dictionary_name, dictionary_version)
    if not _saved(loaded):
        return fail("DictionaryNotFound", "Dictionary was not found", 404)
    document = dict(loaded)
    document["status"] = "deprecated"
    stored, error = _store(blueprints, portfolio, dictionary_name, document)
    if error:
        return error
    return public_dictionary(stored), 200
