from __future__ import annotations

import json
import math
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import cv2
import matplotlib.pyplot as plt
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision
from scipy.spatial.transform import Rotation


@dataclass
class FrameMeasurement:
    frame_number: int
    timestamp_ms: float
    pitch: Optional[float]
    yaw: Optional[float]
    roll: Optional[float]
    has_face: bool


@dataclass
class AngleSummary:
    max_abs: float = 0.0
    direction: str = "NEUTRAL"
    mean: float = 0.0
    median: float = 0.0
    p95_abs: float = 0.0
    std_dev: float = 0.0
    persistence_over_10deg: float = 0.0
    persistence_over_15deg: float = 0.0


@dataclass
class TremorAnalysisResult:
    dominant_frequency_hz: float = 0.0
    band_power: float = 0.0
    peak_amplitude: float = 0.0
    rms_amplitude: float = 0.0
    band_power_ratio: float = 0.0
    peak_prominence_ratio: float = 0.0
    presence_fraction: float = 0.0
    is_tremor_present: bool = False


@dataclass
class MultiAxisTremorResult:
    dominant_axis: str = "none"
    dominant_frequency_hz: float = 0.0
    band_power: float = 0.0
    peak_amplitude: float = 0.0
    rms_amplitude: float = 0.0
    band_power_ratio: float = 0.0
    peak_prominence_ratio: float = 0.0
    presence_fraction: float = 0.0
    is_tremor_present: bool = False
    per_axis: dict[str, TremorAnalysisResult] = field(default_factory=dict)


@dataclass
class AnalysisSummary:
    frames_processed: int
    frames_with_face: int
    face_detection_rate: float
    duration_seconds: float
    fps: float
    pitch: AngleSummary
    yaw: AngleSummary
    roll: AngleSummary
    calibration_frames: int
    tsui: dict[str, Any] = field(default_factory=dict)
    tremor: MultiAxisTremorResult = field(default_factory=MultiAxisTremorResult)


@dataclass
class VideoAnalysisResult:
    summary: AnalysisSummary
    frame_measurements: list[FrameMeasurement] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


class ExponentialAverageFilter:
    def __init__(self, array_size: int) -> None:
        self.array_size = array_size
        self.last_value = np.zeros(array_size, dtype=np.float32)

    def filter(self, values: np.ndarray) -> np.ndarray:
        values = np.asarray(values, dtype=np.float32)
        if len(values) != self.array_size:
            return values

        output = np.zeros_like(values)
        for index in range(self.array_size):
            output[index] = 0.8 * values[index] + 0.2 * self.last_value[index]
            self.last_value[index] = values[index]
        return output


