# Generic Container Troubleshooting Guide (Example SOP)

## 1. Container OOM Killed (Exit Code 137)
- **Error Pattern / Symptoms**: `Exit Code: 137`, `OOMKilled: true`, `SIGKILL`, `MemoryError`, `Out of memory`
- **Root Cause**: The container exceeded its cgroup v2 memory limit (`--memory` / `memory.max`), causing the Linux kernel OOM Killer to terminate the process with `SIGKILL`.
- **SRE Remediation**:
  ```bash
  podman run -d --name <container-name> -m 512m --memory-swap 1g <image>
  podman stats --no-stream <container-name>
  ```

## 2. Port Collision / Address Already in Use
- **Error Pattern / Symptoms**: `Address already in use`, `EADDRINUSE`, `bind() to 0.0.0.0:80 failed`, `still could not bind()`
- **Root Cause**: Another process or container is already listening on the target port in the same network namespace, or rootless Podman attempted to bind a privileged port (<1024).
- **SRE Remediation**:
  ```bash
  ss -tulnp | grep :8080
  podman ps --format "table {{.Names}}\t{{.Ports}}"
  podman run -d --name <service> -p 8081:80 <image>
  ```

## 3. Permission Denied or Read-Only Bind Mount
- **Error Pattern / Symptoms**: `Permission denied`, `PermissionError`, `EACCES`, `wrong ownership`, `Read-only file system`
- **Root Cause**: Rootless Podman maps container UIDs via user namespaces (`subuid`/`subgid`). Host directory permissions, SELinux labels (`:Z`), or `:ro` mount flags can block container writes.
- **SRE Remediation**:
  ```bash
  podman unshare chown -R 1001:1001 /path/to/host_data
  podman run -v /path/to/host_data:/data:Z <image>
  ```

## 4. Network Dependency Timeout / Connection Refused
- **Error Pattern / Symptoms**: `TimeoutError`, `timed out`, `Connection refused`, `ECONNREFUSED`, `NameResolutionError`
- **Root Cause**: An upstream dependency (database, cache, or API) is unreachable, not running, or not attached to the same Podman network.
- **SRE Remediation**:
  ```bash
  podman network ls
  podman ps -a
  podman run -d --name <app> --network <app-net> <image>
  ```

## 5. Application Crash / Missing Configuration or Module
- **Error Pattern / Symptoms**: `ModuleNotFoundError`, `ERR_CONFIG_MISSING`, `POSTGRES_PASSWORD`, `UnhandledPromiseRejectionWarning`
- **Root Cause**: The container exited due to a missing runtime dependency, an unset required environment variable, or an uncaught application exception.
- **SRE Remediation**:
  ```bash
  podman logs --tail 50 <container-name>
  podman run -d --name <container-name> -e REQUIRED_VAR=value <image>
  ```
