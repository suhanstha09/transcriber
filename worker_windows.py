#!/usr/bin/env python3
"""
Windows Call Transcriber Worker - identical sherpa-onnx offline recognition
and Nepal Police incident classification as worker_linux.py, adapted for
Windows 10/11 with pyaudiowpatch for WASAPI Loopback capture.

Binds WebSocket 127.0.0.1:8766, UDP hook listener 127.0.0.1:8767.
Automatically starts after microphone and system-output speech are detected
within 10 seconds, and stops after 15 seconds without detected speech.
Uses the same INCIDENT_RULES / CallIncidentTracker from incident_classifier.py
and the same clean_transcript() from nepali_normalizer.py.
"""

import argparse
import asyncio
import importlib
import json
import math
import os
import socket
import subprocess
import sys
import time
import threading
import shutil
import unicodedata
from datetime import datetime
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import sherpa_onnx
from websockets.legacy.server import serve
from rapidfuzz import fuzz
from scipy.signal import resample_poly

from conversation_detector import ConversationDetector
from incident_classifier import CallIncidentTracker, INCIDENT_RULES
from nepali_normalizer import clean_transcript

pwa: Any = None
try:
    # Load dynamically so environments without the Windows-only package can
    # still import this module and report a useful error when capture is used.
    pwa = importlib.import_module("pyaudiowpatch")
except ImportError:
    pwa = None

BASE_DIR = Path(__file__).resolve().parent
TRANSCRIPTS_DIR = Path(os.getenv("USERPROFILE", Path.home())) / "Desktop" / "CallTranscripts"
# For Windows deployment, models are expected at C:\CallTranscriber\models\
# Fall back to relative paths if running from source tree
MODELS_DIR = Path(__file__).resolve().parent / "models"
NE_MODEL = MODELS_DIR / "ne" / "model.int8.onnx"
HI_MODEL = MODELS_DIR / "hi" / "model.int8.onnx"
TOKENS_FILE = MODELS_DIR / "tokens.txt"

# ──────────────────────────────────────────────────────────────────────
# WebSocket & UDP constants (matching Linux worker)
# ──────────────────────────────────────────────────────────────────────

WS_HOST = "127.0.0.1"
WS_PORT = 8766
UDP_PORT = 8767

# ──────────────────────────────────────────────────────────────────────
# Recognizer initialization (shared with Linux worker)
# ──────────────────────────────────────────────────────────────────────

recognizers = {}
rec_lock = threading.Lock()
active_lang = "ne"

# ──────────────────────────────────────────────────────────────────────
# Global state
# ──────────────────────────────────────────────────────────────────────

is_transcribing = False
stop_event = threading.Event()
call_state = "STANDBY"
caller_id = "Unknown"
call_started_at = None
conversation_detector = ConversationDetector()

tracker = CallIncidentTracker()
current_incident = {
    "code": "GENERAL_INQUIRY",
    "label": "General Inquiry / Unclassified",
    "dispatch": "Police Control (100)",
    "priority": "NORMAL",
    "confidence": 0.0,
}

current_txt_path = None
transcript_lines: list[str] = []
file_lock = threading.Lock()
transcript_lock = threading.Lock()

clients: set = set()
ws_loop: asyncio.AbstractEventLoop | None = None

# ──────────────────────────────────────────────────────────────────────
# Recognizer initialization (identical to Linux worker)
# ──────────────────────────────────────────────────────────────────────

def init_recognizers():
    for path, label in [(NE_MODEL, "Nepali model"), (HI_MODEL, "Hindi model"), (TOKENS_FILE, "tokens.txt")]:
        if not path.exists():
            print(f"ERROR: {label} not found at {path}. Run `python3 setup_models.py` first.", file=sys.stderr)
            sys.exit(1)

    print("Loading sherpa-onnx IndicConformer INT8 models (Nepali + Hindi)...")
    with rec_lock:
        recognizers["ne"] = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(NE_MODEL),
            tokens=str(TOKENS_FILE),
            num_threads=2,
            decoding_method="greedy_search",
        )
        recognizers["hi"] = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(HI_MODEL),
            tokens=str(TOKENS_FILE),
            num_threads=2,
            decoding_method="greedy_search",
        )
    print("Models loaded successfully.")


