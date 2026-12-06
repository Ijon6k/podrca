"""Scenario 4: Backend failing to reach database (Dependency Timeout)."""

import socket


def trigger_timeout(host: str = "192.0.2.1", port: int = 5432, timeout: float = 2.0) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect((host, port))


if __name__ == "__main__":
    trigger_timeout()
