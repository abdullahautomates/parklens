import io
import os
import unittest
import wave
from unittest.mock import patch, Mock

import requests
from app import app, DATA, UNVERIFIED_DEMO_JOB_ID, COCHRAN_JOB_ID
from voice import resolve_destination, resolve_class_choice
from voice_intents import interpret_request
from app import DESTINATIONS, DEMO_CLASS


def recording(seconds=1):
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b'\x01\x00' * (16000 * seconds))
    return io.BytesIO(output.getvalue())


class StudentFlow(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()
        self.origin = {'Origin': 'http://localhost'}

    def test_destinations_and_permits_have_demo_recommendations(self):
        for destination in ('thad_cochran_center', 'cook_library', 'payne_center'):
            for permit, excluded in [('commuter', {'Faculty / staff', 'Residence halls'}),
                                     ('residence', {'Faculty / staff', 'Commuter'}),
                                     ('faculty', {'Commuter', 'Residence halls'})]:
                data = self.client.get(f'/api/student/recommendations?destination={destination}&permit={permit}').get_json()
                self.assertTrue(data['recommended_id'])
                self.assertFalse(data['is_live'])
                self.assertTrue(data['route_is_demo'])
                self.assertTrue(all(lot['zone'] not in excluded for lot in data['lots']))
                self.assertTrue(all(lot['source_kind'] == ('recorded' if lot['id'] == 'thad_cochran' else 'demo') for lot in data['lots']))
                self.assertEqual(data['source_job_id'], 'dbc65984-1667-46fb-9eaa-c7a6f50f63b1')
        self.assertEqual(self.client.get('/api/student/recommendations?destination=cook_library&permit=all').status_code, 400)

    def test_natural_requests_and_class_question_context(self):
        for text in ['Thad Cochran Center', 'Take me to Thad Cochran Center please',
                     'Parking near Thad Cochran Center', 'thad cochran center',
                     'Where can I park near Thad Cochran Centre?', 'Thad Cochran Cente']:
            self.assertEqual(resolve_destination(text), 'thad_cochran_center', text)
        for text in ['not now, choose somewhere else', 'No, I want to go somewhere else',
                     'Could we open the dashboard instead?', 'No thanks, not today']:
            self.assertIs(resolve_class_choice(text), False, text)
        for text in ['Yes, I am heading to class', 'Sure, take me to my class', 'Yeah please']:
            self.assertIs(resolve_class_choice(text), True, text)
        context={'screen':'class_prompt','class_id':DEMO_CLASS['id'], 'destination_id':'thad_cochran_center'}
        self.assertEqual(interpret_request('yes',DESTINATIONS,DEMO_CLASS,context),
                         {'action':'go_to_class','destination_id':'thad_cochran_center'})
        self.assertEqual(interpret_request('not now, choose somewhere else',DESTINATIONS,DEMO_CLASS,context),
                         {'action':'dashboard'})
        self.assertEqual(interpret_request('Thad Cochran Center',DESTINATIONS,DEMO_CLASS,context)['destination_id'],'thad_cochran_center')
        for text in ['Thad Cochran Center or Cook Library', 'Oak Grove Library', 'McDonalds']:
            self.assertIsNone(resolve_destination(text), text)
        self.assertIn('error',interpret_request('yes',DESTINATIONS,DEMO_CLASS,{'screen':'destination'}))
        self.assertIn('error',interpret_request('yes',DESTINATIONS,DEMO_CLASS,{'screen':'class_prompt','class_id':'stale-class'}))

    def test_json_voice_context_uses_server_class_destination(self):
        import json
        stt=Mock();stt.json.return_value={'text':'Yes, I am heading to class.'}
        context={'screen':'class_prompt','class_id':DEMO_CLASS['id'],'destination_id':'cook_library'}
        with patch.dict(os.environ,{'ELEVENLABS_API_KEY':'test-secret'}), patch('voice.requests.post',return_value=stt), patch('voice.time.monotonic',return_value=15000):
            response=self.client.post('/api/voice/request',headers=self.origin,data={'audio':(recording(),'request.wav'),'voice_context':json.dumps(context)})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.get_json()['destination_id'],'thad_cochran_center')
            self.assertEqual(response.get_json()['transcript'],'Yes, I am heading to class.')

    def test_student_assets_are_versioned_and_html_cannot_stay_stale(self):
        import re
        response=self.client.get('/student')
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        html=response.get_data(as_text=True)
        self.assertIn('student-motion.js?v=',html)
        versions=re.findall(r'\?v=([a-f0-9]{12})',html)
        self.assertEqual(len(versions),4)
        self.assertEqual(len(set(versions)),1)

    def test_demo_schedule_and_navigation_recommendation(self):
        data = self.client.get('/api/student/schedule').get_json()
        self.assertEqual(data['source_kind'], 'demo')
        self.assertFalse(data['soar_connected'])
        self.assertEqual(data['next_class']['destination_id'], 'thad_cochran_center')
        data = self.client.get('/api/student/recommendations?destination=thad_cochran_center').get_json()
        self.assertEqual(data['recommended_id'], 'thad_cochran')
        self.assertEqual(data['recommendation_basis'], 'recorded_navigation_handoff')
        lot = next(lot for lot in data['lots'] if lot['id'] == 'thad_cochran')
        self.assertEqual(lot['zone'], 'Commuter')
        self.assertEqual(lot['source_kind'], 'recorded')
        self.assertEqual(lot['maps_lot_pin']['kind'], 'user_supplied_lot_pin')
        residence = self.client.get('/api/student/recommendations?destination=thad_cochran_center&permit=residence').get_json()
        self.assertNotEqual(residence['recommended_id'], 'thad_cochran')

    def test_cochran_counts_match_the_identified_recording(self):
        source = self.client.get('/api/student/source').get_json()
        self.assertEqual(set(source['destinations']), {'cook_library', 'payne_center', 'thad_cochran_center'})
        self.assertEqual(source['source']['job_id'], COCHRAN_JOB_ID)
        job = self.client.get('/api/jobs/' + COCHRAN_JOB_ID).get_json()
        data = self.client.get('/api/student/recommendations?destination=thad_cochran_center').get_json()
        lot = next(lot for lot in data['lots'] if lot['id'] == 'thad_cochran')
        self.assertEqual(lot['total_count'], len(job['latest_space_states']))
        self.assertEqual(lot['open_count'], sum(not hit for hit in job['latest_space_states']))
        self.assertEqual((lot['maps_lot_pin']['lat'], lot['maps_lot_pin']['lng']), (31.330034, -89.333004))
        html = self.client.get('/student').get_data(as_text=True)
        self.assertIn('/?job=' + COCHRAN_JOB_ID, html)

    def test_missing_recording_does_not_invent_cochran_availability(self):
        with patch('app.read_student_source', return_value=None):
            data = self.client.get('/api/student/recommendations?destination=thad_cochran_center').get_json()
        lot = next(lot for lot in data['lots'] if lot['id'] == 'thad_cochran')
        self.assertEqual((lot['open_count'], lot['total_count']), (0, 0))
        self.assertNotEqual(data['recommended_id'], 'thad_cochran')

    def test_class_yes_and_no_are_context_scoped(self):
        for text, expected in [('Yes!', True), ('Yes, please.', True), ('No.', False), ('Not now', False), ('Open dashboard', False), ('maybe', None)]:
            self.assertIs(resolve_class_choice(text), expected)
        stt = Mock()
        with patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'test-secret'}), patch('voice.time.monotonic', side_effect=range(400, 500, 3)), patch('voice.requests.post', return_value=stt):
            for text, action in [('Yes.', 'go_to_class'), ('No.', 'dashboard')]:
                stt.json.return_value = {'text': text}
                response = self.client.post('/api/voice/request', headers=self.origin, data={'audio':(recording(), 'test.wav'),'context':'class_prompt'})
                self.assertEqual(response.status_code, 200)
                data = response.get_json()
                self.assertEqual(data['action'], action)
                if action == 'go_to_class':
                    self.assertEqual(data['recommendation']['recommended_id'], 'thad_cochran')
                else:
                    self.assertNotIn('recommendation', data)
            stt.json.return_value = {'text': 'Yes.'}
            response = self.client.post('/api/voice/request', headers=self.origin, data={'audio':(recording(), 'test.wav'),'context':'destination'})
            self.assertEqual(response.status_code, 422)

    @unittest.skipUnless((DATA / UNVERIFIED_DEMO_JOB_ID / 'original.mp4').is_file(), 'demo footage is not in the repository')
    def test_unverified_vision_job_is_preserved_and_cannot_supply_counts(self):
        job = self.client.get('/api/jobs/' + UNVERIFIED_DEMO_JOB_ID).get_json()
        self.assertEqual(job['status'], 'complete')
        self.assertEqual(len(job['spaces']), 4)
        self.assertEqual(len(job['latest_space_states']), 4)
        rejected = self.client.put('/api/student/source', json={'job_id': UNVERIFIED_DEMO_JOB_ID, 'verified': True})
        self.assertEqual(rejected.status_code, 400)
        for asset in ('preview', 'original', 'annotated'):
            response = self.client.get(f'/api/jobs/{UNVERIFIED_DEMO_JOB_ID}/{asset}', headers={'Range': 'bytes=0-1023'})
            self.assertIn(response.status_code, (200, 206))
            response.close()

    def test_voice_off_and_cross_origin_never_call_provider(self):
        with patch.dict(os.environ, {'ELEVENLABS_API_KEY': ''}), patch('voice.requests.post') as provider:
            status = self.client.get('/api/voice/status')
            self.assertFalse(status.get_json()['enabled'])
            self.assertNotIn('key', status.get_json())
            self.assertEqual(status.headers['Cache-Control'], 'no-store')
            self.assertEqual(self.client.post('/api/voice/request', headers=self.origin).status_code, 503)
            self.assertEqual(self.client.post('/api/voice/request', headers={'Origin': 'https://unrelated.example'}).status_code, 403)
            provider.assert_not_called()

    def test_destination_resolution_requires_one_supported_destination(self):
        for text, expected in [('Where should I park near Thad Cochran Center?', 'thad_cochran_center'),
                               ('Take me to Cochran Center', 'thad_cochran_center'),
                               ('Parking for Cook Library', 'cook_library'),
                               ('Near Payne Center', 'payne_center'),
                               ('Near pain center', 'payne_center'),
                               ('Library', None), ('Cochran Center or Cook Library', None), ('hello', None)]:
            self.assertEqual(resolve_destination(text), expected)

    def test_voice_selects_identical_card_and_tts_is_constrained(self):
        stt = Mock()
        stt.json.return_value = {'text': 'Where should I park near Thad Cochran Center?'}
        tts = Mock(content=b'example-mp3')
        with patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'test-secret-not-a-real-key'}), patch('voice.time.monotonic', return_value=20000), patch('voice.requests.post', side_effect=[stt, tts]) as provider:
            response = self.client.post('/api/voice/request', headers=self.origin,
                                        data={'audio': (recording(), 'request.wav'), 'permit': 'commuter'})
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            buttons = self.client.get('/api/student/recommendations?destination=thad_cochran_center').get_json()
            self.assertEqual(data['recommendation'], buttons)
            self.assertIn('Thad Cochran Lot', data['reply'])
            self.assertNotIn('demo', data['reply'].lower())
            self.assertNotIn('not live', data['reply'].lower())
            self.assertNotIn('test-secret', response.get_data(as_text=True))
            spoken = self.client.post('/api/voice/speak', headers=self.origin, json={'destination': data['destination_id']})
            self.assertEqual(spoken.status_code, 200)
            self.assertEqual(spoken.get_json()['reply'], data['reply'])
            self.assertEqual(provider.call_args_list[0].kwargs['data']['model_id'], 'scribe_v2')
            self.assertEqual(provider.call_args_list[1].kwargs['json']['text'], data['reply'])
            self.assertEqual(self.client.post('/api/voice/speak',headers=self.origin,json={'text': 'arbitrary text'}).status_code, 400)

    def test_ambiguous_inaudible_long_or_failed_voice_preserves_button_flow(self):
        stt = Mock()
        stt.json.return_value = {'text': 'Thad Cochran Center or Cook Library'}
        with patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'test-secret'}), patch('voice.time.monotonic', side_effect=range(200, 300, 3)), patch('voice.requests.post', return_value=stt) as provider:
            response = self.client.post('/api/voice/request', headers=self.origin, data={'audio':(recording(), 'test.wav')})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn('recommendation', response.get_json())
            provider.reset_mock()
            for audio in (io.BytesIO(b'bad'), recording(13)):
                response = self.client.post('/api/voice/request', headers=self.origin, data={'audio':(audio, 'test.wav')})
                self.assertEqual(response.status_code, 400)
            provider.assert_not_called()
            provider.side_effect = requests.Timeout('private upstream detail')
            response = self.client.post('/api/voice/request', headers=self.origin, data={'audio':(recording(), 'test.wav')})
            self.assertEqual(response.status_code, 502)
            self.assertNotIn('private upstream', response.get_data(as_text=True))
            response = self.client.post('/api/voice/speak', headers=self.origin, json={'destination':'cook_library'})
            self.assertEqual(response.status_code, 502)
            self.assertEqual(self.client.get('/api/student/recommendations?destination=cook_library').status_code, 200)

    def test_navigation_intents_use_the_selected_trip(self):
        context={'screen':'recommendation','destination_id':'thad_cochran_center','lot_id':'thad_cochran'}
        for text in ['Open Google Maps', 'Take me there', 'Start navigation', 'Directions please', 'Open maps for Thad Cochran Lot']:
            intent=interpret_request(text,DESTINATIONS,DEMO_CLASS,context)
            self.assertEqual(intent,{'action':'open_maps','destination_id':'thad_cochran_center','lot_id':'thad_cochran'},text)
        self.assertEqual(interpret_request('preview the route',DESTINATIONS,DEMO_CLASS,context)['action'],'preview_route')
        self.assertEqual(interpret_request('which lot did you recommend',DESTINATIONS,DEMO_CLASS,context)['action'],'repeat')
        for text in ["Don't open Google Maps", 'Do not navigate', 'Never mind']:
            self.assertEqual(interpret_request(text,DESTINATIONS,DEMO_CLASS,context)['action'],'cancel')
        self.assertIn('error',interpret_request('Open Google Maps',DESTINATIONS,DEMO_CLASS,{}))
        self.assertEqual(interpret_request('not now, choose somewhere else',DESTINATIONS,DEMO_CLASS,context)['action'],'dashboard')

    def test_browser_commands_and_audio_share_validated_navigation(self):
        import json
        context={'screen':'recommendation','destination_id':'thad_cochran_center','lot_id':'thad_cochran'}
        with patch.dict(os.environ,{'ELEVENLABS_API_KEY':'test-secret'}), patch('voice.requests.post') as provider:
            result=self.client.post('/api/voice/command',headers=self.origin,json={'transcript':'Open Google Maps','voice_context':context})
            self.assertEqual(result.status_code,200)
            data=result.get_json()
            self.assertEqual(data['lot_id'],'thad_cochran')
            self.assertEqual(data['transcript_source'],'browser')
            self.assertTrue(data['navigation_url'].startswith('https://www.google.com/maps/dir/?'))
            self.assertIn('31.330034%2C-89.333004',data['navigation_url'])
            self.assertNotIn('origin=',data['navigation_url'])
            provider.assert_not_called()
        stt=Mock();stt.json.return_value={'text':'Open Google Maps'}
        with patch.dict(os.environ,{'ELEVENLABS_API_KEY':'test-secret'}), patch('voice.requests.post',return_value=stt), patch('voice.time.monotonic',return_value=350):
            result=self.client.post('/api/voice/request',headers=self.origin,data={'audio':(recording(),'command.wav'),'voice_context':json.dumps(context)})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.get_json()['navigation_url'],data['navigation_url'])

    def test_navigation_does_not_fall_back_to_another_lot_or_invent_a_pin(self):
        with patch.dict(os.environ,{'ELEVENLABS_API_KEY':'test-secret'}):
            cases=[({'screen':'destination'},'commuter'),
                   ({'destination_id':'thad_cochran_center','lot_id':'bolton'},'commuter'),
                   ({'destination_id':'thad_cochran_center','lot_id':'thad_cochran'},'residence'),
                   ({'destination_id':'thad_cochran_center','lot_id':{'url':'https://evil.invalid'}},'commuter'),
                   ({'destination_id':'invalid','lot_id':'thad_cochran'},'commuter')]
            for context,permit in cases:
                result=self.client.post('/api/voice/command',headers=self.origin,json={'transcript':'Open Google Maps','voice_context':context,'permit':permit})
                self.assertEqual(result.status_code,422,(context,permit,result.get_json()))
                self.assertNotIn('navigation_url',result.get_json())
            result=self.client.post('/api/voice/command',headers=self.origin,json={'transcript':'Open Google Maps for Cook Library','voice_context':{'destination_id':'thad_cochran_center','lot_id':'thad_cochran'}})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.get_json()['destination_id'], 'cook_library')
            self.assertEqual(result.get_json()['lot_id'], 'greene')

    def test_command_context_is_isolated_per_browser_and_tts_is_not_arbitrary(self):
        with patch.dict(os.environ,{'ELEVENLABS_API_KEY':'test-secret'}), patch('voice.requests.post',return_value=Mock(content=b'mp3')) as provider, patch('voice.time.monotonic',return_value=1000):
            other=app.test_client()
            first=self.client.post('/api/voice/command',headers=self.origin,json={'transcript':'yes','voice_context':{'screen':'class_prompt','class_id':DEMO_CLASS['id']}})
            self.assertEqual(first.get_json()['recommendation']['recommended_id'],'thad_cochran')
            second=other.post('/api/voice/command',headers=self.origin,json={'transcript':'Open Google Maps'})
            self.assertEqual(second.status_code,422)
            tts=self.client.post('/api/voice/speak',headers=self.origin,json={'action':'open_maps','destination':'thad_cochran_center','lot_id':'thad_cochran','text':'arbitrary untrusted speech'})
            self.assertEqual(tts.status_code,200)
            self.assertIn('Opening Google Maps for Thad Cochran Lot',tts.get_json()['reply'])
            self.assertNotIn('untrusted',provider.call_args.kwargs['json']['text'])
            self.assertEqual(self.client.post('/api/voice/command',headers={'Origin':'https://elsewhere.invalid'},json={'transcript':'yes'}).status_code,403)
            self.assertEqual(self.client.post('/api/voice/command',headers=self.origin,json={'transcript':42}).status_code,400)


if __name__ == '__main__':
    unittest.main()
