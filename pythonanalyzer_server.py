from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional

from flask import Flask
from flask_sock import Sock

from pythonanalyzer_logic import analyze_video_file


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)
sock = Sock(app)


class UploadSession:
    def __init__(self, video_id: str, temp_file_path: str) -> None:
        self.video_id = video_id
        self.temp_file_path = temp_file_path
        self.bytes_received = 0


class UploadSessionManager:
    def __init__(self) -> None:
        self._current_session: Optional[UploadSession] = None
        self._current_handle = None

    def start(self, video_id: str) -> UploadSession:
        self.cleanup()
        temp_file = NamedTemporaryFile(prefix=f"video_{video_id}_", suffix=".bin", delete=False)
        self._current_handle = temp_file
        self._current_session = UploadSession(video_id=video_id, temp_file_path=temp_file.name)
        logger.info("Started upload session for video_id=%s", video_id)
        return self._current_session

    def append_chunk(self, chunk: bytes) -> None:
        if self._current_session is None or self._current_handle is None:
            raise RuntimeError("Received binary chunk without an active upload session")
        self._current_handle.write(chunk)
        self._current_handle.flush()
        self._current_session.bytes_received += len(chunk)

    def finish(self, video_id: str) -> UploadSession:
        session = self._require_session(video_id)
        if self._current_handle is None:
            raise RuntimeError("Upload file handle is not available")
        self._current_handle.close()
        self._current_handle = None
        logger.info(
            "Finished upload for video_id=%s, size=%s bytes",
            session.video_id,
            session.bytes_received,
        )
        return session

    def cleanup(self) -> None:
        if self._current_handle is not None:
            try:
                self._current_handle.close()
            except Exception:
                logger.exception("Failed to close temporary upload handle")
            self._current_handle = None

        if self._current_session is not None:
            try:
                temp_path = Path(self._current_session.temp_file_path)
                if temp_path.exists():
                    temp_path.unlink()
            except Exception:
                logger.exception("Failed to remove temporary upload file")
            self._current_session = None

    def _require_session(self, video_id: str) -> UploadSession:
        if self._current_session is None:
            raise RuntimeError("Upload session is not active")
        if str(video_id) != str(self._current_session.video_id):
            raise RuntimeError("Mismatched videoId in upload session")
        return self._current_session


class AnalysisService:
    def analyze(self, video_id: str, video_path: str) -> dict:
        result = analyze_video_file(video_path, include_frame_measurements=False, calibration_frames=30) # 0 = no calibration, 30 = 1sec of calibration
        summary = asdict(result.summary)
        return {
            "message": "analysisResult",
            "videoId": video_id,
            "analysisText": self._format_analysis_text(summary),
            "summary": summary,
        }

    @staticmethod
    def _format_analysis_text(summary: dict) -> str:
        tsui = summary.get("tsui", {})
        tremor = summary.get("tremor", {})
        return (
            f"Max roll(P95): {summary['roll']['p95_abs']:.2f}°, \n"
            f"Max pitch(P95): {summary['pitch']['p95_abs']:.2f}°, \n"
            f"Max yaw(P95): {summary['yaw']['p95_abs']:.2f}°, \n"
            f"TSUI A(amplitude): {tsui.get('A_total', 0)}, \n"
            f"TSUI B(duration): {tsui.get('B_score', 0)}, \n"
            f"TSUI C(shoulder): {tsui.get('C_score', 0)}, \n"
            f"TSUI D(tremor): {tsui.get('D_total', 0)}, \n"
            f"TSUI total proxy: {tsui.get('totalProxy', 0)} "
        )


analysis_service = AnalysisService()


@sock.route("/ws/analyze")
def analyze(ws) -> None:
    """
    WebSocket protocol:
    - client sends: { "message": "start", "videoId": "..." }
    - client sends binary frames with raw video chunks
    - client sends: { "message": "end", "videoId": "..." }
    - server responds with: { "message": "analysisResult", ... }
    """

    upload_manager = UploadSessionManager()

    try:
        while True:
            data = ws.receive()
            if data is None:
                break

            if isinstance(data, (bytes, bytearray)):
                try:
                    upload_manager.append_chunk(bytes(data))
                except Exception as exc:
                    logger.exception("Failed to append upload chunk")
                    ws.send(json.dumps({"message": "error", "error": str(exc)}))
                    upload_manager.cleanup()
                continue

            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                ws.send(json.dumps({"message": "error", "error": "Malformed JSON payload"}))
                continue

            message_type = payload.get("message")
            if message_type == "start":
                video_id = payload.get("videoId")
                if not video_id:
                    ws.send(json.dumps({"message": "error", "error": "Start message is missing videoId"}))
                    continue
                upload_manager.start(str(video_id))
                ws.send(json.dumps({"message": "uploadStarted", "videoId": str(video_id)}))
                continue

            if message_type == "end":
                video_id = payload.get("videoId")
                if not video_id:
                    ws.send(json.dumps({"message": "error", "error": "End message is missing videoId"}))
                    continue
                try:
                    session = upload_manager.finish(str(video_id))
                    result = analysis_service.analyze(str(video_id), session.temp_file_path)
                    ws.send(json.dumps(result))
                except Exception as exc:
                    logger.exception("Failed to analyze uploaded video")
                    ws.send(json.dumps({"message": "error", "error": str(exc), "videoId": str(video_id)}))
                finally:
                    upload_manager.cleanup()
                continue

            if message_type == "checkResults":
                ws.send(json.dumps({"message": "noop", "reason": "Push-based result delivery is enabled"}))
                continue

            ws.send(json.dumps({"message": "error", "error": f"Unknown message type: {message_type}"}))

    except Exception as exc:
        logger.exception("WebSocket error")
        ws.send(json.dumps({"message": "error", "error": str(exc)}))
    finally:
        upload_manager.cleanup()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001)
