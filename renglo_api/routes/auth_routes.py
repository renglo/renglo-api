#app_auth.py
from flask import Flask, redirect, request, session, url_for,Blueprint, jsonify, current_app
from renglo.common import *
import re
import json

from renglo.auth.auth_controller import AuthController
from renglo.auth.extension_config import initialize_assigned_extension
from renglo_api.auth_providers import public_auth_providers
from renglo.auth.request_identity import auth_required, current_claims, current_identity

app_auth = Blueprint('app_auth', __name__, template_folder='templates',url_prefix='/_auth')

# Controllers - will be initialized when blueprint is registered
AUC = None

@app_auth.record_once
def on_load(state):
    """Initialize controllers with config when blueprint is registered."""
    global AUC
    config = state.app.renglo_config
    AUC = AuthController(config=config)


# WILL DEPRECATE : Use the get_current_user() in auth_controller instead
def get_current_user():
    identity = current_identity()
    if identity["user_id"]:
        return identity["user_id"]
    raise KeyError("username")


def authorization_check(app_id,action,entity_id=''):

    user_id = get_current_user()
    current_app.logger.debug('Checking whether '+ str(user_id) +' is authorized to run '+ str(action) +' in app '+ str(app_id) + ' on entity '+ str(entity_id))
    return {
            "success":True, 
            "message": "Authorized", 
            "status" :200
            }



@app_auth.route('/providers', methods=['GET'])
def list_auth_providers():
    '''Enabled authentication methods. No credentials.'''
    providers = public_auth_providers(current_app.config.get('AUTH_PROVIDERS'))
    return jsonify({'providers': providers}), 200


@app_auth.route('/', methods=['GET'])
@auth_required
def index():
    #Nothing to show here yet
    return jsonify(message='')


def detect_injection_characters(input_string):
    # Pattern excludes periods (.), @ symbol, dashes (-), and underscores (_) commonly used in emails
    pattern = r'[{};:\/\'\"\\\(\)\[\]\$\|&<>]'
    
    # Find all matches of potentially harmful characters
    injection_chars = re.findall(pattern, input_string)
    
    if injection_chars:
        return True 
    else:
        return False 
    

def remove_non_alphanum(input_string):
    # Keep alphanumeric characters and spaces
    return re.sub(r'[^a-zA-Z0-9\s]', '', input_string)
    

def validate_payload(payload,allowed_keys):


    if any(key not in allowed_keys for key in payload):
        return {
            "success": False,
            "message": "Payload contains invalid attributes",
            "status": 400
        }
     

    clean_payload = {}
    for key in allowed_keys: 
        if key in payload:
            if key == 'tags':
                clean_payload[key] = sanitize_entity_tags(payload[key])
            elif key == 'preferences':
                clean_payload[key] = sanitize_entity_preferences(payload[key])
            elif isinstance(payload[key], str) and detect_injection_characters(payload[key]):
                current_app.logger.debug('Injection detected:'+str(payload[key]))
                continue
            else:
                clean_payload[key] = payload[key]

    return {
            "success":True, 
            "message": "Payload sanitized", 
            "document": clean_payload,
            "status" :400
            }


#-------------------------------------------------ROUTES/USERS


@app_auth.route('/user/invite', methods=['POST'])
@auth_required
def invite_user_post():
    '''
    Invites user to a team
    '''

    raw_payload = request.get_json()
    required_keys = ['email','team_id','portfolio_id'] 
    if not all(key in raw_payload for key in required_keys):
        return{
            "success":False, 
            "message": "Missing attributes", 
            "status" :400
            }

    response_1 = validate_payload(raw_payload,['email','team_id','portfolio_id'])
    if not response_1['success']:
        return jsonify(response_1), response_1['status']
    
    payload = response_1['document']
    #current_app.logger.debug('Payload:'+str(payload))

    response_2 = authorization_check('_auth','inviteUser',entity_id = payload['team_id'])
    if not response_2['success']:
        return response_2
    
    sender_id = get_current_user()
    identity = current_identity()
    sender_profile = {
        'name': identity.get('given_name', ''),
        'slot_a': identity.get('family_name', ''),
        'email': identity.get('email', ''),
    }
    response = AUC.invite_user(
        payload['email'],
        payload['team_id'],
        payload['portfolio_id'],
        sender_id,
        sender_profile=sender_profile,
    )

    return jsonify(response), response['status']


