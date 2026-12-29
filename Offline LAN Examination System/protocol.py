"""
protocol.py - Wire protocol and message framing for SecureExam.

Implements a 10-byte zero-padded payload-length header over TCP with UTF-8
JSON serialization. Handles partial socket reads/writes safely and defines the
six canonical message types: REGISTER, QUIZ, VIOLATION, SUBMIT, ACK, ERROR.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any, Dict, Optional

# Fixed 10-byte ASCII header length (supports payloads up to ~10 GB; capped below)
HEADER_SIZE = 10
MAX_PAYLOAD_BYTES = 16 * 1024 * 1024  # 16 MB defensive cap against malformed headers
DEFAULT_PORT = 5555

# Canonical protocol message types
MSG_REGISTER = "REGISTER"
MSG_QUIZ = "QUIZ"
MSG_VIOLATION = "VIOLATION"
MSG_SUBMIT = "SUBMIT"
MSG_ACK = "ACK"
MSG_ERROR = "ERROR"

VALID_MESSAGE_TYPES = {
    MSG_REGISTER,
    MSG_QUIZ,
    MSG_VIOLATION,
    MSG_SUBMIT,
    MSG_ACK,
    MSG_ERROR,
}


class ProtocolError(Exception):
    """Raised when a socket message violates framing or JSON schema rules."""


class ConnectionClosedError(ProtocolError):
    """Raised when the remote peer closes the TCP connection cleanly or unexpectedly."""


def encode_message(msg_type: str, payload: Optional[Dict[str, Any]] = None) -> bytes:
    """
    Serialize a protocol message into bytes prefixed with a 10-byte zfill length header.

    Format: <10-byte zero-padded ASCII byte length><UTF-8 JSON payload>
    """
    if msg_type not in VALID_MESSAGE_TYPES:
        raise ValueError(f"Unsupported message type: {msg_type!r}")

    envelope = {
        "type": msg_type,
        "timestamp": time.time(),
        "payload": payload if payload is not None else {},
    }
    body_bytes = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
    if len(body_bytes) > MAX_PAYLOAD_BYTES:
        raise ProtocolError(
            f"Message payload ({len(body_bytes)} bytes) exceeds max limit ({MAX_PAYLOAD_BYTES} bytes)"
        )
    header_bytes = f"{len(body_bytes):0{HEADER_SIZE}d}".encode("ascii")
    return header_bytes + body_bytes


def decode_payload(raw_bytes: bytes) -> Dict[str, Any]:
    """Deserialize UTF-8 JSON bytes and validate the top-level message envelope."""
    try:
        message = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"Invalid UTF-8 JSON payload: {exc}") from exc

    if not isinstance(message, dict):
        raise ProtocolError("Decoded protocol message must be a JSON object.")

    msg_type = message.get("type")
    if msg_type not in VALID_MESSAGE_TYPES:
        raise ProtocolError(f"Unknown or missing message type: {msg_type!r}")

    if "payload" not in message or not isinstance(message["payload"], dict):
        message["payload"] = {}

    return message


def recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
    """
    Read exactly `num_bytes` from a TCP socket, handling partial reads cleanly.

    Raises ConnectionClosedError on EOF before `num_bytes` are received.
    """
    chunks = []
    bytes_remaining = num_bytes
    while bytes_remaining > 0:
        chunk = sock.recv(bytes_remaining)
        if not chunk:
            raise ConnectionClosedError("Socket closed by remote peer during recv.")
        chunks.append(chunk)
        bytes_remaining -= len(chunk)
    return b"".join(chunks)


def send_message(
    sock: socket.socket,
    msg_type: str,
    payload: Optional[Dict[str, Any]] = None,
    send_lock: Optional[threading.Lock] = None,
) -> None:
    """Frame and send a JSON message atomically over a TCP socket."""
    packet = encode_message(msg_type, payload)
    if send_lock is not None:
        with send_lock:
            sock.sendall(packet)
    else:
        sock.sendall(packet)


def recv_message(sock: socket.socket) -> Dict[str, Any]:
    """
    Receive one framed message from a TCP socket.

    Reads the 10-byte zfill length header first, validates the length, then
    reads the exact UTF-8 JSON body.
    """
    header_bytes = recv_exact(sock, HEADER_SIZE)
    try:
        header_str = header_bytes.decode("ascii")
        if not header_str.isdigit():
            raise ValueError(f"Non-numeric header: {header_str!r}")
        payload_length = int(header_str)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError(f"Corrupted 10-byte frame header: {exc}") from exc

    if payload_length <= 0 or payload_length > MAX_PAYLOAD_BYTES:
        raise ProtocolError(f"Invalid payload length in frame header: {payload_length}")

    body_bytes = recv_exact(sock, payload_length)
    return decode_payload(body_bytes)


def make_register(name: str, roll_number: str) -> Dict[str, Any]:
    """Build payload helper for REGISTER."""
    return {"name": name.strip(), "roll_number": roll_number.strip().upper()}


def make_ack(action: str, **fields: Any) -> Dict[str, Any]:
    """Build payload helper for ACK."""
    data = {"action": action}
    data.update(fields)
    return data


def make_error(code: str, message: str, **fields: Any) -> Dict[str, Any]:
    """Build payload helper for ERROR."""
    data = {"code": code, "message": message}
    data.update(fields)
    return data


def format_duration(seconds: int) -> str:
    """Format elapsed seconds as MMm SSs (e.g. '04m 18s')."""
    secs = max(0, int(seconds))
    mins, rem = divmod(secs, 60)
    return f"{mins:02d}m {rem:02d}s"


def get_local_lan_ip() -> str:
    """
    Determine the machine's active LAN IPv4 address without requiring internet access.

    Falls back to 127.0.0.1 if no network interface route is available.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # UDP connect to a private non-routed address inspects the default interface without sending packets
        probe.connect(("10.255.255.255", 1))
        ip_addr = probe.getsockname()[0]
        if ip_addr:
            return ip_addr
    except OSError:
        try:
            hostname_ip = socket.gethostbyname(socket.gethostname())
            if hostname_ip and not hostname_ip.startswith("127."):
                return hostname_ip
        except OSError:
            pass
    finally:
        probe.close()
    return "127.0.0.1"
