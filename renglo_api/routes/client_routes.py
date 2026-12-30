"""Client /v1 routes.

App routes take the portfolio id. Instance routes take the portfolio id and
the org id. Handlers call AuthController, BlueprintController,
DataController, or SchdController.
"""

from functools import wraps

from flask import Blueprint, jsonify, request

from renglo.auth.auth_controller import AuthController
from renglo.auth.request_identity import auth_required, current_claims, current_identity
from renglo.blueprint.blueprint_controller import BlueprintController
from renglo.data.data_controller import DataController
from renglo.schd.schd_controller import SchdController

from ..client.contracts import (
    deprecate_schema,
    get_schema,
    list_schemas,
    list_versions as list_schema_versions,
    new_schema,
    publish_schema,
    transform_schema,
)
from ..client.dictionaries import (
    deprecate_dictionary,
    get_dictionary,
    list_dictionaries,
    list_dictionary_versions,
    new_dictionary,
    publish_dictionary,
    transform_dictionary,
)
from ..client.ontologies import (
    deprecate_ontology,
    get_ontology,
    list_ontologies,
    list_ontology_versions,
    new_ontology,
    publish_ontology,
    transform_ontology,
)
from ..client.data_types import (
    create_data_type,
    get_data_type,
    update_data_type,
)
from ..client.documents import (
    authorize_documents,
    create_document as insert_document,
    delete_document as remove_document,
    get_document as read_document,
    list_documents as read_documents,
    query_documents as search_documents,
    update_document as patch_document,
)
from ..client.groups import (
    contract_access,
    add_member as enroll_member,
    create_group as open_group,
    delete_group as close_group,
    get_group as read_group,
    list_groups as read_groups,
    list_members as read_members,
    remove_member as drop_member,
    update_group as revise_group,
)
from ..client.maintainers import (
    add_maintainer as appoint_maintainer,
    list_maintainers as read_maintainers,
    remove_maintainer as dismiss_maintainer,
)
from ..client.policies import (
    get_access_model as read_access_model,
    grant as give_grant,
    list_grants as read_grants,
    migrate_access_model as move_access_model,
    revoke as take_grant,
    attach_policy as give_policy,
    create_policy as write_policy,
    delete_policy as remove_policy,
    detach_policy as take_policy,
    explain as explain_decision,
    get_mode as read_policy_mode,
    get_policy as read_policy,
    instantiate_template as copy_template,
    list_group_policies as read_group_policies,
    list_policies as read_policies,
    list_policy_groups as read_policy_groups,
    list_templates as read_templates,
    set_mode as write_policy_mode,
    update_policy as revise_policy,
)
from ..client.projects import (
    assign_extension as grant_extension,
    create_app as open_app,
    create_instance as open_instance,
    delete_instance as close_instance,
    get_app as read_app,
    get_instance as read_instance,
    list_apps as read_apps,
    list_instances as read_instances,
    rename_instance as retitle_instance,
    update_app as revise_app,
)


app_client = Blueprint('app_client', __name__, url_prefix='/v1')

DAC = None
AUC = None
BPC = None
SHC = None


@app_client.record_once
def on_load(state):
    global DAC, AUC, BPC, SHC
    config = state.app.renglo_config
    DAC = DataController(config=config)
    AUC = AuthController(config=config)
    BPC = BlueprintController(config=config)
    SHC = SchdController(config=config)


def _team_id():
    claims = current_claims() or {}
    return claims.get('team_id') or claims.get('custom:team_id') or None


def _json():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _respond(result):
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], dict):
        body, status = result
        return jsonify(body), status
    return jsonify(result), 200


@app_client.route('/apps', methods=['GET'])
@auth_required
def list_apps():
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(read_apps(AUC, user_id))


@app_client.route('/apps', methods=['POST'])
@auth_required
def create_app():
    body = _json()
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(open_app(AUC, user_id, body.get("name")))


@app_client.route('/apps/<string:app_id>', methods=['GET'])
@auth_required
def get_app(app_id):
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(read_app(AUC, user_id, app_id))


@app_client.route('/apps/<string:app_id>', methods=['PATCH'])
@auth_required
def update_app(app_id):
    body = _json()
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(revise_app(AUC, user_id, app_id, body))


@app_client.route('/apps/<string:app_id>/instances', methods=['GET'])
@auth_required
def list_instances(app_id):
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(read_instances(AUC, user_id, app_id))