def _invite_sender():
    raw_payload = request.get_json() or {}
    required_keys = ['email', 'team_id', 'portfolio_id']
    if not all(key in raw_payload for key in required_keys):
        return {
            "success": False,
            "message": "Missing attributes",
            "status": 400,
        }, None, None
    response_1 = validate_payload(raw_payload, ['email', 'team_id', 'portfolio_id'])
    if not response_1['success']:
        return response_1, None, None
    identity = current_identity()
    sender_profile = {
        'name': identity.get('given_name', ''),
        'slot_a': identity.get('family_name', ''),
        'email': identity.get('email', ''),
    }
    return response_1['document'], get_current_user(), sender_profile


@app_auth.route('/user/invite/email', methods=['POST'])
@auth_required
def invite_user_email():
    '''Send the current team invitation to its address. Does not mint a new link.'''
    payload, sender_id, sender_profile = _invite_sender()
    if sender_id is None:
        return jsonify(payload), payload['status']
    response = AUC.send_team_invite_email(
        payload['email'],
        payload['team_id'],
        payload['portfolio_id'],
        sender_id,
        sender_profile=sender_profile,
    )
    return jsonify(response), response['status']


@app_auth.route('/user/invite/link', methods=['POST'])
@auth_required
def invite_user_link():
    '''Replace an invitation link. The previous link stops working.'''
    payload, sender_id, sender_profile = _invite_sender()
    if sender_id is None:
        return jsonify(payload), payload['status']
    response = AUC.regenerate_team_invite(
        payload['email'],
        payload['team_id'],
        payload['portfolio_id'],
        sender_id,
        sender_profile=sender_profile,
    )
    return jsonify(response), response['status']


def _signed_in_identity():
    """User id and email from the signed-in token, with the user document as backup."""
    identity = current_identity()
    user_id = identity["user_id"]
    email = (identity.get("email") or "").strip()
    if not email and user_id:
        entity = AUC.get_entity('user', user_id=user_id)
        if entity.get('success'):
            email = ((entity.get('document') or {}).get('email') or '').strip()
    return user_id, email


@app_auth.route('/user/invites', methods=['GET'])
@auth_required
def list_my_invites():
    '''Pending team invitations for the signed-in email. Joining waits for accept.'''
    _user_id, email = _signed_in_identity()
    response = AUC.list_pending_invites(email)
    return jsonify(response), response['status']


@app_auth.route('/user/invites/accept', methods=['POST'])
@auth_required
def accept_my_invite():
    '''Add the signed-in person to a team only after they agree.'''
    user_id, email = _signed_in_identity()
    payload = request.get_json() or {}
    response = AUC.accept_team_invite(email, user_id, payload.get('team_id'))
    return jsonify(response), response['status']


@app_auth.route('/user/invites/decline', methods=['POST'])
@auth_required
def decline_my_invite():
    '''Remove a pending invitation without adding the person to the team.'''
    _user_id, email = _signed_in_identity()
    payload = request.get_json() or {}
    response = AUC.decline_team_invite(email, payload.get('team_id'))
    return jsonify(response), response['status']


