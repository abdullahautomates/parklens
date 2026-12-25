"""Optional ElevenLabs adapter. Audio is bounded, kept in memory, and never logged here."""
import base64
import json
import os
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit, urlencode

import requests
from flask import jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge
from agent import register_agent, configured_agent_id
from agent_config import DEFAULT_VOICE_ID
from voice_intents import resolve_destination, resolve_class_choice, interpret_request

MAX_AUDIO = 4 * 1024 * 1024
MAX_SECONDS = 12
API = "https://api.elevenlabs.io/v1"


def spoken_reply(data, lot_id=None):
    chosen = lot_id or data["recommended_id"]
    lot = next((lot for lot in data["lots"] if lot["id"] == chosen), None)
    if not lot:
        return "No open lots match this permit. Choose another permit or destination."
    action = "Say open Google Maps when you're ready." if lot.get("maps_lot_pin") else "Say preview the route."
    return f"For {data['destination']['short']}, try {lot['name']}. {lot['open_count']} of {lot['total_count']} marked spaces are open. {action}"


def register_voice(app, recommend, destinations, ffmpeg, demo_class=None):
    gate = threading.Lock()
    last_request = [0.0]
    last_speech = [0.0]

    def navigation_reply(data, lot_id=None):
        chosen = lot_id or data['recommended_id']
        lot = next((item for item in data['lots'] if item['id'] == chosen), None)
        pin = lot.get('maps_lot_pin') if lot else None
        if not pin or pin.get('kind') not in {'usm_linked_lot_pin', 'user_supplied_lot_pin'}:
            return None
        return {'lot_id': lot['id'], 'navigation_url': 'https://www.google.com/maps/dir/?' + urlencode({
            'api': '1', 'destination': f"{pin['lat']},{pin['lng']}", 'travelmode': 'driving'}),
            'reply': f"Opening Google Maps for {lot['name']}."}

    def command_result(transcript, context, mode, permit, transcript_source):
        # All context is revalidated against current catalog/permit data. No URL or
        # arbitrary speech text supplied by the client can be executed or spoken.
        validation = recommend(next(iter(destinations)), mode, permit)
        if isinstance(validation, tuple):
            return validation
        intent = interpret_request(transcript, destinations, demo_class, context)
        if 'error' in intent:
            return jsonify(transcript=transcript, error=intent['error']), 422
        action = intent['action']
        base = {'action': action, 'transcript': transcript, 'transcript_source': transcript_source}
        if action in {'dashboard', 'cancel', 'vision'}:
            replies = {'dashboard': 'No problem. Where would you like to go?',
                       'cancel': 'Cancelled. Your parking pick is still on screen.',
                       'vision': 'Opening the vision dashboard.'}
            return jsonify(**base, reply=replies[action])
        destination_id = intent['destination_id']
        response = recommend(destination_id, mode, permit)
        if isinstance(response, tuple):
            return response
        data = response.get_json()
        lot_id = intent.get('lot_id') or data['recommended_id']
        if lot_id is not None and (not isinstance(lot_id, str) or lot_id not in {lot['id'] for lot in data['lots']}):
            return jsonify(transcript=transcript, error='That lot does not match your current permit. Choose a matching lot.'), 422
        extra = {}
        if action == 'open_maps':
            extra = navigation_reply(data, lot_id)
            if not extra:
                return jsonify(transcript=transcript, error='Your selected lot has no Google Maps handoff. Say “preview the route” or choose a lot with a Maps link.'), 422
        return jsonify(**base, destination_id=destination_id, recommendation=data,
                       **({'lot_id': lot_id, 'reply': spoken_reply(data, lot_id)} if not extra else extra))

    @app.post('/api/voice/command')
    def browser_voice_command():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get('transcript'), str) or not 0 < len(payload['transcript']) <= 600:
            return jsonify(error='Say a short parking request.'), 400
        return command_result(payload['transcript'], payload.get('voice_context'),
                              payload.get('mode', 'student'), payload.get('permit', 'commuter'), 'browser')

    @app.get("/api/voice/status")
    def voice_status():
        enabled = bool(os.environ.get("ELEVENLABS_API_KEY", "").strip())
        return jsonify(enabled=enabled, agent_configured=bool(enabled and configured_agent_id()), max_seconds=MAX_SECONDS,
                       message="Say where you're headed." if enabled else
                       "Voice is off. Add a server key to enable it; buttons still work.")

    @app.before_request
    def guard_voice():
        if not request.path.startswith("/api/voice/") or request.method != "POST":
            return None
        # Do not let an unrelated web page spend the local server's API credits.
        origin = request.headers.get("Origin", "")
        if not origin or urlsplit(origin).netloc != request.host:
            return jsonify(error="Voice requests must come from this ParkLens page."), 403
        if not os.environ.get("ELEVENLABS_API_KEY", "").strip():
            return jsonify(error="Voice is off. Set ELEVENLABS_API_KEY on the server and restart. Use a destination button."), 503
        request.max_content_length = MAX_AUDIO + 65536

    def provider_error(exc):
        if isinstance(exc, requests.HTTPError):
            status = exc.response.status_code
            if status in (401, 403):
                return "ElevenLabs rejected the key or its permissions. Check server setup; use a destination button."
            if status == 429:
                return "ElevenLabs is busy or the voice quota is exhausted. Try again later or use a button."
        return "ElevenLabs could not be reached. Check internet access or use a destination button."

    @app.post("/api/voice/request")
    def voice_request():
        if not gate.acquire(blocking=False):
            return jsonify(error="Voice is busy. Please try again shortly."), 429
        try:
            if time.monotonic() - last_request[0] < 2:
                return jsonify(error="Please wait a moment before another voice request."), 429
            last_request[0] = time.monotonic()
            # Validate settings before any paid external request.
            mode = request.form.get("mode", "student")
            permit = request.form.get("permit", "commuter")
            validation = recommend(next(iter(destinations)), mode, permit)
            if isinstance(validation, tuple):
                return validation
            audio = request.files.get("audio")
            if not audio:
                return jsonify(error="Record a short destination request first."), 400
            raw = audio.read(MAX_AUDIO + 1)
            if not raw or len(raw) > MAX_AUDIO:
                return jsonify(error="Keep voice requests under 12 seconds and 4 MB."), 400
            # Decode only a short prefix. This bounds provider cost even for a crafted upload.
            decoded = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                                      "-t", str(MAX_SECONDS + 1), "-vn", "-ac", "1", "-ar", "16000",
                                      "-f", "s16le", "pipe:1"], input=raw, capture_output=True, timeout=8)
            if decoded.returncode or len(decoded.stdout) < 3200:
                return jsonify(error="Could not hear that recording. Try again or choose a destination."), 400
            if len(decoded.stdout) > MAX_SECONDS * 32000:
                return jsonify(error="That recording is too long. Try a request under 12 seconds."), 400
            import io
            import wave
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(decoded.stdout)
            response = requests.post(API + "/speech-to-text", headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"].strip()},
                                     files={"file": ("request.wav", buffer.getvalue(), "audio/wav")},
                                     data={"model_id": "scribe_v2", "language_code": "en", "tag_audio_events": "false"},
                                     timeout=(5, 25))
            response.raise_for_status()
            transcript_data = response.json()
            if not isinstance(transcript_data, dict):
                raise ValueError("Invalid transcription response")
            transcript = str(transcript_data.get("text", ""))[:600]
            try:
                context = json.loads(request.form.get('voice_context', '{}'))
            except (TypeError, ValueError):
                context = {}
            if not isinstance(context, dict):
                context = {}
            if not context:
                context = {'screen': request.form.get('context', 'destination')}
            return command_result(transcript, context, mode, permit, 'elevenlabs')
        except RequestEntityTooLarge:
            return jsonify(error="Keep voice requests under 12 seconds and 4 MB."), 413
        except subprocess.TimeoutExpired:
            return jsonify(error="Could not read that recording. Try again or use a button."), 400
        except (requests.RequestException, ValueError) as exc:
            # Never forward upstream bodies/headers, which can contain credentials or transcript data.
            return jsonify(error=provider_error(exc)), 502
        finally:
            gate.release()

    @app.post("/api/voice/speak")
    def voice_speak():
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify(error="Choose a campus destination."), 400
        action = payload.get('action')
        if action in {'dashboard', 'cancel', 'vision'}:
            reply = {'dashboard': 'No problem. Where would you like to go?',
                     'cancel': 'Cancelled. Your parking pick is still on screen.',
                     'vision': 'Opening the vision dashboard.'}[action]
        else:
            response = recommend(payload.get("destination", ""), payload.get("mode", "student"), payload.get("permit", "commuter"))
            if isinstance(response, tuple):
                return response
            data = response.get_json()
            if payload.get("lot_id") and (not isinstance(payload['lot_id'], str) or payload["lot_id"] not in {lot["id"] for lot in data["lots"]}):
                return jsonify(error="Choose a lot from this recommendation."), 400
            if action == 'open_maps':
                navigation = navigation_reply(data, payload.get('lot_id'))
                if not navigation:
                    return jsonify(error='This lot has no Google Maps handoff.'), 400
                reply = navigation['reply']
            else:
                reply = spoken_reply(data, payload.get("lot_id"))
        if not gate.acquire(blocking=False):
            return jsonify(error="Voice is busy. The recommendation is ready on screen."), 429
        try:
            if time.monotonic() - last_speech[0] < 2:
                return jsonify(error="Please wait a moment before another spoken response."), 429
            last_speech[0] = time.monotonic()
            voice_id = os.environ.get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID)
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", voice_id):
                return jsonify(error="Check ELEVENLABS_VOICE_ID on the server."), 503
            audio = requests.post(API + f"/text-to-speech/{voice_id}",
                                  headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"].strip()},
                                  params={"output_format": "mp3_44100_128"},
                                  json={"text": reply, "model_id": "eleven_flash_v2_5"}, timeout=(5, 20))
            audio.raise_for_status()
            return jsonify(reply=reply, audio=base64.b64encode(audio.content).decode("ascii"))
        except requests.RequestException as exc:
            return jsonify(error=provider_error(exc)), 502
        finally:
            gate.release()

    register_agent(app, recommend, destinations, demo_class, command_result)

    @app.after_request
    def private_voice_response(response):
        if request.path.startswith("/api/voice/"):
            response.headers["Cache-Control"] = "no-store"
        return response
