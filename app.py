"""Local ParkLens web app. Run with: .venv/bin/python app.py"""

import json
import hashlib
import math
import os
import shutil
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np
from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from detector import process_video
from voice import register_voice
from server_config import load_server_secrets

load_server_secrets()


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
ALLOWED = {"mp4", "mov", "m4v", "avi", "mkv", "webm"}
MODEL_PATH = ROOT / "yolo26n.pt"
STUDENT_SOURCE = DATA / "student_source.json"
UNVERIFIED_DEMO_JOB_ID = "cc5c411b-a01b-4ba6-9085-a7d6e61503a1"
COCHRAN_JOB_ID = "dbc65984-1667-46fb-9eaa-c7a6f50f63b1"

# Approximate pixel positions on the supplied 2024–25 USM Hattiesburg map.
# These are map markers, not geographic coordinates or surveyed parking spaces.
MAP_VERSION = "usm_hattiesburg_2024_25"
DEMO_START = {"name": "Information Booth near Centennial Gateway", "x": 2550, "y": 2405,
              "is_demo": True, "is_gps": False}
# USM's parking page links Greene Lot to this Google Maps lot pin. It is not a
# surveyed driveway entrance or an individual parking space.
MAPS_LOT_PINS = {
    "thad_cochran": {"lat": 31.330034, "lng": -89.333004,
                     "kind": "user_supplied_lot_pin",
                     "source_url": "https://maps.app.goo.gl/rRpe6d8CPPhp4DzF7"},
    "greene": {"lat": 31.328095, "lng": -89.335732,
               "kind": "usm_linked_lot_pin",
               "source_url": "https://www.usm.edu/parking-transit-services/mhsaa-parking.php"},
}
DESTINATIONS = {
    "thad_cochran_center": {"name": "Thad Cochran Center", "short": "Thad Cochran Center", "grid": "7D", "x": 2560, "y": 1515},
    "cook_library": {"name": "Cook Library", "short": "Cook Library", "grid": "6E", "x": 2290, "y": 2025},
    "payne_center": {"name": "Payne Center", "short": "Payne Center", "grid": "5D", "x": 1860, "y": 1370},
}
LOTS = {
    "thad_cochran": {"name": "Thad Cochran Lot", "grid": "6D", "zone": "Commuter", "x": 2310, "y": 1450, "demo_open": 0, "demo_total": 0, "visitor": True},
    "parking_garage": {"name": "Parking Garage", "grid": "6C", "zone": "Open + reserved", "x": 2350, "y": 1190, "demo_open": 5, "demo_total": 18, "visitor": True},
    "payne_center": {"name": "Payne Center Lot", "grid": "5C", "zone": "Commuter", "x": 2070, "y": 1190, "demo_open": 3, "demo_total": 14, "visitor": True},
    "ross_north": {"name": "Ross Boulevard North Lot", "grid": "3E", "zone": "Commuter", "x": 1220, "y": 1995, "demo_open": 7, "demo_total": 25, "visitor": True},
    "ross_south": {"name": "Ross Boulevard South Lot", "grid": "3F", "zone": "Open — all permits", "x": 1235, "y": 2325, "demo_open": 8, "demo_total": 22, "visitor": True},
    "greene": {"name": "Greene Lot", "grid": "5E", "zone": "Commuter", "x": 2045, "y": 1895, "demo_open": 4, "demo_total": 12, "visitor": True},
    "international_center": {"name": "International Center Lot", "grid": "5E", "zone": "Faculty / staff", "x": 1870, "y": 1910, "demo_open": 2, "demo_total": 9, "visitor": True},
    "liberal_arts": {"name": "Liberal Arts Lot", "grid": "5F", "zone": "Faculty / staff", "x": 1900, "y": 2295, "demo_open": 3, "demo_total": 11, "visitor": True},
    "hurst": {"name": "Hurst Lot", "grid": "5F", "zone": "Faculty / staff", "x": 2050, "y": 2295, "demo_open": 2, "demo_total": 8, "visitor": True},
    "kelley": {"name": "Kelley Lot", "grid": "5G", "zone": "Commuter", "x": 2040, "y": 2425, "demo_open": 4, "demo_total": 10, "visitor": True},
    "bolton": {"name": "Bolton Lot", "grid": "7E", "zone": "Open — all permits", "x": 2845, "y": 2010, "demo_open": 3, "demo_total": 12, "visitor": True},
    "mccarty": {"name": "McCarty Lot", "grid": "8D", "zone": "Residence halls", "x": 3105, "y": 1345, "demo_open": 6, "demo_total": 16, "visitor": True},
    "century_park_north": {"name": "Century Park North Lot", "grid": "7C", "zone": "Residence halls", "x": 2780, "y": 945, "demo_open": 5, "demo_total": 17, "visitor": True},
}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024
_write_lock = threading.Lock()