# ──────────────────────────────────────────────────────────────────────
# Text-to-file and broadcast helpers (shared with Linux worker)
# ──────────────────────────────────────────────────────────────────────

def build_txt_content() -> str:
    dt_str = call_started_at.strftime("%Y-%m-%d %H:%M:%S") if call_started_at else datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    header = [
        "==================================================",
        "NEPAL POLICE CONTROL ROOM - CALL TRANSCRIPT",
        f"Date/Time : {dt_str}",
        f"Caller ID : {caller_id}",
        f"Incident  : {current_incident['label']} [{current_incident['priority']}]",
        f"Dispatch  : {current_incident['dispatch']}",
        "==================================================",
        "",
    ]
    return "\n".join(header + transcript_lines) + "\n"


def extract_transcript_lines(content: str) -> list[str]:
    separator = "=================================================="
    _, found, remainder = content.partition(separator)
    if found:
        _, found, remainder = remainder.partition(separator)
        if found:
            return remainder.lstrip("\r\n").splitlines()
    return content.splitlines()


def write_txt_file(sync_ui: bool = True):
    global current_txt_path
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    with file_lock:
        if current_txt_path is None:
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            safe_cid = "".join(c for c in caller_id if c.isalnum() or c in ("-", "_")) or "Unknown"
            current_txt_path = TRANSCRIPTS_DIR / f"Call_{stamp}_{safe_cid}.txt"
        with transcript_lock:
            content = build_txt_content()
            incident = current_incident.copy()
        with open(current_txt_path, "w", encoding="utf-8-sig") as f:
            f.write(content)
            f.flush()
    if sync_ui:
        broadcast({
            "type": "file_sync",
            "filename": current_txt_path.name,
            "content": content,
            "incident": incident,
        })


def handle_incoming(cid: str):
    global call_state, caller_id
    if cid:
        caller_id = cid.strip()
    call_state = "RINGING"
    broadcast({
        "type": "call_state",
        "state": "RINGING",
        "caller_id": caller_id,
    })


def handle_call_start(cid: str = ""):
    global is_transcribing, call_state, caller_id, call_started_at
    global current_incident, current_txt_path, transcript_lines

    clean_cid = (cid or "").strip() or caller_id or "Unknown"

    if is_transcribing:
        return

    caller_id = clean_cid
    call_started_at = datetime.now()
    call_state = "IN_CALL"
    is_transcribing = True
    conversation_detector.session_started()

    with file_lock:
        with transcript_lock:
            tracker.reset()
            current_incident = tracker.update("")
            transcript_lines = []
            current_txt_path = None
    write_txt_file(sync_ui=False)

    broadcast({
        "type": "call_state",
        "state": "IN_CALL",
        "caller_id": caller_id,
        "filename": current_txt_path.name if current_txt_path else "",
    })
    write_txt_file(sync_ui=True)


def handle_call_end(cid: str = ""):
    global is_transcribing, call_state
    is_transcribing = False
    call_state = "ENDED"
    conversation_detector.session_ended()
    write_txt_file(sync_ui=True)
    broadcast({
        "type": "call_state",
        "state": "ENDED",
        "caller_id": caller_id,
        "filename": current_txt_path.name if current_txt_path else "",
    })


# ──────────────────────────────────────────────────────────────────────
# Audio normalization helper (shared with Linux worker)
# ──────────────────────────────────────────────────────────────────────

def resample_to_16k(audio: np.ndarray, orig_sr: int) -> np.ndarray:
    if orig_sr == 16000 or len(audio) == 0:
        return audio.astype(np.float32, copy=False)
    divisor = math.gcd(orig_sr, 16000)
    return resample_poly(
        audio,
        up=16000 // divisor,
        down=orig_sr // divisor,
        padtype="line",
    ).astype(np.float32, copy=False)


