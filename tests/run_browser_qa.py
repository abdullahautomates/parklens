"""Isolated QA host: .venv/bin/python tests/run_browser_qa.py, then open /_qa on port 5002."""
import os
os.environ["PARKLENS_DISABLE_VOICE"] = "1"
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import send_file, render_template, request, jsonify
from app import app, DESTINATIONS, DEMO_CLASS, parking_recommendation
from voice_intents import interpret_request
from voice import spoken_reply

reports = []

@app.route('/_qa_result', methods=['GET', 'POST'])
def qa_result():
    if request.method == 'POST':
        reports.append(request.get_json())
    return jsonify(reports)

@app.get('/_qa')
def qa():
    return send_file(Path(__file__).with_name('browser_qa.html'))

@app.post('/_interpret')
def interpret_fixture():
    payload=request.get_json()
    # Test transcripts go through the SAME production command handler, including
    # catalog validation and navigation. No provider calls or alternate matcher.
    payload['voice_context']=payload.get('voice_context',payload.get('context',{}))
    with app.test_request_context('/api/voice/command',method='POST',json=payload):
        return app.view_functions['browser_voice_command']()


@app.get('/_voice_qa')
def voice_qa():
    return send_file(Path(__file__).with_name('voice_browser_qa.html'))


@app.post('/_agent_tool')
def agent_tool_fixture():
    with app.test_request_context('/api/voice/agent-tool',method='POST',json=request.get_json()):
        return app.view_functions['agent_tool']()


@app.get('/_voice_student')
def voice_student():
    return render_template('student.html').replace('<script src=', '<script src="/_voice_stub.js"></script><script src=', 1)

@app.get('/_voice_stub.js')
def voice_stub():
    return send_file(Path(__file__).with_name('voice_stub.js'), mimetype='text/javascript')

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.environ.get('QA_PORT', '5002')), threaded=True, use_reloader=False)