@app.context_processor
def student_assets():
    files = ('student.js', 'student-motion.js', 'student-agent.js', 'student.css')
    version = hashlib.sha256(b''.join((ROOT / 'static' / file).read_bytes() for file in files)).hexdigest()[:12]
    return {'student_asset_version': version, 'vision_job_id': COCHRAN_JOB_ID}


@app.after_request
def fresh_student_page(response):
    if request.path == '/student':
        response.headers['Cache-Control'] = 'no-store'
    return response


def job_dir(job_id):
    try:
        if str(uuid.UUID(job_id)) != job_id:
            raise ValueError
    except ValueError:
        return None
    folder = DATA / job_id
    return folder if folder.is_dir() else None


def read_job(folder):
    with (folder / "job.json").open() as handle:
        return json.load(handle)


def write_job(folder, job):
    with _write_lock:
        temporary = folder / "job.json.tmp"
        with temporary.open("w") as handle:
            json.dump(job, handle, separators=(",", ":"))
        temporary.replace(folder / "job.json")


def error(message, status=400):
    return jsonify({"error": message}), status


@app.errorhandler(RequestEntityTooLarge)
def too_large(_exc):
    return error("Video is too large. The limit is 500 MB.", 413)


@app.get("/")
def home():
    return render_template("index.html")