def normalize_audio(audio_16k: np.ndarray) -> np.ndarray:
    audio_16k = audio_16k - float(np.mean(audio_16k))
    peak = float(np.max(np.abs(audio_16k)))
    if peak > 0.015:
        gain = min(3.0, 0.55 / peak)
        if gain > 1.0:
            audio_16k = audio_16k * gain
    return np.pad(audio_16k, (0, 2400), mode="constant")


def decode_audio(audio_16k: np.ndarray) -> tuple[str, str]:
    if len(audio_16k) < 4000:
        return "", active_lang
    audio_norm = normalize_audio(audio_16k)
    with rec_lock:
        lang = active_lang
        rec = recognizers[lang]
        stream = rec.create_stream()
        stream.accept_waveform(16000, audio_norm)
        rec.decode_stream(stream)
        text = clean_transcript(stream.result.text)
        stripped = text.strip()
        if not stripped or (len(stripped) == 1 and len(audio_16k) < 9600):
            return "", lang
        return text, lang


def audio_capture_loop(device=None, speaker="CALLER"):
    if pwa is None:
        print(
            "[Windows] Missing dependency: install it with `python -m pip install pyaudiowpatch`.",
            file=sys.stderr,
        )
        return

    global current_incident
    SR = 16000
    SILENCE_COMMIT_SAMPLES = int(SR * 1.2)
    PARTIAL_STEP_SAMPLES = int(SR * 0.9)
    MAX_UTTERANCE_SAMPLES = int(SR * 20.0)

    pa = pwa.PyAudio()
    try:
        wasapi_info = pa.get_host_api_info_by_type(pwa.paWASAPI)
        default_speakers = pa.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
        loopback_dev = None
        if not default_speakers.get("isLoopbackDevice", False):
            for loopback in pa.get_loopback_device_info_generator():
                if default_speakers["name"] in loopback["name"]:
                    loopback_dev = loopback
                    break
        else:
            loopback_dev = default_speakers
        mic_dev = pa.get_device_info_by_index(wasapi_info["defaultInputDevice"])
    except Exception as e:
        print(f"[Windows] WASAPI device discovery error: {e}", file=sys.stderr)
        pa.terminate()
        return

    def run_stream_worker(dev_info: dict, spk_label: str):
        dev_sr = int(dev_info["defaultSampleRate"])
        dev_ch = max(1, int(dev_info["maxInputChannels"]))
        frames_per_buf = max(1024, int(dev_sr * 0.064))

        preroll = deque(maxlen=6)
        speech_buf = np.zeros(0, dtype=np.float32)
        silence_samples = 0
        last_partial_samples = 0
        last_text = ""
        noise_floor = 0.003

        def commit_buffer(buf: np.ndarray):
            global current_incident
            text, lang = decode_audio(buf)
            if not text:
                return
            ts = datetime.now().strftime("%H:%M:%S")
            with transcript_lock:
                current_incident = tracker.update(text)
                incident = current_incident.copy()
                transcript_lines.append(f"[{ts}] {spk_label}: {text}")
            write_txt_file(sync_ui=True)
            broadcast({
                "type": "final",
                "speaker": spk_label,
                "lang": lang,
                "time": ts,
                "text": text,
                "incident": incident,
            })

        try:
            stream = pa.open(
                format=pwa.paFloat32,
                channels=dev_ch,
                rate=dev_sr,
                input=True,
                input_device_index=dev_info["index"],
                frames_per_buffer=frames_per_buf,
            )
        except Exception as e:
            print(f"[Windows] Failed to open {spk_label} ({dev_info.get('name')}): {e}", file=sys.stderr)
            return

        print(f"[Windows] {spk_label} stream active: {dev_info.get('name')} @ {dev_sr}Hz ({dev_ch}ch)")
        try:
            while not stop_event.is_set():
                raw = stream.read(frames_per_buf, exception_on_overflow=False)
                samples = np.frombuffer(raw, dtype=np.float32)
                if dev_ch > 1:
                    samples = samples.reshape(-1, dev_ch).mean(axis=1)
                chunk_16k = resample_to_16k(samples, dev_sr)
                if len(chunk_16k) == 0:
                    continue

                rms_val = float(np.sqrt(np.mean(chunk_16k ** 2)))
                thresh = max(0.0065, noise_floor * 2.2)
                action = conversation_detector.observe(spk_label, rms_val >= thresh, is_transcribing)
                if action == "start":
                    handle_call_start("Auto-detected")
                elif action == "end":
                    handle_call_end()

                if not is_transcribing:
                    if speech_buf.size >= 4000:
                        commit_buffer(speech_buf)
                    speech_buf = np.zeros(0, dtype=np.float32)
                    silence_samples = 0
                    last_partial_samples = 0
                    last_text = ""
                    if rms_val < thresh:
                        noise_floor = 0.92 * noise_floor + 0.08 * min(rms_val, 0.01)
                    preroll.append(chunk_16k.copy())
                    continue

                if rms_val >= thresh:
                    if len(speech_buf) == 0 and preroll:
                        speech_buf = np.concatenate(list(preroll) + [chunk_16k])
                        preroll.clear()
                    else:
                        speech_buf = np.concatenate((speech_buf, chunk_16k))
                    silence_samples = 0
                elif len(speech_buf) > 0:
                    speech_buf = np.concatenate((speech_buf, chunk_16k))
                    silence_samples += len(chunk_16k)
                else:
                    noise_floor = 0.92 * noise_floor + 0.08 * min(rms_val, 0.01)
                    preroll.append(chunk_16k.copy())

                if len(speech_buf) == 0:
                    continue

                if len(speech_buf) - last_partial_samples >= PARTIAL_STEP_SAMPLES and len(speech_buf) >= int(SR * 0.5):
                    last_partial_samples = len(speech_buf)
                    text, lang = decode_audio(speech_buf)
                    if text and text != last_text:
                        last_text = text
                        broadcast({
                            "type": "interim",
                            "speaker": spk_label,
                            "lang": lang,
                            "time": datetime.now().strftime("%H:%M:%S"),
                            "text": text,
                        })

                if silence_samples >= SILENCE_COMMIT_SAMPLES or len(speech_buf) >= MAX_UTTERANCE_SAMPLES:
                    to_decode = speech_buf
                    speech_buf = np.zeros(0, dtype=np.float32)
                    silence_samples = 0
                    last_partial_samples = 0
                    last_text = ""
                    commit_buffer(to_decode)
        finally:
            stream.stop_stream()
            stream.close()

    threads = []
    if loopback_dev is not None:
        t_caller = threading.Thread(target=run_stream_worker, args=(loopback_dev, "CALLER"), daemon=True)
        t_caller.start()
        threads.append(t_caller)
    if mic_dev is not None and globals().get("TWO_WAY", True):
        t_op = threading.Thread(target=run_stream_worker, args=(mic_dev, "OPERATOR"), daemon=True)
        t_op.start()
        threads.append(t_op)

    for t in threads:
        t.join()
    pa.terminate()