@app_client.route('/apps/<string:app_id>/instances', methods=['POST'])
@auth_required
def create_instance(app_id):
    body = _json()
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(open_instance(AUC, user_id, app_id, body.get("name")))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>', methods=['GET'])
@auth_required
def get_instance(app_id, instance_id):
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(read_instance(AUC, user_id, app_id, instance_id))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>', methods=['PATCH'])
@auth_required
def rename_instance(app_id, instance_id):
    body = _json()
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(retitle_instance(AUC, user_id, app_id, instance_id, body))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>', methods=['DELETE'])
@auth_required
def delete_instance(app_id, instance_id):
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(close_instance(AUC, user_id, app_id, instance_id))


@app_client.route('/apps/<string:app_id>/extensions', methods=['POST'])
@auth_required
def assign_app_extension(app_id):
    body = _json()
    user_id = (current_identity() or {}).get("user_id") or ""
    return _respond(grant_extension(
        AUC,
        SHC,
        user_id,
        app_id,
        body.get("handle"),
    ))


def _caller_id():
    return (current_identity() or {}).get("user_id") or ""


@app_client.route('/apps/<string:app_id>/authorization/maintainers', methods=['GET'])
@auth_required
def list_maintainers_route(app_id):
    return _respond(read_maintainers(AUC, _caller_id(), app_id))


@app_client.route('/apps/<string:app_id>/authorization/maintainers', methods=['POST'])
@auth_required
def add_maintainer_route(app_id):
    body = _json()
    return _respond(appoint_maintainer(
        AUC, _caller_id(), app_id, member_id=body.get("userId"), email=body.get("email"),
    ))


@app_client.route('/apps/<string:app_id>/authorization/maintainers/<string:member_id>', methods=['DELETE'])
@auth_required
def remove_maintainer_route(app_id, member_id):
    return _respond(dismiss_maintainer(AUC, _caller_id(), app_id, member_id))


@app_client.route('/apps/<string:app_id>/authorization/groups', methods=['GET'])
@auth_required
def list_groups_route(app_id):
    return _respond(read_groups(AUC, _caller_id(), app_id))


@app_client.route('/apps/<string:app_id>/authorization/groups', methods=['POST'])
@auth_required
def create_group_route(app_id):
    return _respond(open_group(AUC, _caller_id(), app_id, _json()))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>', methods=['GET'])
@auth_required
def get_group_route(app_id, group_id):
    return _respond(read_group(AUC, _caller_id(), app_id, group_id))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>', methods=['PATCH'])
@auth_required
def update_group_route(app_id, group_id):
    return _respond(revise_group(AUC, _caller_id(), app_id, group_id, _json()))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>', methods=['DELETE'])
@auth_required
def delete_group_route(app_id, group_id):
    return _respond(close_group(
        AUC, _caller_id(), app_id, group_id, confirm_name=_json().get("confirmName"),
    ))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>/members', methods=['GET'])
@auth_required
def list_members_route(app_id, group_id):
    return _respond(read_members(AUC, _caller_id(), app_id, group_id))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>/members', methods=['PUT'])
@auth_required
def add_member_by_email_route(app_id, group_id):
    body = _json()
    return _respond(enroll_member(
        AUC, _caller_id(), app_id, group_id,
        member_id=body.get("userId"), email=body.get("email"),
    ))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>/members/<string:member_id>', methods=['PUT'])
@auth_required
def add_member_route(app_id, group_id, member_id):
    return _respond(enroll_member(AUC, _caller_id(), app_id, group_id, member_id=member_id))


@app_client.route('/apps/<string:app_id>/authorization/groups/<string:group_id>/members/<string:member_id>', methods=['DELETE'])
@auth_required
def remove_member_route(app_id, group_id, member_id):
    return _respond(drop_member(AUC, _caller_id(), app_id, group_id, member_id))


_AUTH = '/apps/<string:app_id>/authorization'


@app_client.route(_AUTH + '/policies', methods=['GET'])
@auth_required
def list_policies_route(app_id):
    return _respond(read_policies(AUC, _caller_id(), app_id))


@app_client.route(_AUTH + '/policies', methods=['POST'])
@auth_required
def create_policy_route(app_id):
    return _respond(write_policy(AUC, _caller_id(), app_id, _json()))


@app_client.route(_AUTH + '/policies/<string:policy_id>', methods=['GET'])
@auth_required
def get_policy_route(app_id, policy_id):
    return _respond(read_policy(AUC, _caller_id(), app_id, policy_id))


