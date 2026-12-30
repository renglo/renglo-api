#app_data.py
from flask import Blueprint,request,redirect,url_for, jsonify, current_app, session, render_template, make_response
from renglo.auth.login_required import login_required
from renglo.auth.auth_controller import AuthController
from renglo.data.data_controller import DataController
from renglo.files.files_model import FilesModel
from renglo.auth.request_identity import auth_required as cognito_auth_required

import time,json,csv
import io
import urllib.parse
from decimal import Decimal


app_data = Blueprint('app_data', __name__, template_folder='templates',url_prefix='/_data')

# Controllers - will be initialized when blueprint is registered
AUC = None
DAC = None

@app_data.record_once
def on_load(state):
    """Initialize controllers with config when blueprint is registered."""
    global AUC, DAC
    config = state.app.renglo_config
    AUC = AuthController(config=config)
    DAC = DataController(config=config)

def _refuse_deleted_ring(portfolio, org, ring):
    if DAC is not None and DAC.ring_is_deleted(portfolio, org, ring):
        return jsonify({
            'success': False,
            'message': 'Collection is deleted',
            'error': {'type': 'CollectionDeleted', 'message': 'Collection is deleted'},
        }), 409
    return None


# Set the route and accepted methods



@app_data.route('/')
@cognito_auth_required
def index():
   #Nothing to show here
    return jsonify(message='')


#TEST (DELETE)
@app_data.route('/t1')
def t1():

    current_app.logger.info('t1')
    return jsonify(message="t1")
    

@app_data.route('/<string:portfolio>/<string:org>/<string:ring>/', methods=['GET'])
@cognito_auth_required
def route_a_b_get_with_slash(portfolio, org, ring):
    return route_a_b_get(portfolio, org, ring)

@app_data.route('/<string:portfolio>/<string:org>/<string:ring>', methods=['GET'])
@cognito_auth_required
def route_a_b_get(portfolio, org, ring):

    refused = _refuse_deleted_ring(portfolio, org, ring)
    if refused:
        return refused
    limit = request.args.get('limit', default=987, type=int)  # Retrieve limit, default to 1000
    lastkey = request.args.get('lastkey')  # Retrieve lastkey, default to None
    sort = request.args.get('sort')  # Retrieve sort, default to None
    all = request.args.get('all')
    refresh = request.args.get('refresh')  # Check for refresh parameter
    # When paged=1, list from DynamoDB in pages (first page has no lastkey) instead of the S3 snapshot.
    paged = request.args.get('paged') == '1'

    response = []
    
    if not lastkey and not paged:
        # If you are not using pagination, use the cache
        all = True
    
    if all or refresh:  # Check if 'all' or 'refresh' is present
        allowed = DAC.authorize_collection(portfolio, org, ring, 'query')
        if not allowed.get('success'):
            return jsonify(allowed), allowed.get('status', 403)
        file_path = f'data/{portfolio}/{org}/{ring}'
        files = FilesModel(config=current_app.renglo_config)
        
        try:
            # Check if this document already exists in S3
            if not files.head(file_path):
                raise Exception("Cache object is missing.")
            # If it exists and refresh is set, raise an exception to trigger regeneration
            if refresh:
                current_app.logger.debug('Document exists, but refresh is set. Raising exception to regenerate document.')
                raise Exception("Force regeneration due to refresh flag.")
            document = files.get_json(file_path)
            current_app.logger.debug('Document already exists, retrieving from S3')
            return jsonify(document), 200
        except Exception:
            # If it does not exist or if we raised an exception, call DAC.get_a_b()
            DAC.refresh_s3_cache(portfolio, org, ring, sort)
        
    else:
        response = DAC.get_a_b(portfolio, org, ring, limit, lastkey, sort)
        return jsonify(response), 200  # Ensure a consistent JSON response
    


@app_data.route('/<string:portfolio>/_all/<string:ring>', methods=['POST'])
@cognito_auth_required
def route_a_all_post(portfolio,ring):

    refused = _refuse_deleted_ring(portfolio, '_all', ring)
    if refused:
        return refused
    payload = request.get_json()
    response, status = DAC.post_a_b(portfolio,'_all',ring,payload)
    DAC.refresh_s3_cache(portfolio, '_all', ring, None)
    return response, status
    

