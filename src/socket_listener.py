"""Asynchronous Podman Unix Domain Socket event listener and container inspector."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator

import httpx


@dataclass(frozen=True)
class IncidentMetadata:
    """Metadata and resource snapshot captured from a Podman container 'died' event."""

    container_id: str
    container_name: str
    image_name: str
    exit_code: int
    oom_killed: bool
    event_time: int | None = None
    memory_limit_mb: float | None = None
    mounts: tuple[str, ...] = ()
    ports: tuple[str, ...] = ()
    restart_count: int = 0


def resolve_podman_socket(explicit_path: str | None = None) -> str:
    """Resolve the Podman Unix Domain Socket path for rootless or container environments."""
    candidates: list[str] = []
    if explicit_path:
        candidates.append(explicit_path)
    if env_sock := os.environ.get("PODMAN_SOCK"):
        candidates.append(env_sock)

    uid = os.getuid()
    candidates.extend(
        [
            f"/run/user/{uid}/podman/podman.sock",
            "/run/podman/podman.sock",
        ]
    )

    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return candidates[0]


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


def _extract_resource_snapshot(inspect_data: dict[str, Any]) -> tuple[float | None, tuple[str, ...], tuple[str, ...], int]:
    """Extract memory limit, mounts, ports, and restart count from inspect JSON."""
    host_cfg = inspect_data.get("HostConfig") or {}
    mem_bytes = _safe_int(host_cfg.get("Memory"), default=0)
    memory_limit_mb = round(mem_bytes / (1024 * 1024), 2) if mem_bytes > 0 else None

    mounts_list: list[str] = []
    for m in inspect_data.get("Mounts") or []:
        if isinstance(m, dict):
            src = m.get("Source", "")
            dst = m.get("Destination", "")
            rw = "rw" if m.get("RW", True) else "ro"
            if src or dst:
                mounts_list.append(f"{src}:{dst}:{rw}")

    ports_list: list[str] = []
    net_settings = inspect_data.get("NetworkSettings") or {}
    for container_port, bindings in (net_settings.get("Ports") or {}).items():
        if isinstance(bindings, list) and bindings:
            for b in bindings:
                host_port = b.get("HostPort", "")
                ports_list.append(f"{host_port}->{container_port}")
        else:
            ports_list.append(str(container_port))

    restart_count = _safe_int(inspect_data.get("RestartCount"), default=0)
    return memory_limit_mb, tuple(mounts_list[:5]), tuple(ports_list[:5]), restart_count


def parse_ignored_exit_codes(raw: str | None = None) -> set[int]:
    """Parse comma-separated exit codes to ignore (defaults to {0})."""
    value = raw if raw is not None else os.environ.get("IGNORE_EXIT_CODES", "0")
    codes: set[int] = {0}
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            codes.add(int(part))
        except ValueError:
            continue
    return codes


class PodmanSocketClient:
    """Async HTTP-over-Unix-Socket client for the Podman v4 libpod API."""

    BASE_URL = "http://localhost"

    def __init__(
        self,
        socket_path: str | None = None,
        timeout: float = 10.0,
        ignore_exit_codes: set[int] | None = None,
    ) -> None:
        self.socket_path = resolve_podman_socket(socket_path)
        self.timeout = timeout
        self.ignore_exit_codes = (
            ignore_exit_codes if ignore_exit_codes is not None else parse_ignored_exit_codes()
        )

    def _create_client(self, read_timeout: float | None = None) -> httpx.AsyncClient:
        transport = httpx.AsyncHTTPTransport(uds=self.socket_path)
        timeout = httpx.Timeout(
            connect=self.timeout,
            read=read_timeout,
            write=self.timeout,
            pool=self.timeout,
        )
        return httpx.AsyncClient(
            transport=transport,
            base_url=self.BASE_URL,
            timeout=timeout,
        )

    async def inspect_container(self, container_id: str) -> dict[str, Any]:
        """Fetch container inspect JSON; returns empty dict if container was already removed."""
        try:
            async with self._create_client(read_timeout=self.timeout) as client:
                resp = await client.get(f"/v4.0.0/libpod/containers/{container_id}/json")
                if resp.status_code == 200:
                    data = resp.json()
                    return data if isinstance(data, dict) else {}
        except Exception:
            pass
        return {}

    async def fetch_logs_raw(self, container_id: str, tail: int = 50) -> bytes:
        """Fetch raw stdout/stderr logs for a container."""
        try:
            async with self._create_client(read_timeout=self.timeout) as client:
                resp = await client.get(
                    f"/v4.0.0/libpod/containers/{container_id}/logs",
                    params={"stdout": "true", "stderr": "true", "tail": str(tail)},
                )
                if resp.status_code == 200:
                    return resp.content
        except Exception:
            pass
        return b""

    async def fetch_metadata_and_logs(
        self, event: dict[str, Any], tail: int = 50
    ) -> tuple[IncidentMetadata | None, bytes]:
        """Concurrently inspect container and fetch logs right when a 'died' event arrives."""
        actor = event.get("Actor") or {}
        attrs = actor.get("Attributes") or {}

        container_id = str(actor.get("ID") or event.get("id") or "")
        if not container_id:
            return None, b""

        exit_code = _safe_int(
            attrs.get(
                "containerExitCode",
                attrs.get("exitCode", event.get("exitCode", 0)),
            ),
            default=0,
        )
        container_name = str(
            attrs.get("name") or event.get("Name") or container_id[:12]
        ).lstrip("/")
        image_name = str(attrs.get("image") or event.get("from") or "unknown")
        oom_killed = _safe_bool(attrs.get("oomKilled", False))

        if exit_code in self.ignore_exit_codes and not oom_killed:
            return None, b""

        inspect_data, raw_logs = await asyncio.gather(
            self.inspect_container(container_id),
            self.fetch_logs_raw(container_id, tail=tail),
        )

        memory_limit_mb: float | None = None
        mounts: tuple[str, ...] = ()
        ports: tuple[str, ...] = ()
        restart_count = 0

        if inspect_data:
            state = inspect_data.get("State") or {}
            if "ExitCode" in state:
                exit_code = _safe_int(state.get("ExitCode"), default=exit_code)
            if "OOMKilled" in state:
                oom_killed = _safe_bool(state.get("OOMKilled"))
            if not image_name or image_name == "unknown":
                image_name = str(
                    inspect_data.get("ImageName")
                    or (inspect_data.get("Config") or {}).get("Image")
                    or "unknown"
                )
            if inspect_data.get("Name"):
                container_name = str(inspect_data["Name"]).lstrip("/")
            memory_limit_mb, mounts, ports, restart_count = _extract_resource_snapshot(inspect_data)

        if exit_code in self.ignore_exit_codes and not oom_killed:
            return None, b""

        if exit_code == 137 and not oom_killed:
            oom_killed = True

        metadata = IncidentMetadata(
            container_id=container_id,
            container_name=container_name,
            image_name=image_name,
            exit_code=exit_code,
            oom_killed=oom_killed,
            event_time=event.get("time"),
            memory_limit_mb=memory_limit_mb,
            mounts=mounts,
            ports=ports,
            restart_count=restart_count,
        )
        return metadata, raw_logs

    async def stream_die_events(
        self, reconnect_delay: float = 3.0
    ) -> AsyncIterator[tuple[IncidentMetadata, bytes]]:
        """Continuously stream container 'die'/'died' events with exitCode != 0."""
        filters = json.dumps({"type": ["container"], "event": ["die"]})

        while True:
            try:
                if not Path(self.socket_path).exists():
                    await asyncio.sleep(reconnect_delay)
                    continue

                async with self._create_client(read_timeout=None) as client:
                    async with client.stream(
                        "GET",
                        "/v4.0.0/libpod/events",
                        params={"filters": filters},
                    ) as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if not line.strip():
                                continue
                            try:
                                event = json.loads(line)
                            except json.JSONDecodeError:
                                continue

                            action = str(event.get("Action") or event.get("status") or "").lower()
                            if action not in {"die", "died"}:
                                continue

                            metadata, raw_logs = await self.fetch_metadata_and_logs(event)
                            if metadata is not None:
                                yield metadata, raw_logs
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[socket_listener] error connecting to {self.socket_path}: {exc}", flush=True)
                await asyncio.sleep(reconnect_delay)
