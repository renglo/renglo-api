"""Translate a /v1 document query into the operators DataController already accepts.

A query names an indexed field and a prefix of its value. This module does not
build DynamoDB expressions.
"""

from __future__ import annotations

from renglo.data.collection_index import indexed_fields, slot_for_field, slot_mapping


class DocumentQueryError(Exception):
    def __init__(self, error_type, message):
        super().__init__(message)
        self.error_type = error_type


def sort_direction(sort):
    """Map the documented sort shapes onto the asc/desc string /_query stores."""
    if sort in ("asc", "desc"):
        return sort
    if isinstance(sort, dict):
        return "desc" if sort.get("direction") == "desc" else "asc"
    if isinstance(sort, list):
        for item in sort:
            if item == "desc":
                return "desc"
            if isinstance(item, dict) and item.get("direction") == "desc":
                return "desc"
        return "asc"
    return "asc"


def _listed(blueprint):
    names = [item["field"] for item in indexed_fields(blueprint)]
    return ", ".join(names) if names else "none"


def translate_document_query(blueprint, query):
    """Return the operator payload get_a_b_query already accepts.

    Raises DocumentQueryError when the field is not indexed.
    """
    query = query or {}
    direction = sort_direction(query.get("sort"))
    mapping, error = slot_mapping(blueprint)
    if error:
        raise DocumentQueryError("UnindexedFilter", error)
    indexed = indexed_fields(blueprint)
    field = query.get("index")
    prefix = query.get("prefix")
    filt = query.get("filter")
    if not field and isinstance(filt, dict) and len(filt) == 1:
        field = next(iter(filt))
        if prefix is None:
            prefix = filt.get(field)
    if not field and len(indexed) == 1:
        field = indexed[0]["field"]
    if not field and mapping.get("a") == "":
        return {"operator": "begins_with", "value": "" if prefix is None else str(prefix), "sort": direction}
    if not field:
        raise DocumentQueryError(
            "UnindexedFilter",
            f"Name an indexed field. Indexed fields: {_listed(blueprint)}",
        )
    if slot_for_field(blueprint, str(field)) is None:
        raise DocumentQueryError(
            "UnindexedFilter",
            f'"{field}" is not indexed. Indexed fields: {_listed(blueprint)}',
        )
    value = "" if prefix is None else str(prefix)
    return {
        "operator": "begins_with",
        "value": value,
        "index": str(field),
        "sort": direction,
    }