@app.post("/api/jobs")
def upload():
    file = request.files.get("video")
    if not file or not file.filename:
        return error("Choose a video file first.")
    name = secure_filename(file.filename)
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in ALLOWED:
        return error("Use an MP4, MOV, M4V, AVI, MKV, or WebM video.")
    job_id = str(uuid.uuid4())
    folder = DATA / job_id
    folder.mkdir()
    source = folder / ("source." + extension)
    file.save(source)
    original = folder / "original.mp4"
    command = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
        "-vf", "scale=trunc(min(1280\\,iw)/2)*2:-2", "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(original),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        shutil.rmtree(folder)
        return error("Could not read this video. " + result.stderr.strip()[-250:])
    source.unlink(missing_ok=True)
    capture = cv2.VideoCapture(str(original))
    ok, frame = capture.read()
    if not ok:
        capture.release()
        shutil.rmtree(folder)
        return error("The video contains no readable frames.")
    height, width = frame.shape[:2]
    fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
    frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    capture.release()
    cv2.imwrite(str(folder / "preview.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
    job = {
        "id": job_id, "filename": name, "status": "ready", "width": width,
        "height": height, "fps": fps, "frames": frames,
        "duration": round(frames / fps, 2) if frames else 0,
        "spaces": [], "progress": 0, "samples": [], "error": None,
        "latest_space_states": [], "analyzed_at": None,
    }
    write_job(folder, job)
    return jsonify(job), 201


@app.get("/api/jobs/<job_id>")
def status(job_id):
    folder = job_dir(job_id)
    if folder is None:
        return error("Job not found.", 404)
    return jsonify(read_job(folder))


@app.put("/api/jobs/<job_id>/spaces")
def set_spaces(job_id):
    folder = job_dir(job_id)
    if folder is None:
        return error("Job not found.", 404)
    job = read_job(folder)
    if job["status"] == "processing":
        return error("Wait for processing to finish before changing spaces.", 409)
    spaces = (request.get_json(silent=True) or {}).get("spaces")
    if not isinstance(spaces, list) or not 1 <= len(spaces) <= 100:
        return error("Mark between 1 and 100 parking spaces.")
    try:
        clean = []
        for polygon in spaces:
            if len(polygon) != 4:
                raise ValueError
            points = []
            for point in polygon:
                if len(point) != 2:
                    raise ValueError
                x, y = float(point[0]), float(point[1])
                if not (0 <= x <= 1 and 0 <= y <= 1):
                    raise ValueError
                points.append([x, y])
            pixel_points = np.array(
                [[x * job["width"], y * job["height"]] for x, y in points],
                dtype=np.float32,
            )
            hull = cv2.convexHull(pixel_points)
            if len(hull) != 4 or cv2.contourArea(pixel_points) < 100 or not cv2.isContourConvex(pixel_points):
                raise ValueError
            clean.append(points)
    except (TypeError, ValueError, OverflowError):
        return error("Each space needs four distinct corners inside the video frame.")
    job.update(spaces=clean, samples=[], progress=0, status="ready", error=None,
               latest_space_states=[], analyzed_at=None)
    write_job(folder, job)
    return jsonify(job)


def run_job(folder):
    job = read_job(folder)
    try:
        process_video(folder, job, MODEL_PATH, FFMPEG, write_job)
    except Exception as exc:
        job = read_job(folder)
        job.update(status="error", error=str(exc)[:400])
        write_job(folder, job)


@app.post("/api/jobs/<job_id>/process")
def process(job_id):
    folder = job_dir(job_id)
    if folder is None:
        return error("Job not found.", 404)
    job = read_job(folder)
    if not job["spaces"]:
        return error("Mark at least one parking space first.")
    if job["status"] == "processing":
        return error("This video is already processing.", 409)
    job.update(status="processing", progress=0, samples=[], error=None,
               latest_space_states=[], analyzed_at=None)
    write_job(folder, job)
    threading.Thread(target=run_job, args=(folder,), daemon=True).start()
    return jsonify(job), 202


@app.get("/api/jobs/<job_id>/<asset>")
def media(job_id, asset):
    folder = job_dir(job_id)
    if folder is None or asset not in {"preview", "original", "annotated"}:
        return error("File not found.", 404)
    path = folder / ({"preview": "preview.jpg", "original": "original.mp4", "annotated": "annotated.mp4"}[asset])
    if not path.is_file():
        return error("File is not ready yet.", 404)
    return send_file(path, mimetype="image/jpeg" if asset == "preview" else "video/mp4", conditional=True)


@app.get("/student")
def student_home():
    return render_template("student.html", vision_job_id=COCHRAN_JOB_ID)


# Explicit presentation fixture, independent of the current day/time and SOAR.
DEMO_CLASS = {"id": "demo-cochran-class", "title": "First-year seminar",
              "destination_id": "thad_cochran_center", "destination_name": "Thad Cochran Center",
              "time_label": "10:00 AM", "course": "ENG 101", "source_kind": "demo",
              "source_label": "Demo schedule", "soar_connected": False}


@app.get("/api/student/schedule")
def student_schedule():
    return jsonify({"next_class": DEMO_CLASS, "source_kind": "demo", "soar_connected": False})


@app.get("/api/student/source")
def get_student_source():
    return jsonify({"source": read_student_source(), "lots": LOTS,
                    "destinations": DESTINATIONS, "map_version": MAP_VERSION,
                    "demo_start": DEMO_START, "unverified_demo_job_id": UNVERIFIED_DEMO_JOB_ID})


def read_student_source():
    if not STUDENT_SOURCE.exists():
        return None
    source = json.loads(STUDENT_SOURCE.read_text())
    # A legacy mapping to invented positions cannot be attached to real USM lots.
    return source if (source.get("map_version") == MAP_VERSION and source.get("verified") is True
                      and source.get("camera_name") and source.get("job_id") != UNVERIFIED_DEMO_JOB_ID) else None


@app.put("/api/student/source")
def set_student_source():
    payload = request.get_json(silent=True) or {}
    if payload.get("job_id") == UNVERIFIED_DEMO_JOB_ID:
        return error("This recording is not verified as a USM campus camera and cannot be mapped to a lot.")
    if payload.get("verified") is not True:
        return error("Confirm that this camera actually views the selected USM lot.")
    camera_name = str(payload.get("camera_name", "")).strip()
    if not 3 <= len(camera_name) <= 100:
        return error("Name the verified USM camera before saving a lot mapping.")
    folder = job_dir(str(payload.get("job_id", "")))
    if folder is None:
        return error("Choose a completed analysis first.")
    job = read_job(folder)
    states = job.get("latest_space_states", [])
    if job["status"] != "complete" or len(states) != len(job["spaces"]):
        return error("Run AI analysis again to save per-space states before publishing.")
    assignments = payload.get("assignments")
    if not isinstance(assignments, dict) or not assignments:
        return error("Map at least one camera space to a verified USM lot.")
    allowed_ids = {f"P{i:02d}" for i in range(1, len(job["spaces"]) + 1)}
    if any(key not in allowed_ids or value not in LOTS for key, value in assignments.items()):
        return error("A camera space or USM lot is invalid.")
    source = {"job_id": job["id"], "camera_name": camera_name, "assignments": assignments,
              "map_version": MAP_VERSION, "verified": True,
              "published_at": datetime.now(timezone.utc).isoformat()}
    temporary = STUDENT_SOURCE.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(source, separators=(",", ":")))
    temporary.replace(STUDENT_SOURCE)
    return jsonify({"source": source})


@app.get("/api/student/recommendations")
def student_recommendations():
    return parking_recommendation(request.args.get("destination", ""),
                                  request.args.get("mode", "student"),
                                  request.args.get("permit", "commuter"))


def parking_recommendation(destination_id, mode="student", permit="commuter"):
    """One destination contract for buttons, voice, and a future destination source."""
    if not isinstance(destination_id, str) or destination_id not in DESTINATIONS:
        return error("Choose a campus destination.")
    if not isinstance(mode, str) or mode not in {"student", "visitor"}:
        return error("Choose student or visitor parking.")
    permit_zones = {
        "commuter": {"Commuter", "Open — all permits", "Open + reserved"},
        "residence": {"Residence halls", "Open — all permits", "Open + reserved"},
        "faculty": {"Faculty / staff", "Open — all permits", "Open + reserved"},
    }
    if not isinstance(permit, str) or permit not in permit_zones:
        return error("Choose a valid permit filter.")
    destination = DESTINATIONS[destination_id]
    source = read_student_source()
    mapped_states = {}
    analyzed_at = None
    source_job_id = None
    source_camera_name = None
    if source:
        folder = job_dir(source["job_id"])
        if folder:
            job = read_job(folder)
            states = job.get("latest_space_states", [])
            if job["status"] == "complete" and len(states) == len(job["spaces"]):
                analyzed_at = job.get("analyzed_at")
                source_job_id = job["id"]
                source_camera_name = source["camera_name"]
                for camera_id, lot_id in source["assignments"].items():
                    index = int(camera_id[1:]) - 1
                    if 0 <= index < len(states):
                        mapped_states.setdefault(lot_id, []).append({"id": camera_id,
                                                                       "available": not bool(states[index])})
    lots = []
    for lot_id, lot in LOTS.items():
        if mode == "visitor" and not lot["visitor"]:
            continue
        if mode == "student" and lot["zone"] not in permit_zones[permit]:
            continue
        camera_spaces = mapped_states.get(lot_id, [])
        recorded = bool(camera_spaces)
        open_count = sum(space["available"] for space in camera_spaces) if recorded else lot["demo_open"]
        total_count = len(camera_spaces) if recorded else lot["demo_total"]
        map_distance = round(math.hypot(lot["x"] - destination["x"],
                                        lot["y"] - destination["y"]))
        lots.append({"id": lot_id, "name": lot["name"], "grid": lot["grid"],
                     "zone": "Visitor parking" if mode == "visitor" else lot["zone"],
                     "main_zone": lot["zone"], "x": lot["x"], "y": lot["y"],
                     "open_count": open_count, "total_count": total_count,
                     "source_kind": "recorded" if recorded else "demo",
                     "camera_spaces": camera_spaces, "map_distance": map_distance,
                     "maps_lot_pin": MAPS_LOT_PINS.get(lot_id)})
    lots.sort(key=lambda lot: (lot["open_count"] == 0, lot["map_distance"]))
    recommended = next((lot["id"] for lot in lots if lot["open_count"]), None)
    basis = "map_proximity"
    # Favor the identified campus recording and supplied lot pin for this trip.
    cochran = next((lot for lot in lots if lot["id"] == "thad_cochran" and lot["open_count"]), None)
    if destination_id == "thad_cochran_center" and cochran:
        recommended = "thad_cochran"
        basis = "recorded_navigation_handoff"
        lots.sort(key=lambda lot: (lot["id"] != recommended, lot["open_count"] == 0, lot["map_distance"]))
    return jsonify({"destination": {"id": destination_id, **destination},
                    "mode": mode, "permit": permit, "lots": lots, "recommended_id": recommended,
                    "recommendation_basis": basis,
                    "source_job_id": source_job_id, "source_camera_name": source_camera_name,
                    "analyzed_at": analyzed_at,
                    "demo_start": DEMO_START,
                    "is_live": False, "map_is_official": True,
                    "map_year": "2024–25", "location_precision": "approximate lot marker",
                    "route_is_demo": True})


register_voice(app, parking_recommendation, DESTINATIONS, FFMPEG, DEMO_CLASS)


if __name__ == "__main__":
    if not MODEL_PATH.is_file():
        raise SystemExit("Missing yolo26n.pt in the project folder. See Setup in README.md.")
    port = int(os.environ.get("PORT", "5001"))
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True, use_reloader=False)
