#!/usr/bin/env python3
"""Lightweight CLI script that sends softphone event packets to the local
worker via UDP 127.0.0.1:8767 (with TCP/WebSocket fallback to 127.0.0.1:8766).

Usage:
    python3 deploy/softphone_hook.py <event> [caller_id]

Events:
    incoming       - Incoming call event
    call_start     - Call answered/started
    call_end       - Call ended/hung up

Softphone values:
    linphone       - Linphone on Linux
    microsip       - MicroSIP on Windows
"""

import json
import socket
import sys
from pathlib import Path

# Try WebSocket fallback first, then UDP
WORKER_WS = "ws://127.0.0.1:8766"
WORKER_UDP_HOST = "127.0.0.1"
WORKER_UDP_PORT = 8767

# ──────────────────────────────────────────────────────────────────────
def send_via_udp(event_dict):
    """Send a JSON packet via UDP to the worker."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        message = json.dumps(event_dict).encode("utf-8")
        sock.sendto(message, (WORKER_UDP_HOST, WORKER_UDP_PORT))
        sock.close()
    except Exception as e:
        pass

# ──────────────────────────────────────────────────────────────────────
def send_via_ws(event_dict):
    """Send a JSON packet via WebSocket to the worker."""
    import asyncio
    from websockets.legacy.client import connect

    async def _send():
        try:
            async with connect(WORKER_WS) as ws:
                await ws.send(json.dumps(event_dict))
        except Exception as e:
            print(f"[WS] Fallback send failed: {e}", file=sys.stderr)

    try:
        asyncio.run(_send())
    except Exception as e:
        print(f"[WS] Fallback error: {e}", file=sys.stderr)


def send_event(event, caller_id=""):
    """Send a softphone event to the worker.

    Tries UDP first (port 8767), then falls back to WebSocket (port 8766).
    """
    event_dict = {
        "event": event,
        "caller_id": caller_id,
        "softphone": "linphone" if event != "incoming" else "linphone",
    }

    # Try UDP first
    send_via_udp(event_dict)

    # Always also try WebSocket fallback so it works even if UDP port is blocked
    send_via_ws(event_dict)


# ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 deploy/softphone_hook.py <event> [caller_id]")
        print("Events: incoming | call_start | call_end")
        sys.exit(1)

    event = sys.argv[1]
    if event not in ("incoming", "call_start", "call_end"):
        print(f"ERROR: Unknown event '{event}'. Use: incoming, call_start, call_end")
        sys.exit(1)

    caller_id = sys.argv[2] if len(sys.argv) > 2 else ""

    send_event(event, caller_id)
    print(f"Sent event '{event}'{' with caller_id=' + caller_id if caller_id else ''} to worker")