# ──────────────────────────────────────────────────────────────────────
# UDP hook listener (shared with Linux worker)
# ──────────────────────────────────────────────────────────────────────

def udp_hook_listener():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((WS_HOST, UDP_PORT))
    while True:
        try:
            data, _ = sock.recvfrom(4096)
            payload = json.loads(data.decode("utf-8"))
            ev = payload.get("event", "")
            cid = payload.get("caller_id", "")
            if ev == "incoming":
                handle_incoming(cid)
            elif ev in ("answer", "start", "call_start"):
                handle_call_start(cid)
            elif ev in ("end", "call_end"):
                handle_call_end(cid)
        except Exception as e:
            print(f"UDP hook parse error: {e}", file=sys.stderr)


# ──────────────────────────────────────────────────────────────────────
# Linphone monitor loop (Windows equivalent)
# ──────────────────────────────────────────────────────────────────────

def linphone_monitor_loop():
    # Report the Linphone Desktop process without treating it as an active call.
    while True:
        try:
            import psutil
            running = any(
                Path(process.info.get("name") or "").stem.lower() == "linphone"
                for process in psutil.process_iter(["name"])
            )
            broadcast({
                "type": "microsip_status",
                "client": "Linphone",
                "running": running,
            })
        except Exception:
            pass
        import time
        time.sleep(2.5)


