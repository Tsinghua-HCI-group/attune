"""Real-time eye signal extraction (EAR & PERCLOS) for Attune.

Privacy-by-design: raw camera frames are processed strictly in memory and discarded immediately.
Only derived numeric summaries (EAR, PERCLOS, valid-frame ratio, timestamps) are retained.

Supports three graceful backends:
1. MediaPipe FaceMesh (exact 468 landmarks -> Soukupova & Cech 2016 6-point EAR)
2. OpenCV Haar Cascades + eyelid opening ratio fallback (works offline with cv2 4.7+)
3. Synthetic physiology simulator (for headless testing & camera-free demos)
"""

from __future__ import annotations

import base64
import math
import os
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    import cv2  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None

try:
    import mediapipe as mp  # type: ignore
except Exception:
    mp = None


# Standard MediaPipe 468-point FaceMesh landmark indices for Soukupova & Cech (2016) EAR
MP_LEFT_EYE = (33, 160, 158, 133, 153, 144)
MP_RIGHT_EYE = (362, 385, 387, 263, 373, 380)
MP_NOSE_TIP = 1
MP_MOUTH_LEFT = 61
MP_MOUTH_RIGHT = 291


def euclidean_dist(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def compute_ear_from_6_points(pts: Sequence[Tuple[float, float]]) -> float:
    """Compute Eye Aspect Ratio (Soukupova & Cech, 2016):
    EAR = (||p2 - p6|| + ||p3 - p5||) / (2 * ||p1 - p4||)
    """
    if len(pts) != 6:
        raise ValueError("EAR requires exactly 6 ordered eye landmark points [p1..p6]")
    horiz = euclidean_dist(pts[0], pts[3])
    if horiz <= 1e-6:
        return 0.0
    v1 = euclidean_dist(pts[1], pts[5])
    v2 = euclidean_dist(pts[2], pts[4])
    return (v1 + v2) / (2.0 * horiz)


@dataclass
class FrameObservation:
    timestamp_s: float
    dt_s: float
    ear_left: Optional[float]
    ear_right: Optional[float]
    ear_avg: Optional[float]
    is_valid: bool
    is_closed: bool
    facing_screen: bool
    blink_event: bool
    blink_duration_ms: Optional[float]
    prolonged_closure_event: bool
    phase: str
    algorithm: str
    overlay: Optional[Dict[str, Any]] = None


class EyeSignalEngine:
    """Stateful real-time EAR + rolling PERCLOS processor with per-user calibration.

    Critical methodological invariant:
    - Missing / invalid frames (no face, not facing screen, occlusion) are NEVER treated as closed eyes.
    - PERCLOS is calculated strictly over valid observation time:
      PERCLOS = (closed_valid_time / total_valid_time) * 100.
    """

    def __init__(
        self,
        ear_baseline: float = 0.31,
        ear_closure_ratio: float = 0.72,
        exclude_short_blinks: bool = False,
        max_buffer_sec: float = 360.0,
        require_both_eyes: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self.ear_baseline = float(ear_baseline)
        self.ear_closure_ratio = float(ear_closure_ratio)
        self.closure_threshold = round(self.ear_baseline * self.ear_closure_ratio, 4)
        self.exclude_short_blinks = bool(exclude_short_blinks)
        self.max_buffer_sec = float(max_buffer_sec)
        self.require_both_eyes = require_both_eyes

        self._buffer: Deque[FrameObservation] = deque()
        self._last_ts_s: Optional[float] = None
        self._was_closed: bool = False
        self._closed_started_s: Optional[float] = None
        self._prolonged_flagged_for_current: bool = False
        self._smoothed_face_box: Optional[List[float]] = None

        # Calibration state (3-second open-eye baseline capture)
        self._calibrating: bool = False
        self._cal_started_s: float = 0.0
        self._cal_duration_s: float = 3.0
        self._cal_samples: List[float] = []
        self._last_calibration_meta: Dict[str, Any] = {
            "calibrated": False,
            "ear_baseline": self.ear_baseline,
            "ear_closure_ratio": self.ear_closure_ratio,
            "closure_threshold": self.closure_threshold,
            "method": "default_prior",
        }

        # Synthetic simulator state
        self._sim_rng = random.Random(42)
        self._sim_next_blink_s: float = 0.0
        self._sim_blink_end_s: float = 0.0
        self._sim_away_end_s: float = 0.0

        # Lazy vision backend init
        self.algorithm = "simulator"
        self._face_mesh = None
        self._face_cascade = None
        self._eye_cascade = None
        self._init_vision_backends()

        self._latest_telemetry: Dict[str, Any] = {
            "facing_screen": False,
            "is_valid": False,
            "is_closed": False,
            "ear_avg": None,
            "ear_left": None,
            "ear_right": None,
            "perclos_60s": None,
            "valid_sec_60s": 0.0,
            "valid_ratio_60s": 0.0,
            "blink_rate_60s": 0.0,
            "mean_blink_dur_ms_60s": None,
            "prolonged_closures_60s": 0,
            "ear_baseline": self.ear_baseline,
            "closure_threshold": self.closure_threshold,
            "perclos_definition": self.get_perclos_definition(),
            "calibrating": False,
            "calibration_progress": 0.0,
            "algorithm": self.algorithm,
            "overlay": None,
            "timestamp_ms": int(time.time() * 1000),
        }

    def get_perclos_definition(self) -> str:
        suffix = "excl_short_blinks_150ms" if self.exclude_short_blinks else "all_valid_closures"
        return f"ear_ratio_{self.ear_closure_ratio:.2f}_{suffix}"

    def _init_vision_backends(self) -> None:
        if mp is not None:
            try:
                self._face_mesh = mp.solutions.face_mesh.FaceMesh(
                    max_num_faces=1,
                    refine_landmarks=True,
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
                self.algorithm = "mediapipe_facemesh_ear"
                return
            except Exception:
                self._face_mesh = None

        if cv2 is not None:
            cascade_dirs = [
                Path("/usr/local/share/opencv4/haarcascades"),
                Path("/usr/share/opencv4/haarcascades"),
                Path("/usr/share/opencv/haarcascades"),
            ]
            if hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
                cascade_dirs.insert(0, Path(cv2.data.haarcascades))
            for d in cascade_dirs:
                face_xml = d / "haarcascade_frontalface_alt2.xml"
                if not face_xml.exists():
                    face_xml = d / "haarcascade_frontalface_default.xml"
                eye_xml = d / "haarcascade_eye_tree_eyeglasses.xml"
                if not eye_xml.exists():
                    eye_xml = d / "haarcascade_eye.xml"
                if face_xml.exists() and eye_xml.exists():
                    fc = cv2.CascadeClassifier(str(face_xml))
                    ec = cv2.CascadeClassifier(str(eye_xml))
                    if not fc.empty() and not ec.empty():
                        self._face_cascade = fc
                        self._eye_cascade = ec
                        self.algorithm = "opencv_haar_eyelid_ear"
                        return

        self.algorithm = "simulator_only"

    def set_calibration(self, ear_baseline: float, ear_closure_ratio: Optional[float] = None, meta: Optional[Dict] = None) -> Dict[str, Any]:
        with self._lock:
            self.ear_baseline = round(float(ear_baseline), 4)
            if ear_closure_ratio is not None:
                self.ear_closure_ratio = float(ear_closure_ratio)
            self.closure_threshold = round(self.ear_baseline * self.ear_closure_ratio, 4)
            self._last_calibration_meta = {
                "calibrated": True,
                "ear_baseline": self.ear_baseline,
                "ear_closure_ratio": self.ear_closure_ratio,
                "closure_threshold": self.closure_threshold,
                "algorithm": self.algorithm,
                **(meta or {}),
            }
            return dict(self._last_calibration_meta)

    def start_calibration(self, duration_sec: float = 3.0) -> Dict[str, Any]:
        with self._lock:
            self._calibrating = True
            self._cal_started_s = time.time()
            self._cal_duration_s = max(1.0, float(duration_sec))
            self._cal_samples = []
            return {"calibrating": True, "duration_sec": self._cal_duration_s}

    def get_latest_telemetry(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._latest_telemetry)

    def reset_buffer(self) -> None:
        with self._lock:
            self._buffer.clear()
            self._last_ts_s = None
            self._was_closed = False
            self._closed_started_s = None
            self._prolonged_flagged_for_current = False
            self._smoothed_face_box = None

    def _smooth_face_box(self, box: List[float], alpha: float = 0.45) -> List[float]:
        if self._smoothed_face_box is None:
            self._smoothed_face_box = list(box)
            return box
        smoothed = [
            round(alpha * b + (1.0 - alpha) * p, 4) for b, p in zip(box, self._smoothed_face_box)
        ]
        self._smoothed_face_box = smoothed
        return smoothed

    # ---------------- Core Frame Processing ----------------

    def process_jpeg_base64(self, data_url_or_b64: str, phase: str = "live") -> Dict[str, Any]:
        """Decode a base64 JPEG/PNG frame from browser webcam in-memory, compute features, discard frame."""
        if cv2 is None:
            return self.step_synthetic(elapsed_work_sec=0.0, phase=phase)
        b64 = data_url_or_b64.split(",", 1)[1] if "," in data_url_or_b64 else data_url_or_b64
        raw = base64.b64decode(b64)
        arr = np.frombuffer(raw, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return self.record_observation(
                ear_left=None,
                ear_right=None,
                is_valid=False,
                facing_screen=False,
                phase=phase,
                algorithm=self.algorithm,
            )
        return self.process_bgr_frame(frame, phase=phase)

    def process_bgr_frame(self, frame_bgr: np.ndarray, phase: str = "live", timestamp_s: Optional[float] = None) -> Dict[str, Any]:
        """Extract face box, eye landmarks, EAR L/R, and facing-screen status from a BGR image."""
        if frame_bgr is None or frame_bgr.size == 0:
            return self.record_observation(
                ear_left=None, ear_right=None, is_valid=False, facing_screen=False,
                phase=phase, algorithm=self.algorithm, timestamp_s=timestamp_s
            )

        if self._face_mesh is not None:
            return self._process_with_mediapipe(frame_bgr, phase=phase, timestamp_s=timestamp_s)
        if self._face_cascade is not None and self._eye_cascade is not None:
            return self._process_with_opencv(frame_bgr, phase=phase, timestamp_s=timestamp_s)
        return self.record_observation(
            ear_left=None, ear_right=None, is_valid=False, facing_screen=False,
            phase=phase, algorithm="unavailable", timestamp_s=timestamp_s
        )

    def _process_with_mediapipe(
        self, frame_bgr: np.ndarray, phase: str, timestamp_s: Optional[float]
    ) -> Dict[str, Any]:
        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        res = self._face_mesh.process(rgb)
        if not res.multi_face_landmarks:
            return self.record_observation(
                ear_left=None, ear_right=None, is_valid=False, facing_screen=False,
                phase=phase, algorithm="mediapipe_facemesh_ear", timestamp_s=timestamp_s, overlay=None
            )
        lms = res.multi_face_landmarks[0].landmark
        xs = [lm.x for lm in lms]
        ys = [lm.y for lm in lms]
        face_box = [round(min(xs), 4), round(min(ys), 4), round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4)]

        left_pts_px = [(lms[i].x * w, lms[i].y * h) for i in MP_LEFT_EYE]
        right_pts_px = [(lms[i].x * w, lms[i].y * h) for i in MP_RIGHT_EYE]
        if self.require_both_eyes and any(euclidean_dist(eye[0], eye[3]) < 1 for eye in (left_pts_px, right_pts_px)):
            return self.record_observation(None, None, False, False, phase=phase, timestamp_s=timestamp_s)
        ear_l = compute_ear_from_6_points(left_pts_px)
        ear_r = compute_ear_from_6_points(right_pts_px)

        # Head-pose facing-screen check via horizontal nose centering relative to face bbox
        nose_x = lms[MP_NOSE_TIP].x
        face_cx = face_box[0] + face_box[2] * 0.5
        yaw_offset = abs(nose_x - face_cx) / max(face_box[2], 1e-4)
        facing_screen = yaw_offset < 0.22 and face_box[2] > 0.10

        overlay = {
            "face_box": face_box,
            "left_eye": [[round(lms[i].x, 4), round(lms[i].y, 4)] for i in MP_LEFT_EYE],
            "right_eye": [[round(lms[i].x, 4), round(lms[i].y, 4)] for i in MP_RIGHT_EYE],
            "nose": [round(lms[MP_NOSE_TIP].x, 4), round(lms[MP_NOSE_TIP].y, 4)],
            "mouth": [
                [round(lms[MP_MOUTH_LEFT].x, 4), round(lms[MP_MOUTH_LEFT].y, 4)],
                [round(lms[MP_MOUTH_RIGHT].x, 4), round(lms[MP_MOUTH_RIGHT].y, 4)],
            ],
        }
        return self.record_observation(
            ear_left=ear_l if facing_screen else None,
            ear_right=ear_r if facing_screen else None,
            is_valid=facing_screen,
            facing_screen=facing_screen,
            phase=phase,
            algorithm="mediapipe_facemesh_ear",
            timestamp_s=timestamp_s,
            overlay=overlay,
        )

    def _estimate_eye_patch_ear(self, eye_gray: np.ndarray) -> float:
        """Estimate eyelid vertical openness proxy from an eye ROI.

        Combines central iris/pupil vertical height ratio and vertical eyelid edge separation
        (Sobel dI/dy) so wide-open eyes map to ~0.27-0.36 while closed/slit eyes map below 0.20.
        """
        eh, ew = eye_gray.shape[:2]
        if eh < 8 or ew < 12:
            return 0.25

        # Focus on central eye aperture (exclude eyebrows at top and cheek at bottom)
        y0, y1 = int(eh * 0.18), int(eh * 0.86)
        x0, x1 = int(ew * 0.18), int(ew * 0.82)
        crop = eye_gray[y0:y1, x0:x1]
        if crop.shape[0] < 6 or crop.shape[1] < 6:
            return 0.25

        blur = cv2.GaussianBlur(crop, (3, 3), 0)
        ch, cw = blur.shape[:2]

        # 1. Central vertical profile around pupil/iris (central 50% of crop width)
        cx0, cx1 = int(cw * 0.25), max(int(cw * 0.75), int(cw * 0.25) + 2)
        center_band = blur[:, cx0:cx1]
        row_intensity = center_band.mean(axis=1)
        # Search for pupil/iris core inside interior rows (20%..82%) so thick eyeglass rims/eyebrows at edges don't hijack min_row
        inner_start = max(1, int(ch * 0.20))
        inner_end = min(ch - 1, max(inner_start + 2, int(ch * 0.82)))
        inner_profile = row_intensity[inner_start:inner_end]
        lo_val = float(np.min(inner_profile))
        hi_val = float(np.max(row_intensity))
        contrast = hi_val - lo_val

        # Nearly flat / featureless eyelid skin -> closed eye
        if contrast < 14.0:
            return 0.14

        # Measure contiguous vertical dark band around the interior iris core
        mid_thresh = lo_val + contrast * 0.52
        min_row = inner_start + int(np.argmin(inner_profile))
        top = min_row
        while top > 0 and row_intensity[top - 1] <= mid_thresh:
            top -= 1
        bot = min_row
        while bot < ch - 1 and row_intensity[bot + 1] <= mid_thresh:
            bot += 1
        dark_span = float(bot - top + 1)

        # 2. Vertical edge separation via |dI/dy| between upper & lower eyelid borders
        sobel_y = np.abs(cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)).mean(axis=1)
        top_half = sobel_y[: max(2, ch // 2)]
        bot_half = sobel_y[max(2, ch // 2) :]
        edge_span = float((max(2, ch // 2) + int(np.argmax(bot_half))) - int(np.argmax(top_half)))

        # Normalized vertical-to-horizontal aperture proxy calibrated to standard EAR scale
        iris_ratio = dark_span / max(float(cw), 1.0)
        edge_ratio = edge_span / max(float(cw), 1.0)
        blended = 0.60 * iris_ratio + 0.40 * edge_ratio
        # Map typical open eye (blended ~ 0.35-0.65) -> 0.27-0.37; closed slit (blended ~ 0.08-0.20) -> 0.11-0.19
        ear = 0.09 + blended * 0.46
        return float(np.clip(ear, 0.09, 0.40))

    def _process_with_opencv(
        self, frame_bgr: np.ndarray, phase: str, timestamp_s: Optional[float]
    ) -> Dict[str, Any]:
        h, w = frame_bgr.shape[:2]
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        gray_eq = cv2.equalizeHist(gray)
        min_face = max(48, int(min(h, w) * 0.15))
        faces = self._face_cascade.detectMultiScale(
            gray_eq, scaleFactor=1.12, minNeighbors=5, minSize=(min_face, min_face)
        )
        if len(faces) == 0:
            return self.record_observation(
                ear_left=None, ear_right=None, is_valid=False, facing_screen=False,
                phase=phase, algorithm="opencv_haar_eyelid_ear", timestamp_s=timestamp_s, overlay=None
            )

        # Pick largest detected face and apply mild EMA smoothing to prevent overlay jitter
        fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
        face_box = self._smooth_face_box([round(fx / w, 4), round(fy / h, 4), round(fw / w, 4), round(fh / h, 4)])

        # Upper-half face ROI for eyes
        upper_h = int(fh * 0.58)
        roi_gray = gray[fy : fy + upper_h, fx : fx + fw]
        eyes = self._eye_cascade.detectMultiScale(
            roi_gray, scaleFactor=1.08, minNeighbors=4, minSize=(max(14, fw // 9), max(12, fh // 12))
        )

        left_eyes = []
        right_eyes = []
        for ex, ey, ew, eh in eyes:
            ecx = ex + ew * 0.5
            if ecx < fw * 0.5:
                left_eyes.append((ex, ey, ew, eh))
            else:
                right_eyes.append((ex, ey, ew, eh))

        def pick_eye(cands: List[Tuple[int, int, int, int]]) -> Optional[Tuple[int, int, int, int]]:
            if not cands:
                return None
            return max(cands, key=lambda b: b[2] * b[3])

        le = pick_eye(left_eyes)
        re = pick_eye(right_eyes)

        if self.require_both_eyes and (le is None or re is None):
            return self.record_observation(None, None, False, False, phase=phase,
                                           timestamp_s=timestamp_s, overlay={"face_box": face_box})

        eye_pts_l: List[List[float]] = []
        eye_pts_r: List[List[float]] = []

        if le is not None:
            ex, ey, ew, eh = le
            ear_l = self._estimate_eye_patch_ear(roi_gray[ey : ey + eh, ex : ex + ew])
            eye_pts_l = self._eye_box_to_6_pts(fx + ex, fy + ey, ew, eh, w, h)
        else:
            # Anatomical left-eye ROI fallback (handles eyeglasses / low-contrast frames without falsely assuming closure)
            ax, ay, aw, ah = int(fw * 0.14), int(fh * 0.24), int(fw * 0.32), int(fh * 0.22)
            ear_l = self._estimate_eye_patch_ear(roi_gray[ay : ay + ah, ax : ax + aw])
            eye_pts_l = self._eye_box_to_6_pts(fx + ax, fy + ay, aw, ah, w, h)

        if re is not None:
            ex, ey, ew, eh = re
            ear_r = self._estimate_eye_patch_ear(roi_gray[ey : ey + eh, ex : ex + ew])
            eye_pts_r = self._eye_box_to_6_pts(fx + ex, fy + ey, ew, eh, w, h)
        else:
            ax, ay, aw, ah = int(fw * 0.54), int(fh * 0.24), int(fw * 0.32), int(fh * 0.22)
            ear_r = self._estimate_eye_patch_ear(roi_gray[ay : ay + ah, ax : ax + aw])
            eye_pts_r = self._eye_box_to_6_pts(fx + ax, fy + ay, aw, ah, w, h)

        overlay = {
            "face_box": face_box,
            "left_eye": eye_pts_l,
            "right_eye": eye_pts_r,
            "nose": [round((fx + fw * 0.5) / w, 4), round((fy + fh * 0.58) / h, 4)],
            "mouth": [
                [round((fx + fw * 0.36) / w, 4), round((fy + fh * 0.78) / h, 4)],
                [round((fx + fw * 0.64) / w, 4), round((fy + fh * 0.78) / h, 4)],
            ],
        }
        return self.record_observation(
            ear_left=ear_l,
            ear_right=ear_r,
            is_valid=True,
            facing_screen=True,
            phase=phase,
            algorithm="opencv_haar_eyelid_ear",
            timestamp_s=timestamp_s,
            overlay=overlay,
        )

    @staticmethod
    def _eye_box_to_6_pts(x: int, y: int, bw: int, bh: int, img_w: int, img_h: int) -> List[List[float]]:
        cx, cy = x + bw * 0.5, y + bh * 0.5
        rx, ry = bw * 0.42, bh * 0.24
        pts = [
            (cx - rx, cy),
            (cx - rx * 0.4, cy - ry),
            (cx + rx * 0.4, cy - ry),
            (cx + rx, cy),
            (cx + rx * 0.4, cy + ry),
            (cx - rx * 0.4, cy + ry),
        ]
        return [[round(px / img_w, 4), round(py / img_h, 4)] for px, py in pts]

    # ---------------- Synthetic Physiology Stream (for testing / camera-free demos) ----------------

    def step_synthetic(
        self,
        elapsed_work_sec: float = 0.0,
        phase: str = "live",
        timestamp_s: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Generate realistic eye telemetry with gradual time-on-task drift, blinks, and occasional away-from-screen."""
        now = timestamp_s if timestamp_s is not None else time.time()
        # Subtle fatigue drift over 120 minutes
        fatigue_factor = min(1.0, max(0.0, elapsed_work_sec / 7200.0))

        # Occasional brief look-away (invalid frame — MUST NOT be treated as closed eye)
        if now < self._sim_away_end_s:
            return self.record_observation(
                ear_left=None, ear_right=None, is_valid=False, facing_screen=False,
                phase=phase, algorithm="synthetic_physiology", timestamp_s=now, overlay=None
            )
        if self._sim_rng.random() < 0.008:
            self._sim_away_end_s = now + self._sim_rng.uniform(1.0, 2.5)
            return self.record_observation(
                ear_left=None, ear_right=None, is_valid=False, facing_screen=False,
                phase=phase, algorithm="synthetic_physiology", timestamp_s=now, overlay=None
            )

        # Blink scheduling (15-22 blinks/min, slightly longer closures as fatigue rises)
        if now >= self._sim_next_blink_s:
            blink_dur = self._sim_rng.uniform(0.16, 0.28 + 0.32 * fatigue_factor)
            self._sim_blink_end_s = now + blink_dur
            self._sim_next_blink_s = now + self._sim_rng.uniform(2.2, 4.4 - 0.8 * fatigue_factor)

        is_blinking = now < self._sim_blink_end_s
        if is_blinking:
            base = self.closure_threshold * self._sim_rng.uniform(0.55, 0.85)
        else:
            open_base = self.ear_baseline * (1.0 - 0.11 * fatigue_factor)
            base = open_base + self._sim_rng.gauss(0.0, 0.011)

        ear_l = float(np.clip(base + self._sim_rng.gauss(0.0, 0.004), 0.08, 0.42))
        ear_r = float(np.clip(base + self._sim_rng.gauss(0.0, 0.004), 0.08, 0.42))
        overlay = {
            "face_box": [0.34, 0.22, 0.32, 0.56],
            "left_eye": [[0.40, 0.45], [0.42, 0.435], [0.45, 0.435], [0.47, 0.45], [0.45, 0.465], [0.42, 0.465]],
            "right_eye": [[0.53, 0.45], [0.55, 0.435], [0.58, 0.435], [0.60, 0.45], [0.58, 0.465], [0.55, 0.465]],
            "nose": [0.50, 0.54],
            "mouth": [[0.44, 0.66], [0.56, 0.66]],
        }
        return self.record_observation(
            ear_left=ear_l,
            ear_right=ear_r,
            is_valid=True,
            facing_screen=True,
            phase=phase,
            algorithm="synthetic_physiology",
            timestamp_s=now,
            overlay=overlay,
        )

    # ---------------- Observation Recording & Rolling Metrics ----------------

    def record_observation(
        self,
        ear_left: Optional[float],
        ear_right: Optional[float],
        is_valid: bool,
        facing_screen: bool,
        phase: str = "live",
        algorithm: Optional[str] = None,
        timestamp_s: Optional[float] = None,
        overlay: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            now = timestamp_s if timestamp_s is not None else time.time()
            if self._last_ts_s is None:
                dt = 0.15
            else:
                raw_gap = now - self._last_ts_s
                # After camera standby/pause (>1.5s gap), reset to nominal frame interval so first frame doesn't inflate duration
                dt = 0.15 if raw_gap > 1.5 else min(1.0, max(0.01, raw_gap))
            self._last_ts_s = now

            ear_avg: Optional[float] = None
            if is_valid and ear_left is not None and ear_right is not None:
                ear_avg = round((float(ear_left) + float(ear_right)) / 2.0, 4)
                ear_left = round(float(ear_left), 4)
                ear_right = round(float(ear_right), 4)
            else:
                is_valid = False
                ear_left = None
                ear_right = None

            # Calibration update (collect open-eye samples; ignore obvious blinks < 0.16)
            cal_completed_meta = None
            cal_progress = 0.0
            if self._calibrating:
                elapsed_cal = now - self._cal_started_s
                cal_progress = min(1.0, max(0.0, elapsed_cal / self._cal_duration_s))
                if is_valid and ear_avg is not None and ear_avg >= 0.16:
                    self._cal_samples.append(ear_avg)
                if elapsed_cal >= self._cal_duration_s:
                    self._calibrating = False
                    if len(self._cal_samples) >= 5:
                        # Use 75th percentile to represent relaxed open-eye baseline (robust to blinks)
                        baseline = float(np.percentile(self._cal_samples, 75))
                        cal_completed_meta = self.set_calibration(
                            ear_baseline=baseline,
                            meta={
                                "sample_count": len(self._cal_samples),
                                "method": "3s_open_eye_p75",
                                "calibrated_at": int(now * 1000),
                            },
                        )

            # Closure, blink duration & prolonged closure (>=400ms) classification (ONLY on valid frames!)
            is_closed = bool(is_valid and ear_avg is not None and ear_avg < self.closure_threshold)
            blink_event = False
            blink_duration_ms: Optional[float] = None
            prolonged_closure_event = False
            if is_valid:
                if is_closed and not self._was_closed:
                    self._closed_started_s = now
                    self._prolonged_flagged_for_current = False
                elif is_closed and self._was_closed and self._closed_started_s is not None:
                    if not self._prolonged_flagged_for_current and (now - self._closed_started_s) >= 0.40:
                        prolonged_closure_event = True
                        self._prolonged_flagged_for_current = True
                elif not is_closed and self._was_closed:
                    closed_dur = now - (self._closed_started_s or now)
                    if 0.06 <= closed_dur <= 1.2:
                        blink_event = True
                        blink_duration_ms = round(closed_dur * 1000.0, 1)
                    if closed_dur >= 0.40 and not self._prolonged_flagged_for_current:
                        prolonged_closure_event = True
                    # If configured to exclude brief blinks (<150ms) from PERCLOS, retroactively unflag them
                    if self.exclude_short_blinks and closed_dur < 0.15:
                        cutoff = self._closed_started_s or now
                        for obs in reversed(self._buffer):
                            if obs.timestamp_s < cutoff - 0.001:
                                break
                            obs.is_closed = False
                    self._closed_started_s = None
                    self._prolonged_flagged_for_current = False
                self._was_closed = is_closed
            else:
                self._was_closed = False
                self._closed_started_s = None
                self._prolonged_flagged_for_current = False
                self._smoothed_face_box = None

            obs = FrameObservation(
                timestamp_s=now,
                dt_s=dt,
                ear_left=ear_left,
                ear_right=ear_right,
                ear_avg=ear_avg,
                is_valid=is_valid,
                is_closed=is_closed,
                facing_screen=facing_screen,
                blink_event=blink_event,
                blink_duration_ms=blink_duration_ms,
                prolonged_closure_event=prolonged_closure_event,
                phase=phase,
                algorithm=algorithm or self.algorithm,
                overlay=overlay,
            )
            self._buffer.append(obs)
            self._prune_buffer(now)

            # Rolling 60s stats (matches Slide 6 demo HUD: PERCLOS 60s + valid duration)
            roll60 = self._compute_stats_since(now - 60.0, now)
            telemetry = {
                "facing_screen": facing_screen,
                "is_valid": is_valid,
                "is_closed": is_closed,
                "blink_detected": blink_event,
                "prolonged_closure_detected": prolonged_closure_event,
                "ear_avg": ear_avg,
                "ear_left": ear_left,
                "ear_right": ear_right,
                "perclos_60s": roll60["perclos_pct"],
                "valid_sec_60s": roll60["valid_sec"],
                "valid_ratio_60s": roll60["valid_ratio"],
                "blink_rate_60s": roll60["blink_rate_per_min"],
                "mean_blink_dur_ms_60s": roll60["mean_blink_dur_ms"],
                "prolonged_closures_60s": roll60["prolonged_closure_count"],
                "ear_baseline": self.ear_baseline,
                "closure_threshold": self.closure_threshold,
                "perclos_definition": self.get_perclos_definition(),
                "calibrating": self._calibrating,
                "calibration_progress": round(cal_progress, 2),
                "calibration_completed": cal_completed_meta,
                "algorithm": obs.algorithm,
                "phase": phase,
                "overlay": overlay,
                "timestamp_ms": int(now * 1000),
            }
            self._latest_telemetry = telemetry
            return telemetry

    def _prune_buffer(self, now: float) -> None:
        cutoff = now - self.max_buffer_sec
        while self._buffer and self._buffer[0].timestamp_s < cutoff:
            self._buffer.popleft()

    def _compute_stats_since(
        self,
        start_s: float,
        end_s: float,
        phase_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        samples = [
            o
            for o in self._buffer
            if start_s <= o.timestamp_s <= end_s and (phase_filter is None or o.phase == phase_filter)
        ]
        if not samples:
            return {
                "frame_count": 0,
                "valid_frames": 0,
                "total_sec": 0.0,
                "valid_sec": 0.0,
                "closed_valid_sec": 0.0,
                "valid_ratio": 0.0,
                "ear_mean": None,
                "ear_std": None,
                "perclos_pct": None,
                "blink_count": 0,
                "blink_rate_per_min": None,
                "mean_blink_dur_ms": None,
                "prolonged_closure_count": 0,
            }

        total_sec = sum(o.dt_s for o in samples)
        valid_samples = [o for o in samples if o.is_valid and o.ear_avg is not None]
        valid_sec = sum(o.dt_s for o in valid_samples)
        closed_valid_sec = sum(o.dt_s for o in valid_samples if o.is_closed)
        blink_count = sum(1 for o in valid_samples if o.blink_event)
        blink_durs = [o.blink_duration_ms for o in valid_samples if o.blink_duration_ms is not None]
        prolonged_count = sum(1 for o in valid_samples if o.prolonged_closure_event)

        valid_ratio = round(valid_sec / total_sec, 4) if total_sec > 0 else 0.0
        if valid_samples and valid_sec > 0:
            ears = [o.ear_avg for o in valid_samples if o.ear_avg is not None]
            ear_mean = round(float(np.mean(ears)), 4)
            ear_std = round(float(np.std(ears)), 4)
            perclos_pct = round((closed_valid_sec / valid_sec) * 100.0, 2)
            blink_rate = round(blink_count / (valid_sec / 60.0), 2) if valid_sec >= 5.0 else None
            mean_blink_dur = round(float(np.mean(blink_durs)), 1) if blink_durs else None
        else:
            ear_mean = None
            ear_std = None
            perclos_pct = None
            blink_rate = None
            mean_blink_dur = None

        return {
            "frame_count": len(samples),
            "valid_frames": len(valid_samples),
            "total_sec": round(total_sec, 2),
            "valid_sec": round(valid_sec, 2),
            "closed_valid_sec": round(closed_valid_sec, 2),
            "valid_ratio": valid_ratio,
            "ear_mean": ear_mean,
            "ear_std": ear_std,
            "perclos_pct": perclos_pct,
            "blink_count": blink_count,
            "blink_rate_per_min": blink_rate,
            "mean_blink_dur_ms": mean_blink_dur,
            "prolonged_closure_count": prolonged_count,
        }

    def summarize_pre_prompt(
        self,
        prompt_ts_s: Optional[float] = None,
        primary_window_sec: float = 120.0,
        camera_enabled: bool = True,
    ) -> Dict[str, Any]:
        """Summarize aligned pre-prompt eye features at prompt time T0.

        Aligns both Questionnaire PDF (EAR 30s, PERCLOS 60s) and Pilot Study PPTX (primary 120s window).
        """
        with self._lock:
            t0 = prompt_ts_s if prompt_ts_s is not None else time.time()
            if not camera_enabled:
                return {
                    "pre_window_sec": primary_window_sec,
                    "pre_valid_ratio": None,
                    "pre_valid_sec": 0.0,
                    "pre_ear_30s_mean": None,
                    "pre_ear_120s_mean": None,
                    "pre_ear_std": None,
                    "pre_perclos_60s": None,
                    "pre_perclos_120s": None,
                    "pre_blink_rate": None,
                    "pre_mean_blink_dur_ms": None,
                    "pre_prolonged_closures": 0,
                    "pre_ear_baseline_delta": None,
                    "eye_quality_flag": "camera_off",
                    "eye_algorithm": self.algorithm,
                    "eye_perclos_definition": self.get_perclos_definition(),
                    "eye_ear_baseline": self.ear_baseline,
                    "eye_closure_threshold": self.closure_threshold,
                }

            s30 = self._compute_stats_since(t0 - min(30.0, primary_window_sec), t0)
            s60 = self._compute_stats_since(t0 - min(60.0, primary_window_sec), t0)
            s120 = self._compute_stats_since(t0 - primary_window_sec, t0)

            if s120["frame_count"] == 0:
                flag = "no_frames"
            elif s120["valid_ratio"] < 0.5 or s120["valid_sec"] < min(15.0, primary_window_sec * 0.25):
                flag = "low_valid_ratio"
            else:
                flag = "ok"

            ear_delta = (
                round(s120["ear_mean"] - self.ear_baseline, 4)
                if s120["ear_mean"] is not None
                else None
            )

            return {
                "pre_window_sec": primary_window_sec,
                "pre_valid_ratio": s120["valid_ratio"],
                "pre_valid_sec": s120["valid_sec"],
                "pre_ear_30s_mean": s30["ear_mean"],
                "pre_ear_120s_mean": s120["ear_mean"],
                "pre_ear_std": s120["ear_std"],
                "pre_perclos_60s": s60["perclos_pct"],
                "pre_perclos_120s": s120["perclos_pct"],
                "pre_blink_rate": s120["blink_rate_per_min"],
                "pre_mean_blink_dur_ms": s120["mean_blink_dur_ms"],
                "pre_prolonged_closures": s120["prolonged_closure_count"],
                "pre_ear_baseline_delta": ear_delta,
                "eye_quality_flag": flag,
                "eye_algorithm": self.algorithm,
                "eye_perclos_definition": self.get_perclos_definition(),
                "eye_ear_baseline": self.ear_baseline,
                "eye_closure_threshold": self.closure_threshold,
            }

    def summarize_answer_window(self, start_ts_s: float, end_ts_s: float) -> Dict[str, Any]:
        """Exploratory camera summary during survey response (Slide 9)."""
        with self._lock:
            stats = self._compute_stats_since(start_ts_s, end_ts_s, phase_filter="answer_exploratory")
            if stats["frame_count"] == 0:
                return {}
            return {
                "answer_valid_ratio": stats["valid_ratio"],
                "answer_ear_mean": stats["ear_mean"],
                "answer_perclos": stats["perclos_pct"],
            }