@app_client.route(_AUTH + '/policies/<string:policy_id>', methods=['PATCH'])
@auth_required
def update_policy_route(app_id, policy_id):
    return _respond(revise_policy(AUC, _caller_id(), app_id, policy_id, _json()))


@app_client.route(_AUTH + '/policies/<string:policy_id>', methods=['DELETE'])
@auth_required
def delete_policy_route(app_id, policy_id):
    return _respond(remove_policy(AUC, _caller_id(), app_id, policy_id))


@app_client.route(_AUTH + '/policies/<string:policy_id>/attachments', methods=['GET'])
@auth_required
def list_policy_attachments_route(app_id, policy_id):
    return _respond(read_policy_groups(AUC, _caller_id(), app_id, policy_id))


@app_client.route(_AUTH + '/policy-templates', methods=['GET'])
@auth_required
def list_policy_templates_route(app_id):
    return _respond(read_templates(AUC, _caller_id(), app_id))


@app_client.route(_AUTH + '/policy-templates/<string:extension>/<string:template>/instances', methods=['POST'])
@auth_required
def instantiate_policy_template_route(app_id, extension, template):
    return _respond(copy_template(AUC, _caller_id(), app_id, extension, template, _json()))


@app_client.route(_AUTH + '/groups/<string:group_id>/policies', methods=['GET'])
@auth_required
def list_group_policies_route(app_id, group_id):
    return _respond(read_group_policies(AUC, _caller_id(), app_id, group_id))


@app_client.route(
    _AUTH + '/groups/<string:group_id>/policies/<string:policy_id>/instances/<string:instance_id>',
    methods=['PUT'],
)
@auth_required
def attach_policy_route(app_id, group_id, policy_id, instance_id):
    return _respond(give_policy(AUC, _caller_id(), app_id, group_id, policy_id, instance_id))


@app_client.route(
    _AUTH + '/groups/<string:group_id>/policies/<string:policy_id>/instances/<string:instance_id>',
    methods=['DELETE'],
)
@auth_required
def detach_policy_route(app_id, group_id, policy_id, instance_id):
    return _respond(take_policy(AUC, _caller_id(), app_id, group_id, policy_id, instance_id))


@app_client.route(_AUTH + '/policy-mode', methods=['GET'])
@auth_required
def get_policy_mode_route(app_id):
    return _respond(read_policy_mode(AUC, _caller_id(), app_id))


@app_client.route(_AUTH + '/policy-mode', methods=['PUT'])
@auth_required
def set_policy_mode_route(app_id):
    return _respond(write_policy_mode(AUC, _caller_id(), app_id, _json()))


@app_client.route(_AUTH + '/explain', methods=['POST'])
@auth_required
def explain_route(app_id):
    return _respond(explain_decision(AUC, _caller_id(), app_id, _json()))


_GRANTS = _AUTH + '/groups/<string:group_id>/grants'
_GRANT = _GRANTS + '/<string:extension>/instances/<string:instance_id>'


@app_client.route(_GRANTS, methods=['GET'])
@auth_required
def list_grants_route(app_id, group_id):
    return _respond(read_grants(AUC, _caller_id(), app_id, group_id))


@app_client.route(_GRANT, methods=['PUT'])
@auth_required
def grant_route(app_id, group_id, extension, instance_id):
    return _respond(give_grant(AUC, _caller_id(), app_id, group_id, extension, instance_id))


@app_client.route(_GRANT, methods=['DELETE'])
@auth_required
def revoke_route(app_id, group_id, extension, instance_id):
    return _respond(take_grant(AUC, _caller_id(), app_id, group_id, extension, instance_id))


@app_client.route(_AUTH + '/access-model', methods=['GET'])
@auth_required
def get_access_model_route(app_id):
    return _respond(read_access_model(AUC, _caller_id(), app_id))


@app_client.route(_AUTH + '/access-model/migrate', methods=['POST'])
@auth_required
def migrate_access_model_route(app_id):
    return _respond(move_access_model(AUC, _caller_id(), app_id))


def _contract_guard(view):
    @wraps(view)
    def guarded(app_id, **kwargs):
        refused = contract_access(AUC, _caller_id(), app_id, write=request.method != 'GET')
        if refused:
            return _respond(refused)
        return view(app_id, **kwargs)
    return guarded


def _document_guard(verb):
    def decorator(view):
        @wraps(view)
        def guarded(app_id, instance_id, schema, **kwargs):
            refused = authorize_documents(DAC, app_id, instance_id, schema, verb)
            if refused:
                return _respond(refused)
            return view(app_id, instance_id, schema, **kwargs)
        return guarded
    return decorator


