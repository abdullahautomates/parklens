"""Private ElevenLabs sessions and typed tools for the real-time agent."""
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from flask import jsonify, request
from agent_config import ACTIONS

API = 'https://api.elevenlabs.io/v1'


def agent_config_path():
    return Path(os.environ.get('PARKLENS_AGENT_CONFIG_FILE', str(Path.home()/'.config/parklens/agent.json'))).expanduser()


def configured_agent_id():
    value = os.environ.get('ELEVENLABS_AGENT_ID', '')
    if not value:
        try:
            value = json.loads(agent_config_path().read_text()).get('agent_id', '')
        except (OSError, ValueError, AttributeError):
            return None
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}', value) else None


def register_agent(app, recommend, destinations, demo_class, command_result):
    session_gate = threading.Lock()
    last_session = [None]

    def state_for(context, mode='student', permit='commuter'):
        context = context if isinstance(context, dict) else {}
        screen = context.get('screen')
        screen = screen if screen in {'class_prompt','class_confirmation','destination','recommendation'} else 'destination'
        state = {'screen': screen, 'mode': mode, 'permit': permit, 'class': demo_class,
                 'soar_connected': False, 'destination': None, 'selected_lot': None, 'matching_lots': []}
        destination = context.get('destination_id')
        if screen in {'class_prompt','class_confirmation'}:
            return state
        if not isinstance(destination, str) or destination not in destinations:
            return state
        response = recommend(destination, mode, permit)
        if isinstance(response, tuple):
            return state
        data = response.get_json()
        state['destination'] = {'id': destination, 'name': data['destination']['name']}
        for lot in data['lots']:
            item = {'id':lot['id'], 'name':lot['name'], 'open':lot['open_count'],
                    'total':lot['total_count'], 'source':lot['source_kind'],
                    'maps_available':bool(lot.get('maps_lot_pin'))}
            state['matching_lots'].append(item)
            if lot['id'] == context.get('lot_id'):
                state['selected_lot'] = item
        return state

    @app.post('/api/voice/agent-session')
    def agent_session():
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify(error='Choose a destination or start with your class.'), 400
        mode, permit = payload.get('mode','student'), payload.get('permit','commuter')
        validation = recommend(next(iter(destinations)), mode, permit)
        if isinstance(validation, tuple):
            return validation
        agent_id = configured_agent_id()
        if not agent_id:
            return jsonify(error='Live agent setup is not complete. Run scripts/setup_elevenlabs_agent.py with an Agents-enabled server key. Record a request or use buttons meanwhile.'), 503
        if not session_gate.acquire(blocking=False):
            return jsonify(error='A voice session is starting. Please wait a moment.'), 429
        try:
            now=time.monotonic()
            if last_session[0] is not None and now-last_session[0]<2:
                return jsonify(error='Please wait a moment before starting another conversation.'), 429
            last_session[0]=now
            response=requests.get(API+'/convai/conversation/get-signed-url',
                headers={'xi-api-key':os.environ['ELEVENLABS_API_KEY'].strip()},
                params={'agent_id':agent_id},timeout=(5,15))
            response.raise_for_status()
            signed=response.json().get('signed_url','')
            parsed=urlsplit(signed)
            if parsed.scheme!='wss' or parsed.hostname!='api.elevenlabs.io' or parsed.path!='/v1/convai/conversation':
                raise ValueError('Invalid session URL')
            state=state_for(payload.get('voice_context'),mode,permit)
            if state['screen'] in {'class_prompt','class_confirmation'}:
                welcome=f"Hey, I'm ParkLens. Heading to your class at {demo_class['destination_name']}?"
            elif state['selected_lot']:
                welcome=f"Hey, I'm ParkLens. Your parking pick is {state['selected_lot']['name']}. What would you like to do?"
            else:
                welcome="Hey, I'm ParkLens. Where are you heading on campus?"
            return jsonify(signed_url=signed, dynamic_variables={'parking_context':json.dumps(state), 'welcome':welcome})
        except requests.HTTPError as exc:
            code=exc.response.status_code
            message='The server key needs ElevenLabs Agents read access.' if code in (401,403) else 'ElevenLabs could not start the conversation. Record a request or use buttons.'
            return jsonify(error=message), 502
        except (requests.RequestException, ValueError, KeyError):
            return jsonify(error='Could not connect to the live agent. Record a request or use buttons.'), 502
        finally:
            session_gate.release()

    @app.post('/api/voice/agent-tool')
    def agent_tool():
        payload=request.get_json(silent=True)
        if not isinstance(payload,dict) or payload.get('action') not in ACTIONS:
            return jsonify(error='Unsupported parking action.'),400
        context=payload.get('voice_context')
        context=dict(context) if isinstance(context,dict) else {}
        mode,permit=payload.get('mode','student'),payload.get('permit','commuter')
        validation=recommend(next(iter(destinations)),mode,permit)
        if isinstance(validation,tuple):
            return validation
        action=payload['action']
        if action=='get_state':
            return jsonify(state=state_for(context,mode,permit))
        destination=payload.get('destination_id')
        if destination is not None and (not isinstance(destination,str) or destination not in destinations):
            return jsonify(error='Choose Thad Cochran Center, Cook Library, or Payne Center.'),400
        if action=='choose_destination' and not destination:
            return jsonify(error='A destination is required.'),400
        if action=='accept_class' and context.get('screen') not in {'class_prompt','class_confirmation'}:
            return jsonify(error='The class question is no longer on screen. Read the current state before continuing.'),409
        if action=='select_lot':
            current=context.get('destination_id')
            if not isinstance(current,str) or current not in destinations:
                return jsonify(error='Choose a destination first.'),400
            data=recommend(current,mode,permit).get_json()
            lot_id=payload.get('lot_id')
            lot=next((lot for lot in data['lots'] if lot['id']==lot_id),None)
            if not lot:
                return jsonify(error='That lot is not in your current permitted choices.'),422
            response=jsonify(action='select_lot',destination_id=current,lot_id=lot_id,
                             recommendation=data,reply=f"Selected {lot['name']}. {lot['open_count']} of {lot['total_count']} marked spaces are open.")
        else:
            commands={'accept_class':'yes', 'choose_destination':f"Parking near {destinations[destination]['name']}" if destination else '',
                      'open_maps':'Open Google Maps'+(f" for {destinations[destination]['name']}" if destination else ''),
                      'preview_route':'preview the route','show_choices':'not now, choose somewhere else',
                      'open_vision':'open vision dashboard','cancel_navigation':'cancel'}
            response=command_result(commands[action],context,mode,permit,'elevenlabs_agent')
        return response
