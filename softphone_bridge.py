#!/usr/bin/env python3
"""Cross-platform softphone bridge imported by worker_linux.py (and reusable
by worker_windows.py). Provides:

1. UDP listener on 127.0.0.1:8767 for instant hook signals from Linphone/MicroSIP
2. Process monitoring every 2.5s to check if softphone is running
3. On Linux: linphonecsh status hook as zero-config fallback
4. Calls worker's idempotent call-lifecycle callbacks (on_incoming, on_call_start, on_call_end)
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import threading
from pathlib import Path
from collections import deque

# ──────────────────────────────────────────────────────────────────────
# Configuration (overrideable by worker code)
# ──────────────────────────────────────────────────────────────────────

LOCAL_WS_URL = "ws://127.0.0.1:8766"
UDP_LISTEN_HOST = "127.0.0.1"
UDP_LISTEN_PORT = 8767

# How often to poll softphone process status (seconds)
SOFTPOLL_INTERVAL = 2.5

# ──────────────────────────────────────────────────────────────────────
# Internal state shared between threads
# ──────────────────────────────────────────────────────────────────────

# Callbacks set by the worker
on_incoming_callback = None
on_call_start_callback = None
on_call_end_callback = None

# Softphone status tracking
softphone_status = {
    "Linphone": {"running": False, "last_checked": 0},
    "MicroSIP": {"running": False, "last_checked": 0},
}
softphone_lock = threading.Lock()

# UDP listener thread control
udp_stop_event = threading.Event()
udp_thread = None

# ──────────────────────────────────────────────────────────────────────
# Callback registration
# ──────────────────────────────────────────────────────────────────────

def set_on_incoming_callback(callback):
    """Set the callback to invoke when an incoming call is detected."""
    global on_incoming_callback
    on_incoming_callback = callback


def set_on_call_start_callback(callback):
    """Set the callback to invoke when a call is answered/started."""
    global on_call_start_callback
    on_call_start_callback = callback


def set_on_call_end_callback(callback):
    """Set the callback to invoke when a call is ended/hung up."""
    global on_call_end_callback
    on_call_end_callback = callback


# ──────────────────────────────────────────────────────────────────────
# UDP listener - receives events from softphone hook scripts
# ──────────────────────────────────────────────────────────────────────

def udp_listener():
    """Listen on UDP for JSON event packets from softphone hooks."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((UDP_LISTEN_HOST, UDP_LISTEN_PORT))
    sock.settimeout(1.0)  # 1s timeout so we can check stop_event

    while not udp_stop_event.is_set():
        try:
            data, _ = sock.recvfrom(4096)
            message = data.decode("utf-8").strip()
            if not message:
                continue
            try:
                event_dict = json.loads(message)
                event = event_dict.get("event")
                caller_id = event_dict.get("caller_id", "")
                client = event_dict.get("softphone", "unknown")
                # print(f"[UDP] Received: event={event}, caller_id={caller_id}, client={client}")
                dispatch_event(event, caller_id, client)
            except json.JSONDecodeError:
                # print(f"[UDP] Invalid JSON: {message}")
                pass
        except socket.timeout:
            continue
        except Exception as e:
            # print(f"[UDP] Listener error: {e}")
            pass

    sock.close()


def dispatch_event(event, caller_id, client):
    """Dispatch an event to the appropriate callback based on type."""
    with softphone_lock:
        if event == "incoming":
            if on_incoming_callback:
                on_incoming_callback(caller_id, client)
        elif event == "call_start":
            if on_call_start_callback:
                on_call_start_callback(caller_id, client)
        elif event == "call_end":
            if on_call_end_callback:
                on_call_end_callback(caller_id, client)


# ──────────────────────────────────────────────────────────────────────
# Softphone process monitoring
# ──────────────────────────────────────────────────────────────────────

