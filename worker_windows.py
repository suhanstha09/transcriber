#!/usr/bin/env python3
"""
Windows Call Transcriber Worker - identical sherpa-onnx offline recognition
and Nepal Police incident classification as worker_linux.py, adapted for
Windows 10/11 with pyaudiowpatch for WASAPI Loopback capture.

Binds WebSocket 127.0.0.1:8766, UDP hook listener 127.0.0.1:8767.
Uses the same INCIDENT_RULES / CallIncidentTracker from incident_classifier.py
and the same clean_transcript() from nepali_normalizer.py.
"""

import argparse
import asyncio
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

import numpy as np
import sherpa_onnx
import pyaudiowpatch as pwa
import websockets
from rapidfuzz import fuzz

from incident_classifier import CallIncidentTracker, INCIDENT_RULES
from nepali_normalizer import clean_transcript

BASE_DIR = Path(__file__).resolve().parent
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
call_state = "STANDBY"
caller_id = "Unknown"
call_started_at = None
last_start_ts = 0.0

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


def write_txt_file(sync_ui: bool = True):
    global current_txt_path
    TRANSCRIPTS_DIR = Path(os.getenv("USERPROFILE", Path.home())) / "Desktop" / "CallTranscripts"
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    with file_lock:
        if current_txt_path is None:
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            safe_cid = "".join(c for c in caller_id if c.isalnum() or c in ("-", "_")) or "Unknown"
            current_txt_path = TRANSCRIPTS_DIR / f"Call_{stamp}_{safe_cid}.txt"
        content = build_txt_content()
        with open(current_txt_path, "w", encoding="utf-8-sig") as f:
            f.write(content)
            f.flush()
    if sync_ui:
        broadcast({
            "type": "file_sync",
            "filename": current_txt_path.name,
            "content": content,
            "incident": current_incident,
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
    global is_transcribing, call_state, caller_id, call_started_at, last_start_ts
    global current_incident, current_txt_path, transcript_lines

    now = time.time()
    clean_cid = (cid or "").strip() or caller_id or "Unknown"

    # Idempotent guard if both answer & start hooks fire within 3 seconds
    if is_transcribing and (now - last_start_ts) < 3.0 and clean_cid == caller_id:
        return

    last_start_ts = now
    caller_id = clean_cid
    call_started_at = datetime.now()
    call_state = "IN_CALL"
    is_transcribing = True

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
    target_len = int(round(len(audio) * 16000.0 / orig_sr))
    if target_len <= 0:
        return np.zeros(0, dtype=np.float32)
    x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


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
    global current_incident
    SR = 16000
    SILENCE_COMMIT_SAMPLES = int(SR * 0.75)
    PARTIAL_STEP_SAMPLES = int(SR * 0.45)
    MAX_UTTERANCE_SAMPLES = int(SR * 10.0)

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
            current_incident = tracker.update(text)
            ts = datetime.now().strftime("%H:%M:%S")
            transcript_lines.append(f"[{ts}] {spk_label}: {text}")
            write_txt_file(sync_ui=True)
            broadcast({
                "type": "final",
                "speaker": spk_label,
                "lang": lang,
                "time": ts,
                "text": text,
                "incident": current_incident,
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

                if not is_transcribing:
                    speech_buf = np.zeros(0, dtype=np.float32)
                    silence_samples = 0
                    last_partial_samples = 0
                    last_text = ""
                    preroll.append(chunk_16k.copy())
                    continue

                rms_val = float(np.sqrt(np.mean(chunk_16k ** 2)))
                thresh = max(0.0065, noise_floor * 2.2)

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

def decode_audio(audio_16k: np.ndarray) -> tuple[str, str]:
    with rec_lock:
        lang = active_lang
        rec = recognizers[lang]
        stream = rec.create_stream()
        audio_norm = normalize_audio(audio_16k)
        stream.accept_waveform(16000, audio_norm)
        rec.decode_stream(stream)
        text = unicodedata.normalize("NFC", stream.result.text.strip())
        return text, lang


# ──────────────────────────────────────────────────────────────────────
# Audio capture loop (Windows-adapted from Linux worker)
# ──────────────────────────────────────────────────────────────────────

def audio_capture_loop(device=None, speaker="CALLER"):
    SR = 16000

    # Pre-ring buffer: ~0.38s of audio before RMS triggers
    PRE_RING_BUF_CHUNKS = 6
    pre_ring_buf = deque(maxlen=PRE_RING_BUF_CHUNKS)

    speech_buf = np.zeros(0, dtype=np.float32)
    silence_samples = 0
    last_partial_samples = 0
    last_text = ""

    def commit_buffer(buf: np.ndarray):
        global current_incident
        # Decode audio using sherpa-onnx recognizer, then normalize via Nepali normalizer
        text, lang = decode_audio(buf) if buf.size > 0 else ("", "ne")
        text = clean_transcript(text)
        if not text:
            return
        current_incident = tracker.update(text)
        ts = datetime.now().strftime("%H:%M:%S")
        transcript_lines.append(f"[{ts}] {speaker}: {text}")
        write_txt_file(sync_ui=True)
        broadcast({
            "type": "final",
            "speaker": speaker,
            "lang": lang,
            "time": ts,
            "text": text,
            "incident": current_incident,
        })

    # Default to WASAPI Loopback on the playback headset (CALLER)
    # Fall back to default microphone (OPERATOR) if pyaudiowpatch fails
    try:
        wasapi_host = "windows.media.audio.capture"
        default_input = pwa.default_audio_device()
        # Prefer Loopback-capable device
        call_device = None
        for dev in pwa.get_all_audio_devices():
            if "loopback" in dev["name"].lower() or "microphone" in dev["name"].lower():
                call_device = dev
                break
        if call_device is None:
            call_device = default_input

        call_device_idx = call_device["index"] if call_device else None
        operator_device_idx = None  # Will use default for operator

        print(f"[Windows] Caller device: {call_device['name'] if call_device else 'default'}")
        print(f"[Windows] Operator will use default input")

    except Exception as e:
        print(f"[Windows] Audio device init warning: {e}")
        call_device_idx = None
        operator_device_idx = None

    with pwa.PAudioStream(samplerate=SR, channels=1, device=call_device_idx,
                          dtype="float32") as stream:
        # Pre-ring buffer: ~0.38s of audio captured before rms >= 0.005 triggers
        PRE_RING_BUF_CHUNKS = 6
        pre_ring_buf = deque(maxlen=PRE_RING_BUF_CHUNKS)

        speech_buf = np.zeros(0, dtype=np.float32)
        silence_samples = 0
        last_partial_samples = 0
        last_text = ""

        def commit_buffer(buf: np.ndarray):
            global current_incident
            text = clean_transcript(buf.tobytes().decode("utf-8", errors="ignore")) if buf.size > 0 else ""
            if not text:
                return
            current_incident = tracker.update(text)
            ts = datetime.now().strftime("%H:%M:%S")
            transcript_lines.append(f"[{ts}] {speaker}: {text}")
            write_txt_file(sync_ui=True)
            broadcast({
                "type": "final",
                "speaker": speaker,
                "lang": "ne",
                "time": ts,
                "text": text,
                "incident": current_incident,
            })

        # --- Pre-ring buffer: ~0.38s of audio before RMS triggers
        pre_ring_buf = deque(maxlen=PRE_RING_BUF_CHUNKS)
        speech_buf = np.zeros(0, dtype=np.float32)
        silence_samples = 0
        last_partial_samples = 0
        last_text = ""
        speech_start_time = None

        # --- Constants (upgraded per spec) ---
        SILENCE_COMMIT_SAMPLES = int(16000 * 0.75)    # 0.75s
        PARTIAL_STEP_SAMPLES = int(16000 * 0.45)      # 0.45s
        MAX_UTTERANCE_SAMPLES = int(16000 * 10.0)     # 10.0s

        with stream:
            while True:
                try:
                    chunk, _ = stream.read(1024)
                except OSError:
                    break

                chunk_16k = chunk[:, 0]
                rms_val = float(np.sqrt(np.mean(chunk_16k ** 2)))

                if rms_val >= 0.005:
                    # Speech detected — capture into pre-ring buffer
                    pre_ring_buf.append(chunk_16k.copy())

                    # If not yet transcribing, check if pre-ring buffer is full
                    if not is_transcribing:
                        # Pre-ring buffer full — start transcribing
                        if len(pre_ring_buf) >= PRE_RING_BUF_CHUNKS:
                            # Merge pre-ring content into speech buffer
                            ring_concat = np.concatenate(list(pre_ring_buf))
                            speech_buf = np.concatenate((ring_concat, speech_buf))
                            is_transcribing = True
                            call_state = "IN_CALL"
                            last_start_ts = time.time()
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
                elif len(pre_ring_buf) > 0 and not is_transcribing:
                    # Still in pre-ring mode, keep accumulating
                    pass

                # If currently transcribing, manage speech buffer
                if is_transcribing:
                    # Normalize and pad audio before feeding to recognizer
                    audio_norm = normalize_audio(chunk_16k)

                    # Append to speech buffer
                    speech_buf = np.concatenate((speech_buf, audio_norm))

                    silence_samples += len(audio_norm)

                    # Check for partial interim every PARTIAL_STEP_SAMPLES
                    if len(speech_buf) - last_partial_samples >= PARTIAL_STEP_SAMPLES and len(speech_buf) >= int(SR * 0.5):
                        last_partial_samples = len(speech_buf)
                        text, lang = decode_audio(speech_buf.copy())
                        if text and text != last_text:
                            last_text = text
                            broadcast({
                                "type": "interim",
                                "speaker": speaker,
                                "lang": lang,
                                "time": datetime.now().strftime("%H:%M:%S"),
                                "text": text,
                            })

                    # Check for silence commit: 0.75s of silence OR max utterance 10s
                    if len(speech_buf) >= SILENCE_COMMIT_SAMPLES and silence_samples >= int(16000 * 0.75):
                        # Commit final
                        to_decode = speech_buf.copy()
                        speech_buf = np.zeros(0, dtype=np.float32)
                        silence_samples = 0
                        last_text = ""
                        commit_buffer(to_decode)

                    elif len(speech_buf) >= MAX_UTTERANCE_SAMPLES:
                        # Max utterance length reached — force final
                        to_decode = speech_buf.copy()
                        speech_buf = np.zeros(0, dtype=np.float32)
                        silence_samples = 0
                        last_text = ""
                        commit_buffer(to_decode)

                    # Also commit if speech started and 0.75s elapsed with speech present
                    if speech_start_time and (time.time() - speech_start_time) > 0.75 and len(speech_buf) > int(SR * 0.3):
                        to_decode = speech_buf.copy()
                        speech_buf = np.zeros(0, dtype=np.float32)
                        silence_samples = 0
                        last_text = ""
                        commit_buffer(to_decode)

                elif len(pre_ring_buf) > 0 and not is_transcribing:
                    pass  # Keep accumulating in pre-ring mode

    # Cleanup on exit
    is_transcribing = False
    call_state = "STANDBY"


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
    # On Windows we monitor for microsip.exe via psutil
    while True:
        try:
            import psutil
            running = any(p.name.lower() == "microsip.exe" for p in psutil.process_iter())
            broadcast({
                "type": "microsip_status",
                "client": "MicroSIP",
                "running": running,
            })
            # Simple hook simulation: if MicrosIP is running and we're not in a call,
            # assume incoming; if in a call, assume ended after a delay.
            # In production, proper Windows hook configuration would be used.
            if running and not is_transcribing:
                handle_incoming(caller_id)
            elif is_transcribing and not running:
                handle_call_end(caller_id)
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
                    current_incident = {
                        "code": code,
                        "label": rule["label"],
                        "dispatch": rule["dispatch"],
                        "priority": rule["priority"],
                        "confidence": 1.0,
                    }
                    write_txt_file(sync_ui=True)
                elif code == "GENERAL_INQUIRY":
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

    async with websockets.serve(ws_handler, WS_HOST, WS_PORT):
        print(f"Windows Transcriber WebSocket running on ws://{WS_HOST}:{WS_PORT}")
        print("Open web/index.html in your browser and click 'Start / New Call'.")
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