@app_data.route('/<string:portfolio>/<string:org>/<string:ring>', methods=['POST'])
@cognito_auth_required
def route_a_b_post(portfolio,org,ring):

    refused = _refuse_deleted_ring(portfolio, org, ring)
    if refused:
        return refused
    payload = request.get_json()
    response, status = DAC.post_a_b(portfolio,org,ring,payload)
    DAC.refresh_s3_cache(portfolio, org, ring, None)
    return response, status



@app_data.route('/<string:portfolio>/<string:org>/<string:ring>/_query', methods=['POST'])
@cognito_auth_required
def route_a_b_query(portfolio, org, ring):

    refused = _refuse_deleted_ring(portfolio, org, ring)
    if refused:
        return refused
    limit = request.args.get('limit', default=999, type=int)  # Retrieve limit, default to 1000
    lastkey = request.args.get('lastkey')  # Retrieve lastkey, default to None
    sort = request.args.get('sort')  # Retrieve sort, default to None
    payload = request.get_json()
    
    '''
    Payload sample 1
    The value is any string at the end of the index string portfolio:org:ring:<any_string>
    {
        'operator':'begins_with',
        'value':'123453:active',
        'filter':{
            'operator':'greater_than',
            'field':'launch_time'
            'value':'17234432453'
        },
        'sort':'desc'
    }
    
    Payload sample 2
    This is a special case where the index is a timestamp  portfolio:org:ring:<timestamp> 
    In the background it is a 'begins_with' with an empty sufix
    Value is always empty. 
    Returns a list of items ordered chronologically. 
    The filter is optional but recommended to shorten the response size
    {
        'operator':'chrono',
        'filter':{
            'operator':'greater_than',
            'value':'17234432453'
        },
        'sort':'desc'
    }
    '''
       
    query = {
        'portfolio':portfolio,
        'org':org,
        'ring':ring,
        'operator':payload.get('operator', None),
        'value':payload.get('value', None),
        'filter':payload.get('filter',{}),
        'limit':limit,
        'lastkey':lastkey,
        'sort': payload.get('sort', sort)
    }
       
    response = DAC.get_a_b_query(query)
    if isinstance(response, dict) and response.get('success') is False and response.get('status') in (401, 403):
        return jsonify(response), response['status']
    if isinstance(response, dict) and isinstance(response.get('error'), dict) and response['error'].get('type') == 'CollectionDeleted':
        return jsonify(response), response.get('status', 409)
    return response, 200



@app_data.route('/<string:portfolio>/<string:org>/<string:ring>/<string:idx>/', methods=['GET'])
@cognito_auth_required
def route_a_b_c_get_with_slash(portfolio,org,ring,idx):
    return route_a_b_c_get(portfolio,org,ring,idx)
    
@app_data.route('/<string:portfolio>/<string:org>/<string:ring>/<string:idx>', methods=['GET'])
@cognito_auth_required
def route_a_b_c_get(portfolio,org,ring,idx):

    refused = _refuse_deleted_ring(portfolio, org, ring)
    if refused:
        return refused
    return DAC.get_a_b_c(portfolio,org,ring,idx)

    
    
@app_data.route('/<string:portfolio>/<string:org>/<string:ring>/<string:idx>', methods=['PUT'])
@cognito_auth_required
def route_a_b_c_put(portfolio,org,ring,idx):

    refused = _refuse_deleted_ring(portfolio, org, ring)
    if refused:
        return refused
    payload = request.get_json()
    response, status = DAC.put_a_b_c(portfolio,org,ring,idx,payload)
    DAC.refresh_s3_cache(portfolio, org, ring, None)
    return response, status

    
@app_data.route('/<string:portfolio>/<string:org>/<string:ring>/<string:idx>', methods=['DELETE'])
@cognito_auth_required
def route_a_b_c_delete(portfolio,org,ring,idx):

    refused = _refuse_deleted_ring(portfolio, org, ring)
    if refused:
        return refused
    response, status = DAC.delete_a_b_c(portfolio,org,ring,idx)
    DAC.refresh_s3_cache(portfolio, org, ring, None)
    return response, status




    
