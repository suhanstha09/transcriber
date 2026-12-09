import threading
import time


class ConversationDetector:
    def __init__(self, start_window_seconds: float = 10.0, silence_seconds: float = 15.0):
        self.start_window_seconds = start_window_seconds
        self.silence_seconds = silence_seconds
        self._lock = threading.Lock()
        self._speech_at: dict[str, float] = {}
        self._last_speech_at: float | None = None
        self._session_active = False

    def session_started(self):
        with self._lock:
            self._session_active = True
            self._speech_at.clear()
            self._last_speech_at = time.monotonic()

    def session_ended(self):
        with self._lock:
            self._session_active = False
            self._speech_at.clear()
            self._last_speech_at = None

    def observe(self, side: str, speaking: bool, is_transcribing: bool) -> str | None:
        now = time.monotonic()
        with self._lock:
            if not is_transcribing:
                if self._session_active:
                    self._session_active = False
                    self._speech_at.clear()
                    self._last_speech_at = None
                if not speaking:
                    self._discard_expired_speech(now)
                    return None

                self._speech_at[side] = now
                self._discard_expired_speech(now)
                if {"CALLER", "OPERATOR"}.issubset(self._speech_at):
                    self._session_active = True
                    self._last_speech_at = now
                    return "start"
                return None

            if not self._session_active:
                self._session_active = True
                self._last_speech_at = now
                self._speech_at.clear()
            elif speaking:
                self._last_speech_at = now

            if self._last_speech_at is not None and now - self._last_speech_at >= self.silence_seconds:
                self._session_active = False
                self._speech_at.clear()
                self._last_speech_at = None
                return "end"
            return None

    def _discard_expired_speech(self, now: float):
        expired = [
            side for side, timestamp in self._speech_at.items()
            if now - timestamp > self.start_window_seconds
        ]
        for side in expired:
            del self._speech_at[side]
