#!/usr/bin/env python3
"""
Local Linux WebSocket & UDP worker for real-time Nepali/Hindi call transcription
and Nepal Police incident classification using sherpa-onnx (no LLMs, no PyTorch, no cloud APIs).

Features:
  * 16 kHz mono float32 audio from default mic or PulseAudio/PipeWire monitor
  * Two sherpa-onnx OfflineRecognizers (Nepali + Hindi) via from_nemo_ctc
  * Standby / Ringing / In-Call / Ended state machine
  * WebSocket UI actions: simulate_ringing, call_start, call_end, set_lang, set_incident, save_note, open_txt
  * Auto-saves UTF-8-sig .txt transcripts with BOM header
  * Incident classification via weighted keywords + RapidFuzz (fuzz.ratio >= 84)
  * Real-time streaming ASR with pre-ring buffer, extended silence commit, audio normalization
  * clean_transcript() normalization for Devanagari consistency
  * Linphone/MicroSIP bridge via UDP 127.0.0.1:8767 + WebSocket 127.0.0.1:8766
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
import sounddevice as sd
import websockets
from rapidfuzz import fuzz
from scipy.signal import resample_poly

from incident_classifier import CallIncidentTracker, INCIDENT_RULES
from nepali_normalizer import clean_transcript

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
NE_MODEL = MODELS_DIR / "ne" / "model.int8.onnx"
HI_MODEL = MODELS_DIR / "hi" / "model.int8.onnx"
TOKENS_FILE = MODELS_DIR / "tokens.txt"
TRANSCRIPTS_DIR = BASE_DIR / "transcripts"

WS_HOST = "127.0.0.1"
WS_PORT = 8766
UDP_PORT = 8767

# ──────────────────────────────────────────────────────────────────────
# Recognizer initialization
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
# Audio processing constants (upgraded per spec)
# ──────────────────────────────────────────────────────────────────────

# Ring buffer: ~0.38s of pre-speech audio captured before rms >= 0.005 triggers
PRE_RING_BUF_CHUNKS = 6  # 6 chunks @ ~64ms each = ~0.38s

# Allow natural pauses in long sentences and avoid forcing short utterance boundaries.
SILENCE_COMMIT_SAMPLES = int(16000 * 1.2)   # 1.2s
PARTIAL_STEP_SAMPLES = int(16000 * 0.9)     # 0.9s
MAX_UTTERANCE_SAMPLES = int(16000 * 20.0)   # 20.0s

# Audio normalization: peak amplitude scale + trailing-zero padding
PEAK_NORMALIZATION = 0.75
TRAILING_PAD_SAMPLES = int(16000 * 0.15)     # 2400 samples ≈ 0.15s

# ──────────────────────────────────────────────────────────────────────
# Recognizer initialization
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
# Text-to-file and broadcast helpers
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
# Audio normalization helper
# ──────────────────────────────────────────────────────────────────────

def normalize_audio(audio_16k: np.ndarray) -> np.ndarray:
    audio_16k = audio_16k - float(np.mean(audio_16k))
    peak = float(np.max(np.abs(audio_16k)))
    if peak > 0.015:
        gain = min(3.0, 0.55 / peak)
        if gain > 1.0:
            audio_16k = audio_16k * gain
    return np.pad(audio_16k, (0, TRAILING_PAD_SAMPLES), mode="constant")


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


def list_audio_input_devices():
    print("Available audio input devices:")
    found = False
    for index, device_info in enumerate(sd.query_devices()):
        if device_info["max_input_channels"] > 0:
            print(
                f"  {index}: {device_info['name']} "
                f"({device_info['max_input_channels']} input channels)"
            )
            found = True
    if not found:
        print("  No input devices found.")


def audio_capture_loop(device=None, speaker="CALLER"):
    global current_incident
    SR = 16000
    device_info = sd.query_devices(device, "input")
    capture_sr = int(device_info["default_samplerate"])
    blocksize = max(1024, int(capture_sr * 0.064))
    preroll = deque(maxlen=PRE_RING_BUF_CHUNKS)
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

    with sd.InputStream(
        samplerate=capture_sr,
        channels=1,
        dtype="float32",
        device=device,
        blocksize=blocksize,
    ) as stream:
        while not stop_event.is_set():
            try:
                chunk, _ = stream.read(blocksize)
            except Exception as e:
                if not stop_event.is_set():
                    print(f"[Audio] Stream read error: {e}", file=sys.stderr)
                break

            chunk_16k = resample_to_16k(chunk[:, 0], capture_sr)
            if not is_transcribing:
                if speech_buf.size >= 4000:
                    commit_buffer(speech_buf)
                speech_buf = np.zeros(0, dtype=np.float32)
                silence_samples = 0
                last_partial_samples = 0
                last_text = ""
                preroll.clear()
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
                        "speaker": speaker,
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


def audio_capture_worker(device=None, speaker="CALLER"):
    try:
        audio_capture_loop(device, speaker)
    except sd.PortAudioError as exc:
        print(f"[Audio] Could not open input device {device!r}: {exc}", file=sys.stderr)
        list_audio_input_devices()


# ──────────────────────────────────────────────────────────────────────
# UDP hook listener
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
# Linphone monitor loop
# ──────────────────────────────────────────────────────────────────────

def linphone_monitor_loop():
    has_csh = shutil.which("linphonecsh") is not None
    last_hook_state = ""
    while True:
        try:
            pgrep = subprocess.run(["pgrep", "-x", "linphone"], capture_output=True)
            running = pgrep.returncode == 0
            broadcast({
                "type": "microsip_status",
                "client": "Linphone",
                "running": running,
            })
            if has_csh and running:
                res = subprocess.run(["linphonecsh", "status", "hook"], capture_output=True, text=True, timeout=1.5)
                out = res.stdout.strip()
                if out != last_hook_state:
                    last_hook_state = out
                    if "Incoming" in out or "Ringing" in out:
                        handle_incoming(caller_id)
                    elif "Connected" in out or "StreamsRunning" in out:
                        handle_call_start(caller_id)
                    elif "End" in out or "Released" in out or "Idle" in out:
                        if is_transcribing:
                            handle_call_end(caller_id)
        except Exception:
            pass
        time.sleep(2.5)


# ──────────────────────────────────────────────────────────────────────
# WebSocket handler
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
    try:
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
                        transcript_lines[:] = extract_transcript_lines(content)
                        if current_txt_path is None:
                            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                            current_txt_path = TRANSCRIPTS_DIR / f"Call_{stamp}_Manual.txt"
                        with open(current_txt_path, "w", encoding="utf-8-sig", newline="\n") as f:
                            f.write(content)
                            f.flush()
                elif action in ("open_notepad", "open_txt"):
                    if current_txt_path and current_txt_path.exists():
                        subprocess.Popen(["xdg-open", str(current_txt_path)])
        except websockets.exceptions.ConnectionClosed:
            pass
    finally:
        clients.discard(websocket)


async def run_server(device=None):
    global ws_loop
    ws_loop = asyncio.get_running_loop()
    threading.Thread(target=udp_hook_listener, daemon=True).start()
    threading.Thread(target=linphone_monitor_loop, daemon=True).start()
    threading.Thread(target=audio_capture_worker, args=(device, "CALLER"), daemon=True).start()

    async with websockets.serve(ws_handler, WS_HOST, WS_PORT):
        print(f"Linux Transcriber WebSocket running on ws://{WS_HOST}:{WS_PORT} (UDP hook :{UDP_PORT})")
        print("Open web/index.html in your browser and click 'Start / New Call' (or answer in Linphone).")
        await asyncio.Future()


# ──────────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────────

def main():
    global is_transcribing, current_state, CALLER_DEVICE, OPERATOR_DEVICE

    parser = argparse.ArgumentParser(description="Nepal Police Linux Call Transcriber Worker")
    parser.add_argument("--device", type=int, default=None, help="Audio input device index (sounddevice)")
    parser.add_argument("--list-devices", action="store_true", help="List audio input devices and exit")
    args = parser.parse_args()

    if args.list_devices:
        list_audio_input_devices()
        return

    init_recognizers()
    asyncio.run(run_server(device=args.device))


if __name__ == "__main__":
    main()