def _document_fields(body):
    """Unwrap `{data}` from an update. Any other body is the document."""
    if isinstance(body.get('data'), dict) and set(body) <= {'data', 'upsert', '_upsert'}:
        return body.get('data') or {}
    return {
        key: value
        for key, value in body.items()
        if key not in ('upsert', '_upsert')
    }


@app_client.route('/apps/<string:app_id>/data-types', methods=['POST'])
@auth_required
@_contract_guard
def create_data_type_route(app_id):
    body = _json()
    return _respond(create_data_type(BPC, app_id, body.get('name'), body.get('definition') or {}))


@app_client.route('/apps/<string:app_id>/data-types/<string:name>', methods=['GET'])
@auth_required
@_contract_guard
def get_data_type_route(app_id, name):
    return _respond(get_data_type(BPC, app_id, name, version=request.args.get('version')))


@app_client.route('/apps/<string:app_id>/data-types/<string:name>', methods=['PATCH'])
@auth_required
@_contract_guard
def update_data_type_route(app_id, name):
    return _respond(update_data_type(BPC, app_id, name, _json()))


@app_client.route('/apps/<string:app_id>/contracts/schemas', methods=['POST'])
@auth_required
@_contract_guard
def new_schema_route(app_id):
    body = _json()
    return _respond(new_schema(BPC, app_id, body.get('name'), body.get('schema') or {}))


@app_client.route('/apps/<string:app_id>/contracts/schemas', methods=['GET'])
@auth_required
@_contract_guard
def list_schemas_route(app_id):
    return _respond(list_schemas(BPC, app_id))


@app_client.route('/apps/<string:app_id>/contracts/schemas/<string:name>', methods=['GET'])
@auth_required
@_contract_guard
def get_schema_route(app_id, name):
    body, status = get_schema(BPC, app_id, name, version=request.args.get('version'))
    if status == 200 and isinstance(body, dict) and hasattr(DAC, "index_status"):
        extra = DAC.index_status(app_id, name)
        if extra:
            body["indexed"] = extra.get("indexed") or body.get("indexed") or []
            body["staleVersions"] = extra.get("staleVersions") or []
            body["staleDocuments"] = extra.get("staleDocuments")
    return _respond((body, status))


@app_client.route('/apps/<string:app_id>/contracts/schemas/<string:name>/transform', methods=['POST'])
@auth_required
@_contract_guard
def transform_schema_route(app_id, name):
    return _respond(transform_schema(BPC, app_id, name, _json().get('steps') or []))


@app_client.route('/apps/<string:app_id>/contracts/schemas/<string:name>/publish', methods=['POST'])
@auth_required
@_contract_guard
def publish_schema_route(app_id, name):
    return _respond(publish_schema(BPC, app_id, name))


@app_client.route('/apps/<string:app_id>/contracts/schemas/<string:name>/versions', methods=['GET'])
@auth_required
@_contract_guard
def list_schema_versions_route(app_id, name):
    return _respond(list_schema_versions(BPC, app_id, name))


@app_client.route(
    '/apps/<string:app_id>/contracts/schemas/<string:name>/versions/<string:version>/deprecate',
    methods=['POST'],
)
@auth_required
@_contract_guard
def deprecate_schema_route(app_id, name, version):
    return _respond(deprecate_schema(BPC, app_id, name, version))


@app_client.route('/apps/<string:app_id>/contracts/ontologies', methods=['POST'])
@auth_required
@_contract_guard
def new_ontology_route(app_id):
    body = _json()
    return _respond(new_ontology(BPC, app_id, body.get('name'), body.get('ontology') or {}))


@app_client.route('/apps/<string:app_id>/contracts/ontologies', methods=['GET'])
@auth_required
@_contract_guard
def list_ontologies_route(app_id):
    return _respond(list_ontologies(BPC, app_id))


@app_client.route('/apps/<string:app_id>/contracts/ontologies/<string:name>', methods=['GET'])
@auth_required
@_contract_guard
def get_ontology_route(app_id, name):
    return _respond(get_ontology(BPC, app_id, name, version=request.args.get('version')))


@app_client.route('/apps/<string:app_id>/contracts/ontologies/<string:name>/transform', methods=['POST'])
@auth_required
@_contract_guard
def transform_ontology_route(app_id, name):
    return _respond(transform_ontology(BPC, app_id, name, _json().get('steps') or []))


@app_client.route('/apps/<string:app_id>/contracts/ontologies/<string:name>/publish', methods=['POST'])
@auth_required
@_contract_guard
def publish_ontology_route(app_id, name):
    return _respond(publish_ontology(BPC, app_id, name))


