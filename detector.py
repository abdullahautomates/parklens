"""YOLO vehicle detection and per-space occupancy for ParkLens."""

import subprocess
from datetime import datetime, timezone

import cv2
import numpy as np
import torch
from ultralytics import YOLO


VEHICLE_CLASSES = [2, 3, 5, 7]  # COCO: car, motorcycle, bus, truck
GREEN = (143, 220, 68)  # BGR
RED = (81, 105, 249)


def occupied_spaces(polygons, boxes):
    """Assign each detected vehicle to its best-overlapping marked space."""
    occupied = [False] * len(polygons)
    matched_boxes = []
    for box_index, (x1, y1, x2, y2) in enumerate(boxes):
        rectangle = np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], np.float32)
        box_area = max(1.0, (x2 - x1) * (y2 - y1))
        best_index, best_score = None, 0.24
        for index, polygon in enumerate(polygons):
            area = cv2.contourArea(polygon)
            intersection, _ = cv2.intersectConvexConvex(polygon, rectangle)
            score = intersection / max(1.0, min(area, box_area))
            if score > best_score:
                best_index, best_score = index, score
        if best_index is not None:
            occupied[best_index] = True
            matched_boxes.append(box_index)
    return occupied, matched_boxes


def draw_frame(frame, polygons, hits, detections):
    overlay = frame.copy()
    for polygon, hit in zip(polygons, hits):
        cv2.fillPoly(overlay, [polygon.astype(np.int32)], RED if hit else GREEN)
    cv2.addWeighted(overlay, 0.21, frame, 0.79, 0, frame)
    for index, (polygon, hit) in enumerate(zip(polygons, hits), 1):
        points = polygon.astype(np.int32)
        color = RED if hit else GREEN
        cv2.polylines(frame, [points], True, color, 3, cv2.LINE_AA)
        center = points.mean(axis=0).astype(int)
        label = f"P{index:02d}  {'OCCUPIED' if hit else 'OPEN'}"
        font_scale = max(0.48, min(0.7, frame.shape[1] / 1600))
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 2)
        x = max(2, min(int(center[0] - tw / 2), frame.shape[1] - tw - 8))
        y = max(th + 7, min(int(center[1]), frame.shape[0] - 5))
        cv2.rectangle(frame, (x - 4, y - th - 6), (x + tw + 4, y + 5), (22, 26, 31), -1)
        cv2.putText(frame, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, 2, cv2.LINE_AA)
    for box, label, confidence in detections:
        x1, y1, x2, y2 = map(int, box)
        cv2.rectangle(frame, (x1, y1), (x2, y2), (96, 196, 255), 2, cv2.LINE_AA)
        text = f"{label} {confidence:.2f}"
        cv2.putText(frame, text, (x1, max(18, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (96, 196, 255), 2, cv2.LINE_AA)
    return frame


def process_video(folder, job, model_path, ffmpeg, save):
    video = cv2.VideoCapture(str(folder / "original.mp4"))
    if not video.isOpened():
        raise RuntimeError("Could not reopen the uploaded video.")
    width, height, fps = job["width"], job["height"], job["fps"]
    polygons = [np.array([[x * width, y * height] for x, y in space], np.float32)
                for space in job["spaces"]]
    model = YOLO(str(model_path))
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    output = folder / "annotated.mp4"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
        "-pixel_format", "bgr24", "-video_size", f"{width}x{height}",
        "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(output),
    ]
    encoder = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    samples = []
    frame_index = 0
    try:
        while True:
            ok, frame = video.read()
            if not ok:
                break
            result = model.predict(frame, conf=0.25, classes=VEHICLE_CLASSES,
                                   imgsz=1280, device=device, verbose=False)[0]
            detections = []
            for box in result.boxes:
                coordinates = box.xyxy[0].cpu().numpy().tolist()
                label = model.names[int(box.cls[0])]
                detections.append((coordinates, label, float(box.conf[0])))
            hits, matched = occupied_spaces(polygons, [item[0] for item in detections])
            occupied = sum(hits)
            samples.append([round(frame_index / fps, 3), len(polygons) - occupied,
                            occupied, [int(hit) for hit in hits]])
            annotated = draw_frame(frame, polygons, hits, [detections[index] for index in matched])
            encoder.stdin.write(annotated.tobytes())
            frame_index += 1
            if frame_index % 15 == 0:
                job.update(samples=samples, progress=min(99, round(100 * frame_index / max(1, job["frames"]))))
                save(folder, job)
        encoder.stdin.close()
        stderr = encoder.stderr.read().decode("utf-8", "replace")
        if encoder.wait() != 0:
            raise RuntimeError("Video encoding failed: " + stderr[-250:])
        if frame_index == 0:
            raise RuntimeError("The video has no readable frames.")
        job.update(status="complete", progress=100, samples=samples, frames=frame_index,
                   duration=round(frame_index / fps, 2),
                   latest_space_states=samples[-1][3],
                   analyzed_at=datetime.now(timezone.utc).isoformat())
        save(folder, job)
    finally:
        video.release()
        if encoder.poll() is None:
            encoder.kill()
            encoder.wait()
