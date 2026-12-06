"""Scenario 1: Python application triggering cgroup OOM Kill (Exit 137)."""


def trigger_oom() -> None:
    chunks = []
    for _ in range(100):
        chunks.append("x" * 1024 * 1024)


if __name__ == "__main__":
    trigger_oom()