@app_auth.route('/teams/<string:team_id>/join', methods=['GET', 'POST', 'DELETE'])
@auth_required
def team_join_code(team_id):
    '''Open invitation code for one team. Membership is unchanged until approval.'''
    if not authorization_check('_auth', 'inviteUser', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    sender_id = get_current_user()
    portfolio_id, error = AUC._team_portfolio_or_error(team_id)
    if error:
        return jsonify(error), error['status']
    if request.method == 'GET':
        response = AUC.get_team_join_code(team_id, portfolio_id, sender_id)
    elif request.method == 'POST':
        response = AUC.issue_team_join_code(team_id, portfolio_id, sender_id, replace=False)
    else:
        response = AUC.revoke_team_join_code(team_id, portfolio_id, sender_id)
    return jsonify(response), response['status']


@app_auth.route('/teams/<string:team_id>/join/regenerate', methods=['POST'])
@auth_required
def regenerate_team_join_code(team_id):
    if not authorization_check('_auth', 'inviteUser', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    sender_id = get_current_user()
    portfolio_id, error = AUC._team_portfolio_or_error(team_id)
    if error:
        return jsonify(error), error['status']
    response = AUC.issue_team_join_code(team_id, portfolio_id, sender_id, replace=True)
    return jsonify(response), response['status']


@app_auth.route('/join', methods=['POST'])
@auth_required
def redeem_join_code():
    '''Record an access request for the signed-in user. Does not add them to the team.'''
    payload = request.get_json() or {}
    response = AUC.redeem_join_code(get_current_user(), payload.get('token'))
    return jsonify(response), response['status']


@app_auth.route('/teams/<string:team_id>/access/<string:user_id>/approve', methods=['POST'])
@auth_required
def approve_team_access(team_id, user_id):
    if not authorization_check('_auth', 'inviteUser', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.approve_team_access(team_id, user_id, get_current_user())
    return jsonify(response), response['status']


@app_auth.route('/teams/<string:team_id>/access/<string:user_id>/reject', methods=['POST'])
@auth_required
def reject_team_access(team_id, user_id):
    if not authorization_check('_auth', 'inviteUser', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.reject_team_access(team_id, user_id, get_current_user())
    return jsonify(response), response['status']


@app_auth.route('/portfolios/<string:portfolio_id>/core-teams', methods=['GET'])
@auth_required
def portfolio_core_teams(portfolio_id):
    '''Admin and staff team ids inside one portfolio the caller already belongs to.'''
    response = AUC.core_teams_for_member(portfolio_id, get_current_user())
    return jsonify(response), response['status']


@app_auth.route('/user/invite', methods=['PUT'])
#@auth_required > NO AUTH REQUIRED BECAUSE ANONYMOUS UNAUTHENTICATED USER IS SOLVING THE CHALLENGE
def invite_user_put():
    '''
    Verifies that hash and email make a valid invitation 
    '''
    payload = request.get_json()
    # Check for minimum requirements
    required_keys = ['code','email','first','last','pass'] 
    if not all(key in payload for key in required_keys):
        return{
            "success":False, 
            "message": "Missing attributes", 
            "status" :400
            }

    response = AUC.invite_create_user_funnel(**payload)

    return jsonify(response), response['status']



@app_auth.route('/user/token', methods=['GET'])
@auth_required
def get_user_token():
    '''
    Returns JWT token from the Authorization header
    '''
    
    if not authorization_check('_auth','getJWT'):
        return False

    # Get the raw JWT token from the Authorization header
    auth_header = request.headers.get('Authorization')
    if auth_header and auth_header.startswith('Bearer '):
        token = auth_header.split(' ')[1]  # Get the token part after 'Bearer '
        return {'success': True, 'output': token}, 200
    else:      
        return {'success': False, 'message': 'No valid token found'}, 400

    

@app_auth.route('/user', methods=['GET'])
@auth_required
def get_user():
    '''
    Returns User document
    '''

    if not authorization_check('_auth','getOwnUser'):
        return False

    identity = current_identity()
    if identity["username"]:
        user_id = identity["user_id"]
    else:
        user_id = create_md5_hash(identity["claims"]["username"], 9)
    data = {}
    data['user_id'] = user_id
    
    type = 'user'
    response = AUC.get_entity(type,**data)
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']



@app_auth.route('/user', methods=['PUT'])
@auth_required
def update_user():
    '''
    Updates an attribute of an existing user 
    or creates a new user document if it doesn't exist

    - We are using /user[PUT] to create the new user 
    document as /user[POST] won't exist to avoid creating an explicit
    endpoint to create users. We are only creating a new user document indirectly
    if it is discovered that it doesn't exist. 
    - We are only allowing partial PUTs in the user document to avoid attempts
    to override certain parts of the documents that shouldn't be requested directly. 
    '''

    #AUTH-CHECK
    if not authorization_check('_auth','modifyOwnUser'):
        return False
    
    identity = current_identity()
    if identity["username"]:
        user_id = identity["user_id"]
    else:
        user_id = create_md5_hash(identity["claims"]["username"], 9)
    name = identity.get("given_name", "")
    last = identity.get("family_name", "")
    email = identity.get("email", "")
    
    data = {}
    #We don't acquire the user_id from the request or the url. Instead we will get it from the AccessToken
    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = user_id
    data['name'] = name
    data['slot_a'] = last
    data['email'] = email
    raw_payload = request.get_json() or {}
    if 'tags' in raw_payload:
        raw_payload['tags'] = sanitize_entity_tags(raw_payload['tags'])
    if 'preferences' in raw_payload:
        raw_payload['preferences'] = sanitize_entity_preferences(raw_payload['preferences'])
    data['payload'] = raw_payload
    
    type = 'user'
    response = AUC.update_entity(type,**data)
    if response.get('success'):
        identity = AUC.record_federated_identities(current_claims())
        if not identity.get('success'):
            current_app.logger.error(
                'Federated identity was not recorded: %s',
                identity.get('message'),
            )
            return jsonify(identity), identity.get('status', 409)
    return jsonify(response), response['status']



@app_auth.route('/user/profile', methods=['PUT'])
@auth_required
def update_user_profile():
    '''Update the signed-in user's first and last name.'''
    if not authorization_check('_auth', 'modifyOwnUser'):
        return False

    payload = request.get_json() or {}
    first = (payload.get('first') or payload.get('name') or '').strip()
    last = (payload.get('last') or payload.get('slot_a') or '').strip()

    identity = current_identity()
    if identity["username"]:
        cognito_username = identity["username"]
        user_id = identity["user_id"]
    else:
        cognito_username = identity["claims"]["username"]
        user_id = create_md5_hash(cognito_username, 9)

    response = AUC.update_user_profile(
        user_id=user_id,
        cognito_username=cognito_username,
        first_name=first,
        last_name=last,
    )
    return jsonify(response), response['status']



#-------------------------------------------------ROUTES/PORTFOLIOS


@app_auth.route('/tree/refresh', methods=['GET'])
@auth_required
def refresh_tree():
    response = AUC.refresh_user_tree(get_current_user())
    if response.get('success'):
        return jsonify(AUC.normalize_auth_tree(response['document'])), response['status']
    return jsonify(response), response.get('status', 500)
    
    
    

@app_auth.route('/tree', methods=['GET'])
@auth_required
def get_tree():

    #AUTH-CHECK
    if not authorization_check('_auth','ListOwnTree'):
        return False
    
    response = AUC.get_cached_tree(get_current_user())
    if response.get('success'):
        return jsonify(response['document']), 200
    return jsonify(response), response.get('status', 500)
    



@app_auth.route('/portfolios', methods=['GET'])
@auth_required
def list_portfolio():

    #AUTH-CHECK
    if not authorization_check('_auth','ListOwnPortfolio'):
        return False
    
    data = {}
    data['user_id'] = get_current_user()

    type = 'portfolio'
    response = AUC.list_entity(type,**data)
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']
    


#UPDATES TREE
@app_auth.route('/portfolios', methods=['POST'])
@auth_required
def create_portfolio():

    # AUTH-CHECK
    if not authorization_check('_auth', 'createOwnPortfolio'):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    
    response = AUC.create_portfolio_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']
    



@app_auth.route('/portfolios/<string:portfolio_id>', methods=['GET'])
@auth_required
def get_portfolio(portfolio_id):

    #AUTH-CHECK
    if not authorization_check('_auth','getPortfolio',entity_id=portfolio_id):
        return False
    
    data = {}
    data['portfolio_id'] = portfolio_id
    
    type = 'portfolio'
    response = AUC.get_entity(type,**data)
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']



#UPDATES TREE
@app_auth.route('/portfolios/<string:portfolio_id>', methods=['PUT'])
@auth_required
def update_portfolio(portfolio_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'updatePortfolio', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = {}
    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    
    payload = request.get_json()
    if payload is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400
    if 'tags' in payload:
        payload['tags'] = sanitize_entity_tags(payload['tags'])
    if 'preferences' in payload:
        payload['preferences'] = sanitize_entity_preferences(payload['preferences'])
    data['payload'] = payload
    
    type = 'portfolio'
    response = AUC.update_entity(type, **data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']


# UPDATES TREE
@app_auth.route('/portfolios/<string:portfolio_id>', methods=['DELETE'])
@auth_required
def delete_portfolio(portfolio_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'deletePortfolio', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id

    response = AUC.remove_portfolio_funnel(**data)

    if not response['success']:
        return jsonify(response), response['status']

    return jsonify(response['document']), response['status']


def _maintainer_target(payload):
    payload = payload or {}
    return {
        "maintainer_id": payload.get("user_id") or "",
        "email": payload.get("email") or "",
    }


@app_auth.route('/portfolios/<string:portfolio_id>/role', methods=['GET'])
@auth_required
def portfolio_role(portfolio_id):
    if not authorization_check('_auth', 'portfolioRole', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.portfolio_role(portfolio_id, user_id=get_current_user())
    if not response['success']:
        return jsonify(response), response['status']
    return jsonify(response['document']), response['status']


@app_auth.route('/portfolios/<string:portfolio_id>/maintainers', methods=['GET'])
@auth_required
def list_portfolio_maintainers(portfolio_id):
    if not authorization_check('_auth', 'listPortfolioMaintainers', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.list_portfolio_maintainers(
        portfolio_id,
        user_id=get_current_user(),
    )
    if not response['success']:
        return jsonify(response), response['status']
    return jsonify(response['document']), response['status']


@app_auth.route('/portfolios/<string:portfolio_id>/maintainers', methods=['POST'])
@auth_required
def assign_portfolio_maintainer(portfolio_id):
    if not authorization_check('_auth', 'assignPortfolioMaintainer', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    payload = request.get_json()
    if payload is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400
    target = _maintainer_target(payload)
    response = AUC.assign_portfolio_maintainer(
        portfolio_id,
        user_id=get_current_user(),
        **target,
    )
    return jsonify(response), response['status']


@app_auth.route(
    '/portfolios/<string:portfolio_id>/maintainers/<string:user_id>',
    methods=['DELETE'],
)
@auth_required
def remove_portfolio_maintainer(portfolio_id, user_id):
    if not authorization_check('_auth', 'removePortfolioMaintainer', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.remove_portfolio_maintainer(
        portfolio_id,
        maintainer_id=user_id,
        user_id=get_current_user(),
    )
    return jsonify(response), response['status']




#-------------------------------------------------ROUTES/ORGS
# _auth/orgs/* use a composed id : <PORTFOLIO_ID>-<ORG_ID>


@app_auth.route('/orgs/<string:portfolio_org_id>', methods=['GET'])
@auth_required
def get_org(portfolio_org_id):

    portfolio_id, org_id = portfolio_org_id.split('-', 1)

    #AUTH-CHECK
    if not authorization_check('_auth','getOrg',entity_id=portfolio_org_id):
        return False
    

    data = {}
    data['portfolio_id'] = portfolio_id
    data['org_id'] = org_id
    

    type = 'org'
    response = AUC.get_entity(type,**data)
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']



#UPDATES TREE
@app_auth.route('/orgs/<string:portfolio_org_id>', methods=['PUT'])
@auth_required
def update_org(portfolio_org_id):

    portfolio_id, org_id = portfolio_org_id.split('-', 1)

    # AUTH-CHECK
    if not authorization_check('_auth', 'updateOrg', entity_id=portfolio_org_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['org_id'] = org_id

    type = 'org'
    response = AUC.update_entity(type, **data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']



#UPDATES TREE
@app_auth.route('/orgs/<string:portfolio_id>', methods=['POST'])
@auth_required
def create_org(portfolio_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'createOrg', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    # Validate required keys in the payload
    required_keys = ['name']
    if not all(key in data for key in required_keys):
        return jsonify({"success": False, "message": "Missing required attributes", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id

    response = AUC.create_org_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']


#UPDATES TREE
@app_auth.route('/portfolios/<string:portfolio_id>/orgs/<string:org_id>', methods=['PUT'])
@auth_required
def put_org(portfolio_id, org_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'editOrgs', entity_id=org_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    payload = request.get_json()
    if payload is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    response_1 = validate_payload(payload, ['name', 'tags', 'preferences'])
    if not response_1['success']:
        return jsonify(response_1), response_1['status']
    
    data = {}
    data['payload'] = response_1['document']
    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['org_id'] = org_id

    response = AUC.update_entity('org', **data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']
    


# UPDATES TREE
@app_auth.route('/portfolios/<string:portfolio_id>/orgs/<string:org_id>', methods=['DELETE'])
@auth_required
def delete_org(portfolio_id, org_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'deleteOrgs', entity_id=org_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    # Get the request data
    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['org_id'] = org_id

    response = AUC.remove_org_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']


#-------------------------------------------------ROUTES/RINGS
# A ring is the entity for one document collection in a portfolio and org.


@app_auth.route('/portfolios/<string:portfolio_id>/orgs/<string:org_id>/rings', methods=['GET'])
@auth_required
def list_rings(portfolio_id, org_id):
    if not authorization_check('_auth', 'listRings', entity_id=org_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.list_entity(
        'ring',
        portfolio_id=portfolio_id,
        org_id=org_id,
        team_id=request.args.get('team_id'),
    )
    if not response.get('success'):
        return jsonify(response), response.get('status', 400)
    return jsonify(response), response.get('status', 200)


@app_auth.route('/portfolios/<string:portfolio_id>/orgs/<string:org_id>/rings/<string:ring_id>', methods=['GET'])
@auth_required
def get_ring(portfolio_id, org_id, ring_id):
    if not authorization_check('_auth', 'getRing', entity_id=ring_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.get_entity(
        'ring',
        portfolio_id=portfolio_id,
        org_id=org_id,
        ring_id=ring_id,
    )
    if response.get('success'):
        return jsonify(response['document']), response['status']
    return jsonify(response), response['status']


@app_auth.route('/portfolios/<string:portfolio_id>/orgs/<string:org_id>/rings', methods=['POST'])
@auth_required
def create_ring(portfolio_id, org_id):
    if not authorization_check('_auth', 'createRing', entity_id=org_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    data = request.get_json()
    if data is None or not data.get('name'):
        return jsonify({"success": False, "message": "Missing required attributes", "status": 400}), 400
    data['portfolio_id'] = portfolio_id
    data['org_id'] = org_id
    data['user_id'] = get_current_user()
    response = AUC.create_entity('ring', **data)
    if not response.get('success'):
        return jsonify(response), response.get('status', 400)
    team_id = data.get('team_id')
    if team_id:
        linked = AUC.create_rel(
            'team:ring',
            team_id=team_id,
            org_id=org_id,
            ring_name=data['name'],
        )
        if not linked.get('success'):
            return jsonify(linked), linked.get('status', 400)
    return jsonify(response), response.get('status', 200)


@app_auth.route('/portfolios/<string:portfolio_id>/orgs/<string:org_id>/rings/<string:ring_id>', methods=['DELETE'])
@auth_required
def delete_ring(portfolio_id, org_id, ring_id):
    if not authorization_check('_auth', 'deleteRing', entity_id=ring_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    response = AUC.remove_ring_funnel(
        portfolio_id=portfolio_id,
        org_id=org_id,
        ring_id=ring_id,
    )
    if not response.get('success'):
        return jsonify(response), response.get('status', 400)
    return jsonify(response), response.get('status', 200)


#-------------------------------------------------ROUTES/TEAMS
# _auth/teams/* use a composed id : <PORTFOLIO_ID>-<TEAM_ID>


#NOT USED
@app_auth.route('/teams/<string:portfolio_team_id>', methods=['GET'])
@auth_required
def get_team(portfolio_team_id):

    portfolio_id, team_id = portfolio_team_id.split('-', 1)

    #AUTH-CHECK
    if not authorization_check('_auth','getTeam',entity_id=portfolio_team_id):
        return False
    

    data = {}
    data['portfolio_id'] = portfolio_id
    data['team_id'] = team_id
    

    type = 'team'
    response = AUC.get_entity(type,**data)
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']
    


#UPDATES TREE
@app_auth.route('/portfolios/<string:portfolio_id>/teams/<string:team_id>', methods=['PUT'])
@auth_required
def put_team(portfolio_id, team_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'editTeams', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    payload = request.get_json()
    if payload is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    response_1 = validate_payload(payload, ['name', 'tags', 'preferences'])
    if not response_1['success']:
        return jsonify(response_1), response_1['status']
    
    data = {}
    data['payload'] = response_1['document']
    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['team_id'] = team_id

    response = AUC.update_entity('team', **data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']
    


#UPDATE TREE
@app_auth.route('/portfolios/<string:portfolio_id>/teams/<string:team_id>', methods=['DELETE'])
@auth_required
def delete_team(portfolio_id, team_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'deleteTeams', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    # Get the request data
    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['team_id'] = team_id

    response = AUC.remove_team_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']




@app_auth.route('/teams/<string:team_id>/users', methods=['GET'])
@auth_required
def get_team_users(team_id):

    #AUTH-CHECK
    if not authorization_check('_auth','getTeamUsers',entity_id=team_id):
        return False
    

    data = {}
    data['user_id'] = get_current_user()
    data['team_id'] = team_id
    
    response = AUC.get_team_users(**data) 
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']
    



#UPDATES TREE
@app_auth.route('/teams/<string:team_id>/users/<string:user_id>', methods=['DELETE'])
@auth_required
def remove_team_users(team_id, user_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'removeTeamUsers', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    
    if get_current_user() == user_id:        
        return jsonify({
            "success": False, 
            "message": "You cannot remove yourself from a team.", 
            "status": 403
        }), 403

    data = {}
    data['user_id'] = user_id
    data['team_id'] = team_id
    
    response = AUC.remove_user_from_team_funnel(**data) 
    
    if not response['success']:
        return jsonify(response), response['status']

    return jsonify(response['document']), response['status']



    

# UPDATES TREE
@app_auth.route('/teams/<string:portfolio_team_id>', methods=['PUT'])
@auth_required
def update_team(portfolio_team_id):

    portfolio_id, team_id = portfolio_team_id.split('-', 1)

    # AUTH-CHECK
    if not authorization_check('_auth', 'updateTeam', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['team_id'] = team_id
    
    type = 'team'
    response = AUC.update_entity(type, **data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']



#UPDATES TREE
@app_auth.route('/teams/<string:portfolio_id>', methods=['POST'])
@auth_required
def create_team(portfolio_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'createTeam', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    # Validate required keys in the payload
    required_keys = ['name']  # Adjust as necessary
    if not all(key in data for key in required_keys):
        return jsonify({"success": False, "message": "Missing required attributes", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id

    response = AUC.create_team_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']





#-------------------------------------------------ROUTES/TOOLS
# _auth/tools/* use a composed id : <TEAM_ID>-<APP_ID>





# TOOL ENTITIES


#NOT USED
@app_auth.route('/portfolios/<string:portfolio_id>/tools/<string:tool_id>', methods=['GET'])
@auth_required
def get_tool(portfolio_id,tool_id):

    
    #AUTH-CHECK
    if not authorization_check('_auth','getTool',entity_id=tool_id):
        return False
    
    data = {}
    data['portfolio_id'] = portfolio_id
    data['tool_id'] = tool_id
    
    found = AUC.get_installable(portfolio_id, tool_id)
    if found:
        return jsonify(found['document']), 200
    response = AUC.get_entity('tool', **data)
    if response['success']:
        return jsonify(response['document']), response['status']
    else:
        return jsonify(response), response['status']



# Usage : Used to change the name of the tool (Do you need that?) 
@app_auth.route('/portfolios/<string:portfolio_id>/tools/<string:tool_id>', methods=['PUT'])
@auth_required
def put_tool(portfolio_id,tool_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'updateTool', entity_id=tool_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    payload = request.get_json()
    if payload is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400
    
    response_1 = validate_payload(payload, ['name', 'tags', 'preferences'])
    if not response_1['success']:
        return jsonify(response_1), response_1['status']

    data = {}
    data['payload'] = response_1['document']
    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['tool_id'] = tool_id
    data['extension_id'] = tool_id

    found = AUC.get_installable(portfolio_id, tool_id)
    kind = (found or {}).get('kind') or 'tool'
    response = AUC.update_entity(kind, **data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']



# Usage: Used to remove a tool
@app_auth.route('/portfolios/<string:portfolio_id>/tools/<string:tool_id>', methods=['DELETE'])
@auth_required
def delete_tool(portfolio_id, tool_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'deleteTools', entity_id=tool_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    # Get the request data
    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    data['tool_id'] = tool_id

    response = AUC.remove_tool_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']




# USAGE: Used to create new tools. This is not a common POST action. It needs to link to an existing System Tool. 
# We are not creating the tool, we are linking a system tool to this portfolio.
@app_auth.route('/portfolios/<string:portfolio_id>/tools', methods=['POST'])
#@app_auth.route('tools/<string:portfolio_id>', methods=['POST'])
@auth_required
def create_tool(portfolio_id):

    # AUTH-CHECK
    if not authorization_check('_auth', 'createTool', entity_id=portfolio_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403

    data = request.get_json()
    if data is None:
        return jsonify({"success": False, "message": "Invalid JSON", "status": 400}), 400

    # Validate required keys in the payload
    required_keys = ['name']  # Adjust as necessary
    if not all(key in data for key in required_keys):
        return jsonify({"success": False, "message": "Missing required attributes", "status": 400}), 400

    data['ip'] = request.headers.get('X-Forwarded-For', request.remote_addr)
    data['lan'] = request.headers.get('Accept-Language')
    data['user_id'] = get_current_user()
    data['portfolio_id'] = portfolio_id
    
    valid_tools = {
                    'data':{
                        'name':'Data',
                        'handle':'data',
                        'about':'Data explorer',
                        'roles': ['viewer', 'editor', 'admin'],
                    },
                    'schd':{
                        'name':'Schd',
                        'handle':'schd',
                        'about':'Scheduler',
                        'roles': ['operator', 'admin'],
                    },
                 }
    
    if data['name'] in valid_tools:  
        data['handle'] = valid_tools[data['name']]['handle']
        data['about'] = valid_tools[data['name']]['about']
        data['roles'] = valid_tools[data['name']].get('roles') or []
        data['name'] = valid_tools[data['name']]['name'] #What was sent was the handle, replacing with real name
    else:
        return jsonify({"success": False, "message": "Invalid Tool", "status": 403}), 403
        
        

    response = AUC.create_tool_funnel(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response), response['status']




#REL

# Assigns/Unassigns tool to a team
@app_auth.route('/teams/<string:team_id>/tools/<string:tool_id>', methods=['POST','DELETE'])
@auth_required
def assign_team_tools(team_id,tool_id):
    
    # AUTH-CHECK
    if not authorization_check('_auth', 'assignTeamTools', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    
    data = {}
    data['user_id'] = get_current_user()
    data['team_id'] = team_id
    data['tool_id'] = tool_id
    data['method'] = request.method

    response = AUC.assign_team_tools(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']


    

# Assigns/Unassigns tool role to a team
@app_auth.route('/teams/<string:team_id>/tools/<string:tool_id>/roles/<string:role_id>', methods=['POST','DELETE'])
@auth_required
def assign_team_tool_roles(team_id,tool_id,role_id):
    
    # AUTH-CHECK
    if not authorization_check('_auth', 'assignTeamToolRoles', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    
    data = {}
    data['user_id'] = get_current_user()
    data['team_id'] = team_id
    data['tool_id'] = tool_id
    data['role_id'] = role_id
    data['method'] = request.method

    response = AUC.assign_team_tool_roles(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    return jsonify(response['document']), response['status']
    



# Assigns/UnAssigns tool to org for an specific team
@app_auth.route('/teams/<string:team_id>/tools/<string:tool_id>/orgs/<string:org_id>', methods=['POST','DELETE'])
@auth_required
def assign_team_tool_org(team_id,tool_id,org_id):
    
    # AUTH-CHECK
    if not authorization_check('_auth', 'assignTeamToolRoles', entity_id=team_id):
        return jsonify({"success": False, "message": "Unauthorized", "status": 403}), 403
    
    data = {}
    data['user_id'] = get_current_user()
    data['team_id'] = team_id
    data['tool_id'] = tool_id
    data['org_id'] = org_id
    data['method'] = request.method

    response = AUC.assign_team_tool_orgs(**data)
    
    if not response['success']:
        return jsonify(response), response['status']
    
    if request.method == 'POST':
        initialize_assigned_extension(
            current_app.renglo_config,
            team_id,
            tool_id,
            org_id,
        )
    return jsonify(response['document']), response['status']
    


