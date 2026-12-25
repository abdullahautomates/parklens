import os
import unittest
from unittest.mock import patch,Mock
from app import app,DEMO_CLASS


class RealtimeAgent(unittest.TestCase):
    def setUp(self):
        app.config['TESTING']=True
        self.client=app.test_client();self.origin={'Origin':'http://localhost'}
        self.key=patch.dict(os.environ,{'ELEVENLABS_API_KEY':'test-secret'});self.key.start()
        self.addCleanup(self.key.stop)

    def tool(self,action,context=None,**extra):
        return self.client.post('/api/voice/agent-tool',headers=self.origin,json={'action':action,'voice_context':context or {},**extra})

    def test_agent_tools_keep_class_and_selected_lot_context(self):
        initial={'screen':'class_prompt','class_id':DEMO_CLASS['id']}
        state=self.tool('get_state',initial).get_json()['state']
        self.assertEqual(state['class']['destination_id'],'thad_cochran_center')
        accepted=self.tool('accept_class',initial).get_json()
        self.assertEqual(accepted['recommendation']['recommended_id'],'thad_cochran')
        context={'screen':'recommendation','destination_id':accepted['destination_id'],'lot_id':'thad_cochran'}
        navigation=self.tool('open_maps',context)
        self.assertEqual(navigation.status_code,200)
        self.assertEqual(navigation.get_json()['lot_id'],'thad_cochran')
        self.assertIn('31.330034%2C-89.333004',navigation.get_json()['navigation_url'])
        self.assertEqual(self.tool('accept_class',context).status_code,409)

    def test_agent_actions_are_typed_and_permit_validated(self):
        context={'screen':'recommendation','destination_id':'thad_cochran_center','lot_id':'thad_cochran'}
        self.assertEqual(self.tool('run_arbitrary_script',context).status_code,400)
        self.assertEqual(self.tool('choose_destination',context,destination_id='made_up_hall').status_code,400)
        self.assertEqual(self.tool('select_lot',context,lot_id='thad_cochran',permit='residence').status_code,422)
        self.assertEqual(self.tool('open_maps',context,permit='residence').status_code,422)
        choice=self.tool('select_lot',context,lot_id='kelley')
        self.assertEqual(choice.status_code,200)
        self.assertEqual(choice.get_json()['lot_id'],'kelley')
        context['lot_id']='kelley'
        self.assertEqual(self.tool('open_maps',context).status_code,422)
        self.assertEqual(self.tool('show_choices',context).get_json()['action'],'dashboard')
        self.assertEqual(self.tool('cancel_navigation',context).get_json()['action'],'cancel')

    def test_private_session_returns_only_scoped_credentials_and_verified_context(self):
        response=Mock();response.json.return_value={'signed_url':'wss://api.elevenlabs.io/v1/convai/conversation?agent_id=test&token=short-lived'}
        with patch('agent.configured_agent_id',return_value='private-agent'),patch('agent.requests.get',return_value=response) as upstream:
            r=self.client.post('/api/voice/agent-session',headers=self.origin,json={'voice_context':{'screen':'class_prompt','destination_id':'invented'}})
            self.assertEqual(r.status_code,200,r.get_json())
            self.assertNotIn('test-secret',r.get_data(as_text=True))
            self.assertIn('class at Thad Cochran Center',r.get_json()['dynamic_variables']['welcome'])
            self.assertEqual(upstream.call_args.kwargs['headers']['xi-api-key'],'test-secret')
        self.assertEqual(self.client.post('/api/voice/agent-session',headers={'Origin':'https://unrelated.invalid'},json={}).status_code,403)
        with patch('agent.configured_agent_id',return_value=None):
            self.assertEqual(self.client.post('/api/voice/agent-session',headers=self.origin,json={}).status_code,503)

    def test_bundled_sdk_and_agent_ui_replace_browser_wake_recognition(self):
        html=self.client.get('/student').get_data(as_text=True)
        self.assertIn('student-agent.js?v=',html)
        self.assertNotIn('student-handsfree.js',html)
        self.assertIn('Talk live',html)
        response=self.client.get('/static/student-agent.js')
        script=response.get_data(as_text=True)
        response.close()
        self.assertIn('sdk.Conversation.startSession',script)
        self.assertIn('clientTools',script)
        self.assertNotIn('webkitSpeechRecognition',script)

if __name__=='__main__':unittest.main()