class HeadPoseAnalyzer:
    FACE_LANDMARKER_MODEL_URL = (
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
        "face_landmarker/float16/1/face_landmarker.task"
    )
    FACE_LANDMARKER_MODEL_NAME = "face_landmarker.task"

    THREE_D_CONTOUR = np.array(
        [
            [0.45517698, -0.30089578, 0.76442945],
            [0.44899884, -0.16699584, 0.765143],
            [0.43743154, -0.02265548, 0.73926717],
            [0.41503343, 0.08894145, 0.74794745],
            [0.38912359, 0.23238003, 0.70478839],
            [0.3346301, 0.36126539, 0.61558759],
            [0.2637251, 0.46000972, 0.49147922],
            [0.16241622, 0.55803716, 0.33944517],
            [0.0, 0.621079, 0.28729478],
            [-0.16241622, 0.55803716, 0.33944517],
            [-0.2637251, 0.46000972, 0.49147922],
            [-0.3346301, 0.36126539, 0.61558759],
            [-0.38912359, 0.23238003, 0.70478839],
            [-0.41503343, 0.08894145, 0.74794745],
            [-0.43743154, -0.02265548, 0.73926717],
            [-0.44899884, -0.16699584, 0.765143],
            [0.0, -0.2933326, 0.1375821],
            [0.0, -0.1948287, 0.06915811],
            [0.0, -0.10384402, 0.00915182],
            [0.0, 0.0, 0.0],
            [0.08062635, 0.04127607, 0.13416104],
            [0.04643935, 0.05767522, 0.10299063],
            [0.0, 0.06875312, 0.09054535],
            [-0.04643935, 0.05767522, 0.10299063],
            [-0.08062635, 0.04127607, 0.13416104],
            [0.31590518, -0.2983375, 0.2851074],
            [0.13122973, -0.28444737, 0.23423915],
            [-0.13122973, -0.28444737, 0.23423915],
            [-0.31590518, -0.2983375, 0.2851074],
        ],
        dtype=np.float64,
    )

    SELECTED_LANDMARKS = [
        10, 152, 175, 136, 172, 58, 132, 21, 9, 251, 397, 365, 377, 400, 394,
        17, 2, 6, 4, 1, 19, 20, 164, 235, 238, 361, 340, 346, 454,
    ]

    def __init__(
        self,
        video_source: Any = None,
        calibration_frames: int = 30,
        pitch_gain: float = 1.5,
        yaw_gain: float = 1.0,
        roll_gain: float = 1.0,
        fov: float = 56.0,
    ) -> None:
        self.video_source = video_source
        self.is_video_file = video_source not in (None, 0)
        self.calibration_frames = calibration_frames
        self.pitch_gain = pitch_gain
        self.yaw_gain = yaw_gain
        self.roll_gain = roll_gain
        self.fov = fov
        self._validate_landmark_correspondence()

        self.face_landmarker_model_path = self.ensure_face_landmarker_model()
        self.face_landmarker = self.build_face_landmarker(self.face_landmarker_model_path)

        self.cap = self._create_capture(video_source)
        if not self.cap.isOpened():
            raise RuntimeError(f"Cannot open video source: {video_source!r}")

        self.video_fps = self.cap.get(cv2.CAP_PROP_FPS) if self.is_video_file else 30.0
        if self.video_fps <= 0:
            self.video_fps = 30.0

        self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT)) if self.is_video_file else 0
        self.original_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.original_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.video_duration = self.total_frames / self.video_fps if self.total_frames else 0.0
        self.width, self.height = self._calculate_processing_resolution(
            self.original_width,
            self.original_height,
        )

        self.frame_interval_ms = 1000.0 / self.video_fps
        self.frame_timestamp_ms = 0.0
        self.head3d_scale = np.eye(3, dtype=np.float64)
        self.prior_pitch = -1.57
        self.prior_yaw = -1.57
        self.prior_distance = -2.0
        self.camera_matrix = self._create_camera_matrix()
        self.camera_distortion = np.array([0, 0, 0, 0], dtype=np.float64)
        self.scaled_contour = (self.head3d_scale @ self.THREE_D_CONTOUR.T).T
        self.ea_filter = ExponentialAverageFilter(len(self.SELECTED_LANDMARKS) * 2)

        self.calibration_count = 0
        self.calibration_sum = np.zeros(3)
        self.is_calibrated = False
        self.neutral_pose = np.zeros(3)

    @classmethod
    def _validate_landmark_correspondence(cls) -> None:
        if len(cls.SELECTED_LANDMARKS) != len(set(cls.SELECTED_LANDMARKS)):
            seen = set()
            duplicates = []
            for landmark_index in cls.SELECTED_LANDMARKS:
                if landmark_index in seen and landmark_index not in duplicates:
                    duplicates.append(landmark_index)
                seen.add(landmark_index)
            raise ValueError(f"SELECTED_LANDMARKS contains duplicate indices: {duplicates}")

        if len(cls.SELECTED_LANDMARKS) != len(cls.THREE_D_CONTOUR):
            raise ValueError(
                "2D/3D landmark correspondence mismatch: "
                f"{len(cls.SELECTED_LANDMARKS)} selected landmarks vs {len(cls.THREE_D_CONTOUR)} 3D points"
            )

    def close(self) -> None:
        if getattr(self, "face_landmarker", None) is not None:
            self.face_landmarker.close()
        if getattr(self, "cap", None) is not None:
            self.cap.release()

    def ensure_face_landmarker_model(self) -> str:
        models_dir = Path(__file__).resolve().parent / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        model_path = models_dir / self.FACE_LANDMARKER_MODEL_NAME
        if not model_path.exists():
            urllib.request.urlretrieve(self.FACE_LANDMARKER_MODEL_URL, model_path)
        return str(model_path)

    def build_face_landmarker(self, model_path: str) -> mp_vision.FaceLandmarker:
        base_options = mp_python.BaseOptions(model_asset_path=model_path)
        options = mp_vision.FaceLandmarkerOptions(
            base_options=base_options,
            running_mode=mp_vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=0.8,
            min_face_presence_confidence=0.7,
            min_tracking_confidence=0.7,
            output_face_blendshapes=False,
            output_facial_transformation_matrixes=False,
        )
        return mp_vision.FaceLandmarker.create_from_options(options)

    def _create_capture(self, video_source: Any) -> cv2.VideoCapture:
        if self.is_video_file:
            return cv2.VideoCapture(str(video_source))
        return cv2.VideoCapture(0)

    def _calculate_processing_resolution(self, width: int, height: int) -> tuple[int, int]:
        total_pixels = width * height
        max_pixels = 8_000_000
        if total_pixels <= max_pixels:
            return width, height

        scale = math.sqrt(max_pixels / total_pixels)
        resized_width = int(width * scale)
        resized_height = int(height * scale)
        if resized_width % 2:
            resized_width += 1
        if resized_height % 2:
            resized_height += 1
        return resized_width, resized_height

    def _create_camera_matrix(self) -> np.ndarray:
        diag_fov = self.fov * (math.pi / 180.0)
        diagonal = math.sqrt(float(self.width * self.width + self.height * self.height))
        focal_width = self.width
        focal_height = self.height
        if self.fov != 0.0:
            fov_w = diag_fov * self.width / diagonal
            fov_h = diag_fov * self.height / diagonal
            focal_width = 0.5 * self.width / math.tan(0.5 * fov_w)
            focal_height = 0.5 * self.height / math.tan(0.5 * fov_h)

        return np.array(
            [
                [focal_width, 0, self.width / 2],
                [0, focal_height, self.height / 2],
                [0, 0, 1],
            ],
            dtype=np.float64,
        )

    def _extract_solver_landmarks(self, landmarks: list[Any]) -> np.ndarray:
        image_points = []
        for landmark_index in self.SELECTED_LANDMARKS:
            landmark = landmarks[landmark_index]
            image_points.append([landmark.x * self.width, landmark.y * self.height])
        return np.array(image_points, dtype=np.float64)

    def _solve_pnp_pose(self, image_points: np.ndarray) -> tuple[Optional[np.ndarray], Optional[np.ndarray], bool]:
        try:
            rvec = np.array([self.prior_pitch, self.prior_yaw, -1.57], dtype=np.float64)
            tvec = np.array([0, 0, self.prior_distance], dtype=np.float64)
            success, rotation_vector, translation_vector = cv2.solvePnP(
                self.scaled_contour, # 3D points from the reference head model
                image_points, # 2D facial landmark coordinates detected by MediaPipe
                self.camera_matrix, # camera parameters
                self.camera_distortion, # camera distortion coefficients
                rvec, # initial rotation estimate
                tvec, # initial translation estimate
                useExtrinsicGuess=True, # use initial estimates to improve convergence
                flags=cv2.SOLVEPNP_ITERATIVE,
            )
            if success:
                return rotation_vector, translation_vector, True
        except cv2.error:
            pass
        return None, None, False

    def _get_euler_angles(self, rotation_vector: np.ndarray, translation_vector: np.ndarray) -> tuple[float, float, float]:
        rotation_matrix = cv2.Rodrigues(rotation_vector)[0]
        concatenated = np.hstack([rotation_matrix, translation_vector.reshape(3, 1)])
        _, _, _, _, _, _, euler_angles = cv2.decomposeProjectionMatrix(concatenated)
        pitch = float(euler_angles[0, 0])
        yaw = float(euler_angles[1, 0])
        roll = float(euler_angles[2, 0])
        return pitch, yaw, roll

    def _correct_rotation(
        self,
        pitch: float,
        yaw: float,
        roll: float,
        translation_vector: np.ndarray,
    ) -> tuple[float, float, float]:
        distance = abs(float(translation_vector[2]))
        lateral_offset = float(translation_vector[1])
        vertical_offset = float(translation_vector[0])

        correction_yaw = 90.0 - math.atan2(distance, abs(lateral_offset)) * (180.0 / math.pi)
        correction_pitch = 90.0 - math.atan2(distance, abs(vertical_offset)) * (180.0 / math.pi)

        if lateral_offset < 0:
            correction_yaw *= -1
        if vertical_offset < 0:
            correction_pitch *= -1

        return pitch + correction_pitch, yaw + correction_yaw, roll

    def _apply_angle_gains(self, pitch: float, yaw: float, roll: float) -> tuple[float, float, float]:
        return pitch * self.pitch_gain, yaw * self.yaw_gain, roll * self.roll_gain

    def _update_calibration(self, pose: tuple[float, float, float]) -> bool:
        if self.calibration_frames <= 0:
            self.neutral_pose = np.zeros(3)
            self.is_calibrated = True
            return True

        if self.calibration_count < self.calibration_frames:
            self.calibration_count += 1
            self.calibration_sum += np.array(pose)
            return False

        if not self.is_calibrated:
            self.neutral_pose = self.calibration_sum / self.calibration_frames
            self.is_calibrated = True
        return True

    def _tsui_direction(self, axis: str, value: float) -> str:
        if axis == "pitch":
            if value < 0:
                return "FORWARD"
            if value > 0:
                return "BACK"
            return "NEUTRAL"
        if axis == "yaw":
            if value > 0:
                return "LEFT"
            if value < 0:
                return "RIGHT"
            return "NEUTRAL"
        if value < 0:
            return "RIGHT"
        if value > 0:
            return "LEFT"
        return "NEUTRAL"

    def _pick_extreme_with_direction(self, values: np.ndarray, axis: str) -> tuple[float, str]:
        if values.size == 0:
            return 0.0, "NEUTRAL"
        index = int(np.argmax(np.abs(values)))
        value = float(values[index])
        return abs(value), self._tsui_direction(axis, value)

    def _compute_angle_summary(self, values: list[float], axis: str) -> AngleSummary:
        if not values:
            return AngleSummary()
        array = np.asarray(values, dtype=np.float64)
        max_abs, direction = self._pick_extreme_with_direction(array, axis)
        abs_array = np.abs(array)
        return AngleSummary(
            max_abs=round(max_abs, 3),
            direction=direction,
            mean=round(float(np.mean(array)), 3),
            median=round(float(np.median(array)), 3),
            p95_abs=round(float(np.percentile(abs_array, 95)), 3),
            std_dev=round(float(np.std(array)), 3),
            persistence_over_10deg=round(float(np.mean(abs_array >= 10.0)), 4),
            persistence_over_15deg=round(float(np.mean(abs_array >= 15.0)), 4),
        )

    @staticmethod
    def _tsui_amplitude_score(angle_degrees: float) -> int:
        if angle_degrees <= 0.0: 
            return 0                # Absent
        if angle_degrees < 15.0:
            return 1                
        if angle_degrees <= 30.0:
            return 2
        return 3

    @staticmethod
    def _tsui_duration_b_from_persistence(has_sustained_abnormality: bool, persistence: float) -> int:
        # PDF: B = 1 intermittent, 2 constant.
        # Return 0 only when there is no sustained abnormal posture at all (A == 0).
        if not has_sustained_abnormality:
            return 0
        if persistence >= 0.75:
            return 2
        return 1

    @staticmethod
    def _tsui_tremor_severity_from_peak(peak_amplitude: float) -> int:
        # Proxy: normalized FFT peak amplitude in degrees. Severity 1 = mild, 2 = severe.
        if peak_amplitude <= 0.0:
            return 0
        if peak_amplitude < 2.5:
            return 1
        return 2

    @staticmethod
    def _tsui_tremor_duration_from_fraction(tremor_fraction: float) -> int:
        # PDF: Duration 1 = constant, 2 = continuous.
        # Proxy from video time-series: 0 absent, 1 present but not continuous, 2 highly persistent.
        if tremor_fraction <= 0.0:
            return 0
        if tremor_fraction >= 0.75:
            return 2
        return 1

    def _estimate_tsui_MTS_CD(
        self,
        pitch_values: list[float],
        yaw_values: list[float],
        roll_values: list[float],
        pitch_summary: AngleSummary,
        yaw_summary: AngleSummary,
        roll_summary: AngleSummary,
        tremor: MultiAxisTremorResult,
    ) -> dict[str, Any]:
        pitch_array = np.asarray(pitch_values, dtype=np.float64) if pitch_values else np.asarray([], dtype=np.float64)
        yaw_array = np.asarray(yaw_values, dtype=np.float64) if yaw_values else np.asarray([], dtype=np.float64)
        roll_array = np.asarray(roll_values, dtype=np.float64) if roll_values else np.asarray([], dtype=np.float64)

        rotation_amplitude_deg = float(yaw_summary.p95_abs)
        tilt_amplitude_deg = float(roll_summary.p95_abs)

        antecollis_amplitude_deg = (
            float(np.percentile(np.abs(pitch_array[pitch_array < 0]), 95))
            if np.any(pitch_array < 0) else 0.0
        )
        retrocollis_amplitude_deg = (
            float(np.percentile(pitch_array[pitch_array > 0], 95))
            if np.any(pitch_array > 0) else 0.0
        )
        ant_retro_amplitude_deg = max(antecollis_amplitude_deg, retrocollis_amplitude_deg)
        ant_retro_direction = (
            "ANTEROCOLLIS" if antecollis_amplitude_deg >= retrocollis_amplitude_deg else "RETROCOLLIS"
        ) if ant_retro_amplitude_deg > 0 else "ABSENT"

        a_rotation = self._tsui_amplitude_score(rotation_amplitude_deg)
        a_tilt = self._tsui_amplitude_score(tilt_amplitude_deg)
        a_ant_retro = self._tsui_amplitude_score(ant_retro_amplitude_deg)
        a_total = a_rotation + a_tilt + a_ant_retro

        dominant_sustained_persistence = max(
            yaw_summary.persistence_over_10deg,
            roll_summary.persistence_over_10deg,
            float(np.mean(np.abs(pitch_array) >= 10.0)) if pitch_array.size else 0.0,
        )
        b_duration = self._tsui_duration_b_from_persistence(
            has_sustained_abnormality=(a_total > 0),
            persistence=dominant_sustained_persistence,
        )

        c_shoulder_elevation = 0

        dominant_axis = tremor.dominant_axis if tremor.dominant_axis in {"yaw", "pitch", "roll"} else "none"
        tremor_fraction = float(tremor.presence_fraction)

        if tremor.is_tremor_present:
            d_severity = self._tsui_tremor_severity_from_peak(tremor.peak_amplitude)
            d_duration = self._tsui_tremor_duration_from_fraction(tremor_fraction)
            d_total = d_severity * d_duration if d_severity > 0 and d_duration > 0 else 0
        else:
            d_severity = 0
            d_duration = 0
            d_total = 0

        total_score = (a_total * b_duration) + c_shoulder_elevation + d_total

        return {
            "definition": "Modified Tsui Scale proxy from video-derived head pose",
            "note": (
                "Proxy computed from head-pose video. Shoulder elevation is not available in the current "
                "pipeline and is fixed to 0."
            ),
            "A_name": "Amplitude of sustained movements",
            "A_rotation_name": "Rotation",
            "A_rotation_angle_deg": round(rotation_amplitude_deg, 3),
            "A_rotation_score": a_rotation,
            "A_rotation_direction": yaw_summary.direction,
            "A_tilt_name": "Tilt",
            "A_tilt_angle_deg": round(tilt_amplitude_deg, 3),
            "A_tilt_score": a_tilt,
            "A_tilt_direction": roll_summary.direction,
            "A_ant_retro_name": "Ant/Retro",
            "A_antecollis_angle_deg": round(antecollis_amplitude_deg, 3),
            "A_retrocollis_angle_deg": round(retrocollis_amplitude_deg, 3),
            "A_ant_retro_angle_deg": round(ant_retro_amplitude_deg, 3),
            "A_ant_retro_direction": ant_retro_direction,
            "A_ant_retro_score": a_ant_retro,
            "A_total_name": "A = Rotation + Tilt + Ant/Retro",
            "A_total": a_total,
            "B_name": "Duration of sustained movements",
            "B_persistence_over_10deg": round(dominant_sustained_persistence, 4),
            "B_score": b_duration,
            "B_label": "ABSENT" if b_duration == 0 else "INTERMITTENT" if b_duration == 1 else "CONSTANT",
            "C_name": "Shoulder elevation",
            "C_score": c_shoulder_elevation,
            "C_note": "Not available in current head-only pipeline; set to 0.",
            "D_name": "Tremor = Severity x Duration",
            "D_dominant_axis": dominant_axis,
            "D_peak_amplitude": round(float(tremor.peak_amplitude), 6),
            "D_peak_amplitude_deg": round(float(tremor.peak_amplitude), 6),
            "D_rms_amplitude_deg": round(float(tremor.rms_amplitude), 6),
            "D_band_power_ratio": round(float(tremor.band_power_ratio), 6),
            "D_peak_prominence_ratio": round(float(tremor.peak_prominence_ratio), 6),
            "D_presence_fraction": round(tremor_fraction, 4),
            "D_severity_score": d_severity,
            "D_duration_score": d_duration,
            "D_total": d_total,
            "total_name": "[(A) x (B)] + (C) + (D)",
            "totalProxy": total_score,
        }


    def _analyze_tremor_fft(
        self,
        angle_series: list[float],
        low_hz: float = 3.0,
        high_hz: float = 7.0,
        min_peak_amplitude: float = 0.015,
        min_rms_amplitude: float = 0.03,
        min_duration_seconds: float = 2.0,
        min_band_power_ratio: float = 0.08,
        min_peak_prominence_ratio: float = 1.3,
        strong_band_power_ratio: float = 0.40,
        strong_peak_prominence_ratio: float = 2.0,
        strong_min_peak_amplitude: float = 0.01,
        strong_min_rms_amplitude: float = 0.02,
        presence_threshold_deg: float = 0.15,
    ) -> TremorAnalysisResult:
        if self.video_fps <= 0 or self.video_fps / 2.0 < low_hz:
            return TremorAnalysisResult()

        signal = np.asarray(angle_series, dtype=np.float64)
        min_samples = max(
            int(math.ceil(self.video_fps * min_duration_seconds)),
            int(math.ceil(self.video_fps * 3.0 / low_hz)),
        )
        if len(signal) < min_samples or np.allclose(signal, signal[0]):
            return TremorAnalysisResult()

        sample_index = np.arange(len(signal), dtype=np.float64)
        slope, intercept = np.polyfit(sample_index, signal, 1)
        detrended_signal = signal - (slope * sample_index + intercept)
        if np.allclose(detrended_signal, detrended_signal[0]):
            return TremorAnalysisResult()

        window = np.hanning(len(detrended_signal))
        if np.sum(window) <= 0.0:
            return TremorAnalysisResult()

        windowed_signal = detrended_signal * window
        fft_values = np.fft.rfft(windowed_signal)
        freqs = np.fft.rfftfreq(len(detrended_signal), d=1.0 / self.video_fps)
        amplitude_spectrum = (2.0 * np.abs(fft_values)) / np.sum(window)
        band_mask = (freqs >= low_hz) & (freqs <= high_hz)

        if not np.any(band_mask):
            return TremorAnalysisResult()

        band_freqs = freqs[band_mask]
        band_amplitude = amplitude_spectrum[band_mask]
        peak_index = int(np.argmax(band_amplitude))

        dominant_frequency = float(band_freqs[peak_index])
        peak_amplitude = float(band_amplitude[peak_index])
        mean_band_amplitude = float(np.mean(band_amplitude))
        peak_prominence_ratio = (
            peak_amplitude / mean_band_amplitude
            if mean_band_amplitude > 0.0 else 0.0
        )

        raw_fft_values = np.fft.rfft(detrended_signal)
        raw_power = np.abs(raw_fft_values) ** 2
        non_dc_mask = freqs > 1.0
        total_power = float(np.sum(raw_power[non_dc_mask]))
        band_power = float(np.sum(raw_power[band_mask]))
        band_power_ratio = band_power / total_power if total_power > 0.0 else 0.0

        bandpass_fft_values = np.zeros_like(raw_fft_values)
        bandpass_fft_values[band_mask] = raw_fft_values[band_mask]
        bandpassed_signal = np.fft.irfft(bandpass_fft_values, n=len(detrended_signal))
        rms_amplitude = float(np.sqrt(np.mean(bandpassed_signal ** 2)))
        presence_fraction = float(np.mean(np.abs(bandpassed_signal) >= presence_threshold_deg))

        rhythmicity_evidence = (
            band_power_ratio >= min_band_power_ratio
            and peak_prominence_ratio >= min_peak_prominence_ratio
        )
        amplitude_evidence = (
            peak_amplitude >= min_peak_amplitude
            or rms_amplitude >= min_rms_amplitude
        )
        strong_spectral_evidence = (
            band_power_ratio >= strong_band_power_ratio
            and peak_prominence_ratio >= strong_peak_prominence_ratio
        )
        strong_amplitude_evidence = (
            peak_amplitude >= strong_min_peak_amplitude
            or rms_amplitude >= strong_min_rms_amplitude
        )
        
        is_tremor_present = rhythmicity_evidence and (
            amplitude_evidence or (strong_spectral_evidence and strong_amplitude_evidence)
        )

        return TremorAnalysisResult(
            dominant_frequency_hz=round(dominant_frequency, 3),
            band_power=round(band_power, 6),
            peak_amplitude=round(peak_amplitude, 6),
            rms_amplitude=round(rms_amplitude, 6),
            band_power_ratio=round(band_power_ratio, 6),
            peak_prominence_ratio=round(peak_prominence_ratio, 6),
            presence_fraction=round(presence_fraction, 4),
            is_tremor_present=is_tremor_present,
        )

    def _analyze_multi_axis_tremor(
        self,
        yaw_values: list[float],
        pitch_values: list[float],
        roll_values: list[float],
    ) -> MultiAxisTremorResult:
        per_axis = {
            "yaw": self._analyze_tremor_fft(yaw_values),
            "pitch": self._analyze_tremor_fft(pitch_values),
            "roll": self._analyze_tremor_fft(roll_values),
        }
        dominant_axis = max(per_axis, key=lambda axis: per_axis[axis].band_power_ratio)
        dominant = per_axis[dominant_axis]

        return MultiAxisTremorResult(
            dominant_axis=dominant_axis,
            dominant_frequency_hz=dominant.dominant_frequency_hz,
            band_power=dominant.band_power,
            peak_amplitude=dominant.peak_amplitude,
            rms_amplitude=dominant.rms_amplitude,
            band_power_ratio=dominant.band_power_ratio,
            peak_prominence_ratio=dominant.peak_prominence_ratio,
            presence_fraction=dominant.presence_fraction,
            is_tremor_present=dominant.is_tremor_present,
            per_axis=per_axis,
        )


    def analyze_video(self, include_frame_measurements: bool = False) -> VideoAnalysisResult:
        frame_measurements: list[FrameMeasurement] = []
        pitch_values: list[float] = []
        yaw_values: list[float] = []
        roll_values: list[float] = []
        frames_processed = 0
        frames_with_face = 0

        while self.cap.isOpened():
            success, frame = self.cap.read()
            if not success:
                break

            frames_processed += 1
            if frame.shape[1] != self.width or frame.shape[0] != self.height:
                frame = cv2.resize(frame, (self.width, self.height), interpolation=cv2.INTER_LANCZOS4)

            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
            timestamp_ms = int(self.frame_timestamp_ms)
            self.frame_timestamp_ms += self.frame_interval_ms

            try:
                results = self.face_landmarker.detect_for_video(mp_image, timestamp_ms)
            except RuntimeError:
                continue

            measurement = FrameMeasurement(
                frame_number=frames_processed,
                timestamp_ms=timestamp_ms,
                pitch=None,
                yaw=None,
                roll=None,
                has_face=False,
            )

            if results and len(results.face_landmarks) > 0:
                landmarks = results.face_landmarks[0]
                image_points = self._extract_solver_landmarks(landmarks)
                filtered_points = self.ea_filter.filter(image_points.flatten()).reshape(-1, 2)
                rotation_vector, translation_vector, pnp_success = self._solve_pnp_pose(filtered_points)

                if pnp_success and rotation_vector is not None and translation_vector is not None:
                    pitch, yaw, roll = self._get_euler_angles(rotation_vector, translation_vector)
                    pitch, yaw, roll = self._correct_rotation(
                        pitch,
                        yaw,
                        roll,
                        translation_vector.flatten() * 10.0,
                    )
                    pitch, yaw, roll = self._apply_angle_gains(pitch, yaw, roll)

                    if self._update_calibration((pitch, yaw, roll)):
                        pitch -= self.neutral_pose[0]
                        yaw -= self.neutral_pose[1]
                        roll -= self.neutral_pose[2]
                        frames_with_face += 1
                        measurement.pitch = round(float(pitch), 3)
                        measurement.yaw = round(float(yaw), 3)
                        measurement.roll = round(float(roll), 3)
                        measurement.has_face = True
                        pitch_values.append(float(pitch))
                        yaw_values.append(float(yaw))
                        roll_values.append(float(roll))

            if include_frame_measurements and self.is_calibrated:
                frame_measurements.append(measurement)

        duration_seconds = frames_processed / self.video_fps if self.video_fps > 0 else 0.0
        face_detection_rate = frames_with_face / max(frames_processed, 1)
        pitch_summary = self._compute_angle_summary(pitch_values, "pitch")
        yaw_summary = self._compute_angle_summary(yaw_values, "yaw")
        roll_summary = self._compute_angle_summary(roll_values, "roll")
        tremor = self._analyze_multi_axis_tremor(yaw_values, pitch_values, roll_values)
        tsui = self._estimate_tsui_MTS_CD(
            pitch_values=pitch_values,
            yaw_values=yaw_values,
            roll_values=roll_values,
            pitch_summary=pitch_summary,
            yaw_summary=yaw_summary,
            roll_summary=roll_summary,
            tremor=tremor,
        )

        summary = AnalysisSummary(
            frames_processed=frames_processed,
            frames_with_face=frames_with_face,
            face_detection_rate=round(face_detection_rate, 4),
            duration_seconds=round(duration_seconds, 3),
            fps=round(self.video_fps, 3),
            pitch=pitch_summary,
            yaw=yaw_summary,
            roll=roll_summary,
            calibration_frames=self.calibration_frames,
            tsui=tsui,
            tremor=tremor,
        )
        return VideoAnalysisResult(summary=summary, frame_measurements=frame_measurements)

    def export_result_to_txt(self, result: VideoAnalysisResult, output_folder: str = "./results", output_path: Optional[str] = None) -> str:
        output_folder_path = Path("results")
        output_folder_path.mkdir(parents=True, exist_ok=True)

        if output_path is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            source_name = "video" if self.is_video_file else "camera"
            output_path = f"{output_folder}/head_tracking_data_{source_name}_{timestamp}.txt"

        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write("HEAD TRACKING DATA - MEDICAL ANALYSIS\n")
            handle.write("=" * 50 + "\n")
            handle.write(f"Export Date: {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            handle.write(f"Source: {'Video File' if self.is_video_file else 'Camera'}\n")
            handle.write(f"Frames Processed: {result.summary.frames_processed}\n")
            handle.write(f"Frames With Face: {result.summary.frames_with_face}\n")
            handle.write(f"Face Detection Rate: {result.summary.face_detection_rate:.2%}\n")
            handle.write(f"Pitch P95: {result.summary.pitch.p95_abs:.3f}\n")
            handle.write(f"Yaw P95: {result.summary.yaw.p95_abs:.3f}\n")
            handle.write(f"Roll P95: {result.summary.roll.p95_abs:.3f}\n")
            handle.write(f"Modified Tsui proxy: {json.dumps(result.summary.tsui, ensure_ascii=False)}\n")
            handle.write(f"Tremor Analysis: {json.dumps(asdict(result.summary.tremor))}\n")
            handle.write("\nFRAME DATA\n")
            handle.write("=" * 50 + "\n")
            for item in result.frame_measurements:
                if item.has_face:
                    pitch_direction = self._tsui_direction("pitch", item.pitch)
                    yaw_direction = self._tsui_direction("yaw", item.yaw)
                    roll_direction = self._tsui_direction("roll", item.roll)
                    handle.write(
                        f"Frame {item.frame_number} | "
                        f"pitch={item.pitch:.3f}° ({pitch_direction}) | "
                        f"yaw={item.yaw:.3f}° ({yaw_direction}) | "
                        f"roll={item.roll:.3f}° ({roll_direction})\n"
                    )
                else:
                    handle.write(f"Frame {item.frame_number} | NO_FACE_DETECTED\n")
        return output_path

    def run_interactive(self, export_txt: bool = True, export_md_summary = True) -> VideoAnalysisResult:
        result = self.analyze_video(include_frame_measurements=True)
        print("Head pose analysis completed")
        print(json.dumps(asdict(result.summary), indent=2, ensure_ascii=False))
        if export_txt:
            output_path = self.export_result_to_txt(result)
            print(f"Exported analysis to {output_path}")

            if export_md_summary:
                summary_filename = output_path.replace(".txt", ".md");
                with open(summary_filename, 'w') as f:
                    print("Head pose analysis completed", file=f)
                    print(json.dumps(asdict(result.summary), indent=2, ensure_ascii=False), file=f)

        self._show_analysis(result)
        return result

    def _show_analysis(self, result: VideoAnalysisResult) -> None:
        if not result.frame_measurements:
            return

        roll_values = [m.roll for m in result.frame_measurements if m.has_face and m.roll is not None]
        pitch_values = [m.pitch for m in result.frame_measurements if m.has_face and m.pitch is not None]
        if not roll_values or not pitch_values:
            return

        figure, axis = plt.subplots(figsize=(12, 12), subplot_kw=dict(projection="polar"))
        for roll, pitch in zip(roll_values, pitch_values):
            radius = math.sqrt(roll ** 2 + pitch ** 2)
            theta = math.atan2(pitch, roll)
            theta = (theta + 2 * math.pi) % (2 * math.pi)
            if abs(roll) > abs(pitch):
                color = "red" if roll > 0 else "blue"
            else:
                color = "green" if pitch < 0 else "orange"
            axis.scatter(theta, radius, c=color, alpha=0.6, s=25)

        axis.set_ylim(0, 120)
        axis.set_theta_zero_location("E")
        axis.set_theta_direction(1)
        axis.set_title("Head Movement Analysis", fontsize=14, fontweight="bold", pad=30)
        axis.grid(True, alpha=0.3)
        axis.set_rgrids([20, 40, 60, 80, 100, 120], angle=0, fontsize=11)
        plt.tight_layout()
        plt.show()


def analyze_video_file(
    video_path: str,
    include_frame_measurements: bool = False,
    calibration_frames: int = 30,
) -> VideoAnalysisResult:
    analyzer = HeadPoseAnalyzer(video_source=video_path, calibration_frames=calibration_frames)
    try:
        return analyzer.analyze_video(include_frame_measurements=include_frame_measurements)
    finally:
        analyzer.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Head pose analyzer for cervical dystonia videos")
    parser.add_argument("--video", type=str, help="Path to the video file")
    parser.add_argument(
        "--export-frames",
        action="store_true",
        help="Include per-frame measurements in the exported result",
    )
    parser.add_argument(
        "--calibration-frames",
        type=int,
        default=30,
        help="Number of frames used to estimate the neutral pose",
    )
    args = parser.parse_args()

    source = args.video if args.video else 0
    analyzer = HeadPoseAnalyzer(video_source=source, calibration_frames=args.calibration_frames)
    try:
        result = analyzer.run_interactive(export_txt=True)
        if args.export_frames:
            print(result.to_json())
    finally:
        analyzer.close()
