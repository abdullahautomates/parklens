"""Provision/update only ParkLens's private agent and client tool.
Run: .venv/bin/python scripts/setup_elevenlabs_agent.py
Credentials and generated IDs are stored outside the repository.
"""
import hashlib
import json
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import requests
from server_config import load_server_secrets
from agent import agent_config_path
from agent_config import AGENT_NAME,AGENT_VERSION,DEFAULT_VOICE_ID,client_tool,agent_definition


def main():
    load_server_secrets()
    key=os.environ.get('ELEVENLABS_API_KEY','').strip()
    if not key:raise SystemExit('Configure the server key in ~/.config/parklens/elevenlabs.key first.')
    path=agent_config_path();path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    state=json.loads(path.read_text()) if path.is_file() else {'managed_by':'parklens','tools':{}}
    if state.get('managed_by')!='parklens':raise SystemExit('Refusing to change an agent not managed by this ParkLens setup.')
    def save():
        temporary=path.with_suffix('.tmp');fd=os.open(str(temporary),os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w') as output:json.dump(state,output,indent=2)
        os.chmod(temporary,0o600);os.replace(temporary,path)
    def call(method,route,body):
        r=requests.request(method,'https://api.elevenlabs.io/v1'+route,headers={'xi-api-key':key},json=body,timeout=(5,30))
        if not r.ok:
            print('ElevenLabs setup failed with HTTP',r.status_code)
            if r.status_code in (401,403):print('Enable Agents read/write access for the server key.')
            elif r.status_code==422:
                detail=r.json().get('detail',[])
                if isinstance(detail,list):
                    for item in detail:print('Field:',item.get('loc'),'Reason:',item.get('msg'))
            else:
                detail=r.json().get('detail',{})
                message=detail.get('message','') if isinstance(detail,dict) else str(detail)
                print(str(message).replace(key,'[redacted]')[:400])
            raise SystemExit(1)
        return r.json()
    tool_id=state['tools'].get('parking_action')
    tool_definition=client_tool()
    tool_hash=hashlib.sha256(json.dumps(tool_definition,sort_keys=True).encode()).hexdigest()
    if not tool_id:
        result=call('POST','/convai/tools',{'tool_config':tool_definition})
        tool_id=result['id'];state['tools']['parking_action']=tool_id;save()
    elif state.get('tool_definition_hash')!=tool_hash:
        call('PATCH','/convai/tools/'+tool_id,{'tool_config':tool_definition})
    state['tool_definition_hash']=tool_hash;save()
    definition=agent_definition(tool_id,os.environ.get('ELEVENLABS_VOICE_ID',DEFAULT_VOICE_ID))
    fingerprint=hashlib.sha256(json.dumps(definition,sort_keys=True).encode()).hexdigest()
    if not state.get('agent_id'):
        state['agent_id']=call('POST','/convai/agents/create',definition)['agent_id'];save()
    elif state.get('definition_hash')!=fingerprint:
        call('PATCH','/convai/agents/'+state['agent_id'],definition)
    state.update(version=AGENT_VERSION,definition_hash=fingerprint,name=AGENT_NAME);save()
    print('Private ParkLens agent and parking tool configured. IDs saved outside the repository.')

if __name__=='__main__':main()