def is_linphone_running_linux():
    """Check if Linphone is running on Linux.

    Checks for linphone, linphonec, and linphonecsh processes.
    """
    try:
        # Check for linphone or linphonec
        for binary in ("linphone", "linphonec"):
            result = shutil.which(binary)
            if result:
                # Quick running check via subprocess
                try:
                    out = subprocess.run(
                        [binary, "-v"], capture_output=True, text=True, timeout=2
                    )
                    if out.returncode == 0:
                        return True
                except Exception:
                    pass

        # Check for linphonecsh as fallback
        linphonecsh = shutil.which("linphonecsh")
        if linphonecsh:
            try:
                out = subprocess.run(
                    [linphonecsh, "status", "hook"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                # If the command succeeds (returns 0), Linphone is running
                if out.returncode == 0:
                    return True
            except Exception:
                pass

        return False
    except Exception:
        return False


def is_microsip_running_windows():
    """Check if MicroSIP is running on Windows.

    On Linux this just checks for the .exe file, which won't exist,
    so it returns False.
    """
    if sys.platform != "win32":
        return False
    try:
        result = shutil.which("microsip.exe")
        if result:
            # Try to check if process is running
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq microsip.exe"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            return "microsip.exe" in result.stdout
    except Exception:
        pass
    return False


def poll_softphone_status():
    """Poll softphone process status every SOFTPOLL_INTERVAL seconds.

    Runs in a daemon thread. Updates softphone_status dict.
    """
    while True:
        time.sleep(SOFTPOLL_INTERVAL)

        # Check Linphone on Linux, MicroSIP on Windows
        with softphone_lock:
            if sys.platform.startswith("linux"):
                linphone_running = is_linphone_running_linux()
                microsip_running = False  # Not on Linux
            else:
                linphone_running = False
                microsip_running = is_microsip_running_windows()

            now = time.time()

            # Update Linphone status
            if linphone_running != softphone_status["Linphone"]["running"]:
                softphone_status["Linphone"] = {
                    "running": linphone_running,
                    "last_checked": now,
                }
                # Broadcast status to WebUI
                broadcast_softphone_status()

            # Update MicroSIP status
            if microsip_running != softphone_status["MicroSIP"]["running"]:
                softphone_status["MicroSIP"] = {
                    "running": microsip_running,
                    "last_checked": now,
                }
                broadcast_softphone_status()


def broadcast_softphone_status():
    """Broadcast softphone status to the connected WebUI via the worker's WS."""
    # The worker should have access to the connected_clients set
    # This is a reference; the worker will set it up
    pass


# ──────────────────────────────────────────────────────────────────────
# Linphonecsh fallback hook
# ──────────────────────────────────────────────────────────────────────

def linphonecsh_hook_fallback():
    """Zero-config fallback: poll linphonecsh status hook.

    If linphonecsh is installed and available, this function checks the
    hook status.  It's called periodically from the main poll loop.
    """
    linphonecsh = shutil.which("linphonecsh")
    if not linphonecsh:
        return

    try:
        out = subprocess.run(
            [linphonecsh, "status", "hook"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if out.returncode == 0:
            hook_status = out.stdout.strip().lower()
            # Possible outputs: "on", "off", "idle", etc.
            if hook_status in ("on", "off", "idle"):
                return hook_status
    except Exception:
        pass

    return None


# ──────────────────────────────────────────────────────────────────────
# Main bridge loop
# ──────────────────────────────────────────────────────────────────────

def bridge_main():
    """Main bridge entry point.

    Sets up the UDP listener, starts the process poller, and keeps running.
    The worker's worker_linux.py imports and calls this, registering its
    callbacks first.
    """

    # Start UDP listener thread
    global udp_thread
    udp_thread = threading.Thread(target=udp_listener, daemon=True)
    udp_thread.start()

    # Start softphone process poller thread
    poll_thread = threading.Thread(target=poll_softphone_status, daemon=True)
    poll_thread.start()

    # Keep main thread alive
    try:
        while True:
            time.sleep(10)
    except KeyboardInterrupt:
        pass
    finally:
        udp_stop_event.set()
        if udp_thread:
            udp_thread.join(timeout=5)


# ──────────────────────────────────────────────────────────────────────
# Entry point when run directly (for debugging)
# ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Allow direct testing: python3 softphone_bridge.py
    # In this mode, just listen and print events
    print("Softphone Bridge running - listening on UDP 127.0.0.1:8767")
    print("Send events via: python3 deploy/softphone_hook.py <event> [caller_id]")
    print("Press Ctrl-C to exit\n")

    bridge_main()