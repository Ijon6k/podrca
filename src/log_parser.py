"""Container log sanitization and heuristic signal extraction."""

from __future__ import annotations

import re

# CRI / ISO-8601 timestamp prefix, e.g. "2026-11-30T07:28:11.123456789Z stdout F "
_CRI_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\s*(?:stdout|stderr)?\s*(?:[PF]\s+)?",
    re.MULTILINE,
)

# ANSI escape sequences (colors, cursor movement)
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

# Long hexadecimal hashes (container IDs, SHA digests) of 12 to 64 hex chars
_HEX_HASH_RE = re.compile(r"\b(?:0x)?[0-9a-fA-F]{12,64}\b")

# Repeated spaces/tabs on a line
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def strip_multiplexed_headers(raw_bytes: bytes) -> str:
    """Decode Podman/Docker log stream, stripping 8-byte multiplexed frame headers if present."""
    if not raw_bytes:
        return ""

    # Docker/Podman multiplexed stream frames start with stream type 0, 1, or 2 followed by 3 zero bytes
    pos = 0
    length = len(raw_bytes)
    chunks: list[bytes] = []
    parsed_frames = False

    while pos + 8 <= length:
        stream_type = raw_bytes[pos]
        if stream_type in (0, 1, 2) and raw_bytes[pos + 1 : pos + 4] == b"\x00\x00\x00":
            frame_size = int.from_bytes(raw_bytes[pos + 4 : pos + 8], "big")
            if pos + 8 + frame_size <= length:
                chunks.append(raw_bytes[pos + 8 : pos + 8 + frame_size])
                pos += 8 + frame_size
                parsed_frames = True
                continue
        break

    if parsed_frames and pos == length:
        raw_bytes = b"".join(chunks)

    return raw_bytes.decode("utf-8", errors="replace")


def sanitize_logs(raw_logs: str | bytes, max_lines: int = 50) -> str:
    """Clean CRI timestamps, ANSI escape codes, hex hashes, and excessive whitespace."""
    text = strip_multiplexed_headers(raw_logs) if isinstance(raw_logs, bytes) else raw_logs
    if not text:
        return ""

    text = _ANSI_ESCAPE_RE.sub("", text)
    text = _CRI_TIMESTAMP_RE.sub("", text)
    text = _HEX_HASH_RE.sub("<HEX_ID>", text)

    cleaned_lines: list[str] = []
    for line in text.splitlines():
        normalized = _MULTI_SPACE_RE.sub(" ", line).strip()
        if normalized:
            cleaned_lines.append(normalized)

    if max_lines > 0:
        cleaned_lines = cleaned_lines[-max_lines:]

    return "\n".join(cleaned_lines)


def classify_incident_heuristic(
    cleaned_logs: str, exit_code: int, oom_killed: bool
) -> str:
    """Classify incident into one of the 5 standard triage categories."""
    lower = cleaned_logs.lower()

    if oom_killed or exit_code == 137 or "out of memory" in lower or "memoryerror" in lower:
        return "OOM"
    if (
        "address already in use" in lower
        or "address in use" in lower
        or "eaddrinuse" in lower
        or "port is already allocated" in lower
    ):
        return "Port Collision"
    if (
        "permission denied" in lower
        or "permissionerror" in lower
        or "eacces" in lower
        or "wrong ownership" in lower
        or "operation not permitted" in lower
        or "read-only file system" in lower
        or "erofs" in lower
    ):
        return "Permission Denied"
    if (
        "timed out" in lower
        or "timeout" in lower
        or "connection refused" in lower
        or "econnrefused" in lower
        or "etimedout" in lower
    ):
        return "Dependency Timeout"
    return "Application Crash"