# ──────────────────────────────────────────────────────────────────────
# WebSocket handler (shared with Linux worker)
# ──────────────────────────────────────────────────────────────────────

clients: set = set()

def broadcast(payload: dict):
    if not ws_loop or not clients:
        return
    msg = json.dumps(payload, ensure_ascii=False)
    for ws in list(clients):
        asyncio.run_coroutine_threadsafe(ws.send(msg), ws_loop)


async def ws_handler(websocket, path=None):
    global active_lang, current_incident, current_txt_path
    clients.add(websocket)
    await websocket.send(json.dumps({
        "type": "call_state",
        "state": call_state,
        "caller_id": caller_id,
        "filename": current_txt_path.name if current_txt_path else "",
    }, ensure_ascii=False))
    if current_txt_path and current_txt_path.exists():
        with file_lock:
            safe_text = current_txt_path.read_text(encoding="utf-8-sig", errors="replace")
        await websocket.send(json.dumps({
            "type": "file_sync",
            "filename": current_txt_path.name,
            "content": safe_text,
            "incident": current_incident,
        }, ensure_ascii=False))

    try:
        async for message in websocket:
            data = json.loads(message)
            action = data.get("action")
            if action == "set_lang" and data.get("lang") in recognizers:
                active_lang = data["lang"]
            elif action == "simulate_ringing":
                handle_incoming(data.get("caller_id", "9847012345"))
            elif action == "call_start":
                handle_call_start(data.get("caller_id", "Unknown"))
            elif action == "call_end":
                handle_call_end()
            elif action == "set_incident":
                code = data.get("code", "")
                if code in INCIDENT_RULES:
                    rule = INCIDENT_RULES[code]
                    with transcript_lock:
                        current_incident = {
                            "code": code,
                            "label": rule["label"],
                            "dispatch": rule["dispatch"],
                            "priority": rule["priority"],
                            "confidence": 1.0,
                        }
                    write_txt_file(sync_ui=True)
                elif code == "GENERAL_INQUIRY":
                    with transcript_lock:
                        current_incident = {
                            "code": "GENERAL_INQUIRY",
                            "label": "General Inquiry / Unclassified",
                            "dispatch": "Police Control (100)",
                            "priority": "NORMAL",
                            "confidence": 1.0,
                        }
                    write_txt_file(sync_ui=True)
            elif action == "save_note":
                content = data.get("content", "")
                if not isinstance(content, str):
                    continue
                TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
                with file_lock:
                    with transcript_lock:
                        transcript_lines[:] = extract_transcript_lines(content)
                    if current_txt_path is None:
                        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                        current_txt_path = TRANSCRIPTS_DIR / f"Call_{stamp}_Manual.txt"
                    with open(current_txt_path, "w", encoding="utf-8-sig", newline="\n") as f:
                        f.write(content)
                        f.flush()
            elif action in ("open_notepad", "open_txt"):
                if current_txt_path and current_txt_path.exists():
                    subprocess.Popen(["notepad.exe", str(current_txt_path)])
    finally:
        clients.discard(websocket)


async def run_server(device=None):
    global ws_loop
    ws_loop = asyncio.get_running_loop()
    threading.Thread(target=udp_hook_listener, daemon=True).start()
    threading.Thread(target=linphone_monitor_loop, daemon=True).start()
    threading.Thread(target=audio_capture_loop, args=(device, "CALLER"), daemon=True).start()

    async with serve(ws_handler, WS_HOST, WS_PORT):
        print(f"Windows Transcriber WebSocket running on ws://{WS_HOST}:{WS_PORT}")
        print("Auto-starting after speech is detected on both sides within 10 seconds.")
        await asyncio.Future()


# ──────────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Windows Call Transcriber Worker")
    parser.add_argument("--device", type=int, default=None, help="Audio input device index (pyaudiowpatch)")
    args = parser.parse_args()

    init_recognizers()
    asyncio.run(run_server(device=args.device))


if __name__ == "__main__":
    main()