@app_client.route('/apps/<string:app_id>/contracts/ontologies/<string:name>/versions', methods=['GET'])
@auth_required
@_contract_guard
def list_ontology_versions_route(app_id, name):
    return _respond(list_ontology_versions(BPC, app_id, name))


@app_client.route(
    '/apps/<string:app_id>/contracts/ontologies/<string:name>/versions/<string:version>/deprecate',
    methods=['POST'],
)
@auth_required
@_contract_guard
def deprecate_ontology_route(app_id, name, version):
    return _respond(deprecate_ontology(BPC, app_id, name, version))


@app_client.route('/apps/<string:app_id>/contracts/dictionaries', methods=['POST'])
@auth_required
@_contract_guard
def new_dictionary_route(app_id):
    body = _json()
    return _respond(new_dictionary(BPC, app_id, body.get('name'), body.get('dictionary') or {}))


@app_client.route('/apps/<string:app_id>/contracts/dictionaries', methods=['GET'])
@auth_required
@_contract_guard
def list_dictionaries_route(app_id):
    return _respond(list_dictionaries(BPC, app_id))


@app_client.route('/apps/<string:app_id>/contracts/dictionaries/<string:name>', methods=['GET'])
@auth_required
@_contract_guard
def get_dictionary_route(app_id, name):
    return _respond(get_dictionary(BPC, app_id, name, version=request.args.get('version')))


@app_client.route('/apps/<string:app_id>/contracts/dictionaries/<string:name>/transform', methods=['POST'])
@auth_required
@_contract_guard
def transform_dictionary_route(app_id, name):
    return _respond(transform_dictionary(BPC, app_id, name, _json().get('steps') or []))


@app_client.route('/apps/<string:app_id>/contracts/dictionaries/<string:name>/publish', methods=['POST'])
@auth_required
@_contract_guard
def publish_dictionary_route(app_id, name):
    return _respond(publish_dictionary(BPC, app_id, name))


@app_client.route('/apps/<string:app_id>/contracts/dictionaries/<string:name>/versions', methods=['GET'])
@auth_required
@_contract_guard
def list_dictionary_versions_route(app_id, name):
    return _respond(list_dictionary_versions(BPC, app_id, name))


@app_client.route(
    '/apps/<string:app_id>/contracts/dictionaries/<string:name>/versions/<string:version>/deprecate',
    methods=['POST'],
)
@auth_required
@_contract_guard
def deprecate_dictionary_route(app_id, name, version):
    return _respond(deprecate_dictionary(BPC, app_id, name, version))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>/documents/<string:schema>', methods=['POST'])
@auth_required
@_document_guard('post')
def create_document(app_id, instance_id, schema):
    return _respond(insert_document(
        DAC, AUC, BPC, app_id, instance_id, schema, _json(), team_id=_team_id(),
    ))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>/documents/<string:schema>', methods=['GET'])
@auth_required
@_document_guard('query')
def list_documents(app_id, instance_id, schema):
    limit = request.args.get('limit', default=20, type=int)
    cursor = request.args.get('cursor') or request.args.get('lastkey')
    schema_version = request.args.get('schemaVersion')
    return _respond(read_documents(
        DAC, app_id, instance_id, schema, limit=limit, cursor=cursor, schema_version=schema_version,
    ))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>/documents/<string:schema>/query', methods=['POST'])
@auth_required
@_document_guard('query')
def query_documents(app_id, instance_id, schema):
    return _respond(search_documents(DAC, BPC, app_id, instance_id, schema, _json()))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>/documents/<string:schema>/<string:doc_id>', methods=['GET'])
@auth_required
@_document_guard('get')
def get_document(app_id, instance_id, schema, doc_id):
    return _respond(read_document(DAC, app_id, instance_id, schema, doc_id))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>/documents/<string:schema>/<string:doc_id>', methods=['PATCH'])
@auth_required
@_document_guard('put')
def update_document(app_id, instance_id, schema, doc_id):
    return _respond(patch_document(DAC, app_id, instance_id, schema, doc_id, _document_fields(_json())))


@app_client.route('/apps/<string:app_id>/instances/<string:instance_id>/documents/<string:schema>/<string:doc_id>', methods=['DELETE'])
@auth_required
@_document_guard('delete')
def delete_document(app_id, instance_id, schema, doc_id):
    return _respond(remove_document(DAC, app_id, instance_id, schema, doc_id))
