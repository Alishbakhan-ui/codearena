"""
The sandbox that compiles and runs submitted code.

Used ONLY by the Celery worker, the only service with the Docker socket.

How one submission is run:
1. A temporary Docker volume is created and ONLY the source file is written
   into it. Test inputs and expected outputs are never written into the
   volume or any container.
2. C / C++: the source is compiled in a fresh container -> /workspace/main.
3. Each test case runs in its own fresh container. The input is sent through
   stdin and the output is read back with a size limit.
4. Every container and the volume are removed afterwards, even after errors.

The output is compared with the expected output in the worker, outside the
sandbox (judge/compare.py), so a program can never see the expected answer.

Any problem with Docker raises RunnerError, which the judge reports as an
Internal Error (IE). It is never counted against the student.
"""
import io
import logging
import math
import re
import socket
import tarfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone

import docker
import requests
from docker.types import LogConfig

logger = logging.getLogger(__name__)

PYTHON_IMAGE = "codearena-runner-python:latest"
GCC_IMAGE = "codearena-runner-gcc:latest"

RUNNER_UID = 10001  # The "runner" user created in runners/*/Dockerfile.
RUNNER_USER = f"{RUNNER_UID}:{RUNNER_UID}"
WORKSPACE = "/workspace"
SAFE_PATH = "/usr/local/bin:/usr/bin:/bin"
LABELS = {"codearena": "sandbox"}  # Makes leftover sandbox objects easy to find.

# Limits
MAX_OUTPUT_BYTES = 1024 * 1024  # 1 MB of stdout; more is Output Limit Exceeded.
MAX_STDERR_BYTES = 10 * 1024  # Only this much stderr is kept; the rest is thrown away.
COMPILE_OUTPUT_BYTES = 10 * 1024
COMPILE_TIME_LIMIT_SECONDS = 15
COMPILE_MEMORY_MB = 512
COMPILE_TMPFS_MB = 64  # gcc writes temporary files to /tmp.
RUN_TMPFS_MB = 16
PIDS_LIMIT = 64  # Stops fork bombs.
ONE_CPU = 1_000_000_000  # In nano-CPUs.
# The wall clock starts after Docker has started the container; this extra
# time covers the shell starting up. The exact run time is taken from Docker.
WALL_GRACE_SECONDS = 0.5

# FIX (OLE/TLE ended as IE): kill / stop / remove / wait calls that clean up a
# sandbox use their own Docker client with this short timeout, so a slow or
# stuck Docker call can never block the worker for the main client's 60 s.
CONTROL_TIMEOUT_SECONDS = 10
# Safety net (cleanup_leftover_sandboxes): sandbox objects older than this are
# leftovers. A container lives seconds at most. A volume lives as long as ONE
# judging task (it is shared by all its test cases, up to the task's 9 minute
# hard limit), so volumes get the "stuck" age, or a long but still running
# task could lose its source file between two test cases.
LEFTOVER_CONTAINER_AGE_SECONDS = 5 * 60
LEFTOVER_VOLUME_AGE_SECONDS = 10 * 60

# Exit codes 128 + N mean "killed by signal N".
EXIT_SIGKILL = 128 + 9
EXIT_SIGXCPU = 128 + 24  # Sent when the CPU time limit (ulimit -t) is reached.

# Docker frames the attached stdout/stderr: 8-byte header, then the data.
STDOUT_STREAM = 1
STDERR_STREAM = 2


@dataclass(frozen=True)
class LanguageConfig:
    image: str
    source_file: str
    compile_command: str | None  # None: nothing to compile.
    run_command: str


# SECURITY: these commands are fixed strings. No user input is ever put into
# a shell command; the code only travels as a file, the input only via stdin.
LANGUAGES = {
    "python": LanguageConfig(
        image=PYTHON_IMAGE,
        source_file="main.py",
        compile_command=None,
        # -I: isolated mode (ignores PYTHON* variables and user site-packages).
        run_command="/usr/local/bin/python3 -I /workspace/main.py",
    ),
    "c": LanguageConfig(
        image=GCC_IMAGE,
        source_file="main.c",
        compile_command="gcc -O2 -std=c17 -o /workspace/main /workspace/main.c -lm",
        run_command="/workspace/main",
    ),
    "cpp": LanguageConfig(
        image=GCC_IMAGE,
        source_file="main.cpp",
        compile_command="g++ -O2 -std=c++17 -o /workspace/main /workspace/main.cpp",
        run_command="/workspace/main",
    ),
}


class RunnerError(Exception):
    """Docker or the platform failed. Never the student's fault."""


@dataclass
class CompileResult:
    ok: bool
    output: str


@dataclass
class RunOutcome:
    stdout: bytes  # At most MAX_OUTPUT_BYTES + 1 bytes.
    stderr: bytes  # At most MAX_STDERR_BYTES bytes.
    exit_code: int | None
    time_ms: int
    timed_out: bool  # We killed it at the wall time limit.
    oom_killed: bool  # The kernel killed it for using too much memory.
    output_exceeded: bool  # It printed more than the output limit.


@dataclass
class _Streams:
    stdout: bytearray = field(default_factory=bytearray)
    stderr: bytearray = field(default_factory=bytearray)
    timed_out: bool = False
    output_exceeded: bool = False


@contextmanager
def _platform_errors(action):
    """Turn any Docker / connection error into a RunnerError."""
    try:
        yield
    except RunnerError:
        raise
    except docker.errors.ImageNotFound as error:
        raise RunnerError(
            f"{action}: runner image not found ({error}). Build the images with: "
            "docker compose --profile runners build runner-python runner-gcc"
        ) from error
    except (docker.errors.DockerException, requests.exceptions.RequestException, OSError) as error:
        raise RunnerError(f"{action}: {error}") from error


class Sandbox:
    """
    The sandbox for one submission. Use it with "with":

        with Sandbox("cpp", code, time_limit_ms=2000, memory_limit_mb=256) as sandbox:
            result = sandbox.compile()
            outcome = sandbox.run("1 2\\n")

    Leaving the "with" block always removes the volume.
    """

    def __init__(self, language, code, time_limit_ms, memory_limit_mb):
        if language not in LANGUAGES:
            raise ValueError(f"Unsupported language: {language!r}")
        self.config = LANGUAGES[language]
        self.code = code
        self.time_limit_ms = time_limit_ms
        self.memory_limit_mb = memory_limit_mb
        self.volume_name = f"codearena-sandbox-{uuid.uuid4().hex}"
        self.client = None
        self.control_client = None  # Short timeout: only for kill / remove / wait.
        self.volume = None

    def __enter__(self):
        try:
            with _platform_errors("Preparing the sandbox"):
                self.client = docker.from_env(timeout=60)
                self.control_client = docker.from_env(timeout=CONTROL_TIMEOUT_SECONDS)
                self.volume = self.client.volumes.create(name=self.volume_name, labels=LABELS)
                self._write_source_file()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False  # Do not hide exceptions.

    def close(self):
        """Remove the volume and close the Docker clients. Never raises, never hangs."""
        if self.volume is not None:
            # FIX: force-remove with the short-timeout client, so a stuck Docker
            # daemon cannot hang the worker here. A volume that could not be
            # removed is picked up later by cleanup_leftover_sandboxes().
            try:
                (self.control_client or self.client).api.remove_volume(self.volume_name, force=True)
            except docker.errors.NotFound:
                pass
            except Exception:
                logger.exception("Could not remove sandbox volume %s", self.volume_name)
            self.volume = None
        for name in ("client", "control_client"):
            client = getattr(self, name)
            if client is not None:
                try:
                    client.close()
                except Exception:
                    logger.exception("Could not close the Docker client")
                setattr(self, name, None)

    # --- Writing the source file -------------------------------------------------

    def _write_source_file(self):
        """
        Copy ONLY the source file into the volume, through a short-lived
        container that is created but never started.
        Creating it also makes Docker copy /workspace's owner (uid 10001)
        from the image into the new, empty volume.
        """
        container = None
        try:
            container = self.client.containers.create(
                image=self.config.image,
                command=["true"],
                user=RUNNER_USER,
                network_disabled=True,
                network_mode="none",
                read_only=True,
                volumes={self.volume_name: {"bind": WORKSPACE, "mode": "rw"}},
                labels=LABELS,
            )
            if not container.put_archive(WORKSPACE, _source_tar(self.config.source_file, self.code)):
                raise RunnerError("Could not copy the source file into the sandbox.")
        finally:
            if container is not None:
                _remove_container(self.control_client, container.id)

    # --- Compiling ---------------------------------------------------------------

    def compile(self):
        if self.config.compile_command is None:
            return CompileResult(ok=True, output="")

        # 2>&1: compiler errors go to stdout so we read one stream.
        # "test -x": the exit status is whether the program binary was created.
        command = (
            f"ulimit -t {COMPILE_TIME_LIMIT_SECONDS}; "
            f"{self.config.compile_command} 2>&1; test -x {WORKSPACE}/main"
        )
        outcome = self._run_container(
            command,
            stdin=None,
            wall_seconds=COMPILE_TIME_LIMIT_SECONDS,
            memory_mb=COMPILE_MEMORY_MB,
            tmpfs_mb=COMPILE_TMPFS_MB,
            volume_mode="rw",  # The compiler writes /workspace/main.
            stdout_limit=COMPILE_OUTPUT_BYTES,
            stop_at_output_limit=False,  # Keep compiling; just keep the first 10 KB of messages.
        )
        output = outcome.stdout[:COMPILE_OUTPUT_BYTES].decode("utf-8", errors="replace")
        if outcome.timed_out:
            return CompileResult(False, output + f"\nCompilation took longer than {COMPILE_TIME_LIMIT_SECONDS} seconds.")
        if outcome.oom_killed:
            return CompileResult(False, output + "\nThe compiler ran out of memory.")
        return CompileResult(ok=outcome.exit_code == 0, output=output)

    # --- Running -----------------------------------------------------------------

    def run(self, stdin_text):
        """Run the program once with `stdin_text` as its input."""
        # CPU time limit (whole seconds) as a second guard next to the wall clock.
        cpu_seconds = math.ceil(self.time_limit_ms / 1000) + 1
        # "env -i": the program gets NO environment variables except PATH.
        command = f"ulimit -t {cpu_seconds}; exec env -i PATH={SAFE_PATH} {self.config.run_command}"
        return self._run_container(
            command,
            stdin=stdin_text.encode("utf-8"),
            wall_seconds=self.time_limit_ms / 1000 + WALL_GRACE_SECONDS,
            memory_mb=self.memory_limit_mb,
            tmpfs_mb=RUN_TMPFS_MB,
            volume_mode="ro",  # The program cannot change its own files.
            stdout_limit=MAX_OUTPUT_BYTES,
            stop_at_output_limit=True,
        )

    def _container_options(self, volume_mode, memory_mb, tmpfs_mb):
        """The security settings used for every compile and run container."""
        return {
            "image": self.config.image,
            "user": RUNNER_USER,  # Never root.
            # No network at all: the program cannot download, upload or attack anything.
            "network_disabled": True,
            "network_mode": "none",
            "read_only": True,  # The container's own files cannot be changed...
            "volumes": {self.volume_name: {"bind": WORKSPACE, "mode": volume_mode}},
            # ...except a small /tmp in memory, where nothing can be executed.
            "tmpfs": {"/tmp": f"rw,noexec,nosuid,nodev,size={tmpfs_mb}m,mode=1777"},
            "cap_drop": ["ALL"],  # No Linux capabilities (no root-like powers).
            "security_opt": ["no-new-privileges"],  # setuid programs cannot raise privileges.
            "pids_limit": PIDS_LIMIT,  # At most 64 processes: no fork bombs.
            "mem_limit": f"{memory_mb}m",
            "memswap_limit": f"{memory_mb}m",  # Same as mem_limit: no swap.
            "nano_cpus": ONE_CPU,  # At most 1 CPU.
            "environment": {"PATH": SAFE_PATH},
            "working_dir": WORKSPACE,
            # A tiny init process as PID 1, so the program gets normal signals
            # (e.g. SIGXCPU at the CPU limit) and the exit code is passed on.
            "init": True,
            # No container logs: output only travels through the attached
            # stream, which we read with a size limit. (Logs could fill the disk.)
            "log_config": LogConfig(type=LogConfig.types.NONE),
            "labels": LABELS,
            "tty": False,
        }

    def _run_container(self, command, *, stdin, wall_seconds, memory_mb, tmpfs_mb, volume_mode,
                       stdout_limit, stop_at_output_limit):
        container = None
        attach = None
        try:
            with _platform_errors("Running the sandbox"):
                container = self.client.containers.create(
                    command=["sh", "-c", command],
                    stdin_open=stdin is not None,  # Docker closes stdin when we finish sending.
                    **self._container_options(volume_mode, memory_mb, tmpfs_mb),
                )
                # Attach BEFORE starting, so no output can be missed.
                attach = self.client.api.attach_socket(
                    container.id,
                    params={"stdin": int(stdin is not None), "stdout": 1, "stderr": 1, "stream": 1},
                )
                connection = getattr(attach, "_sock", attach)  # The raw socket.

                container.start()
                started = time.monotonic()

                if stdin is not None:
                    # Send the input in a separate thread, so a program that does
                    # not read its input cannot block us from reading its output.
                    threading.Thread(target=_send_stdin, args=(connection, stdin), daemon=True).start()

                streams = _read_streams(connection, started + wall_seconds, stdout_limit, stop_at_output_limit)
                # How long it had run when we decided (it is killed right after).
                decided_ms = int((time.monotonic() - started) * 1000)

                if streams.timed_out or (streams.output_exceeded and stop_at_output_limit):
                    # FIX (OLE/TLE ended as IE, sandbox left running):
                    # Once we stop reading, the program blocks writing to a
                    # full pipe and Docker cannot finish copying its output to
                    # our still-open attach connection, so "kill" and "remove"
                    # hung until the 60 s read timeout -> RunnerError -> IE,
                    # and the container stayed alive. So:
                    # 1. FIRST shut down the attach connection (unblocks Docker),
                    _close_attach(attach)
                    attach = None
                    # 2. THEN kill it, with a short timeout (fallback: force remove).
                    if not _stop_container(self.control_client, container.id):
                        raise RunnerError(f"Could not stop sandbox container {container.id[:12]}.")
                    # 3. The verdict (TLE / OLE) is already decided: problems
                    #    reading the final state must not turn it into IE.
                    return self._outcome_after_kill(container.id, streams, decided_ms)

                container.wait(timeout=30)
                container.reload()
                state = container.attrs["State"]
                time_ms = _docker_run_time_ms(state)
                if time_ms is None:
                    time_ms = int((time.monotonic() - started) * 1000)

                return RunOutcome(
                    stdout=bytes(streams.stdout),
                    stderr=bytes(streams.stderr),
                    exit_code=state.get("ExitCode"),
                    time_ms=time_ms,
                    timed_out=streams.timed_out,
                    oom_killed=bool(state.get("OOMKilled")),
                    output_exceeded=streams.output_exceeded,
                )
        finally:
            # FIX: always close the attach connection FIRST (so Docker is not
            # blocked on it), then force-remove the container with the
            # short-timeout client. Neither step raises or hangs.
            _close_attach(attach)
            if container is not None:
                _remove_container(self.control_client, container.id)

    def _outcome_after_kill(self, container_id, streams, decided_ms):
        """
        The outcome of a program we killed for time or output.

        FIX: the container may already be gone (force-removed as the fallback)
        or Docker may be slow. Then the exit code is unknown, but the verdict
        does not need it: timed_out / output_exceeded decide TLE / OLE.
        """
        state = {}
        try:
            self.control_client.api.wait(container_id, timeout=CONTROL_TIMEOUT_SECONDS)
            state = self.control_client.api.inspect_container(container_id)["State"]
        except docker.errors.NotFound:
            pass  # Removed by the fallback in _stop_container.
        except Exception as error:
            logger.warning("Could not read the state of killed sandbox container %s: %s", container_id[:12], error)

        time_ms = _docker_run_time_ms(state) if state else None
        # Time spent by Docker AFTER we decided to kill it is not the
        # program's time; it must not turn an OLE into a TLE.
        time_ms = decided_ms if time_ms is None else min(time_ms, decided_ms)

        return RunOutcome(
            stdout=bytes(streams.stdout),
            stderr=bytes(streams.stderr),
            exit_code=state.get("ExitCode") if state else None,
            time_ms=time_ms,
            timed_out=streams.timed_out,
            oom_killed=bool(state.get("OOMKilled")),
            output_exceeded=streams.output_exceeded,
        )


# --- Helpers ---------------------------------------------------------------------

def _source_tar(filename, code):
    """A tar archive holding one file, owned by the runner user (uid 10001)."""
    data = code.encode("utf-8")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo(name=filename)
        info.size = len(data)
        info.mode = 0o644
        info.uid = info.gid = RUNNER_UID
        info.mtime = int(time.time())
        tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _send_stdin(connection, data):
    try:
        if data:
            connection.sendall(data)
        # Close our sending side: the program sees end-of-file on stdin.
        connection.shutdown(socket.SHUT_WR)
    except OSError:
        pass  # The program ended (or was killed) before reading everything: not an error.


def _read_streams(connection, deadline, stdout_limit, stop_at_output_limit):
    """
    Read the program's stdout and stderr until it ends or the deadline passes.

    SECURITY: at most stdout_limit + 1 bytes of stdout are ever kept in memory,
    so a program printing forever cannot use up the worker's memory.
    """
    streams = _Streams()
    pending = bytearray()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            streams.timed_out = True
            return streams
        connection.settimeout(remaining)
        try:
            chunk = connection.recv(64 * 1024)
        except TimeoutError:  # socket.timeout
            streams.timed_out = True
            return streams
        if not chunk:
            return streams  # The container has finished.

        pending += chunk
        # Each frame: [stream type, 0, 0, 0, size as 4 bytes] followed by `size` bytes.
        while len(pending) >= 8:
            size = int.from_bytes(pending[4:8], "big")
            if len(pending) < 8 + size:
                break  # Wait for the rest of this frame.
            stream_type = pending[0]
            payload = bytes(pending[8:8 + size])
            del pending[:8 + size]

            if stream_type == STDOUT_STREAM:
                room = stdout_limit + 1 - len(streams.stdout)
                if room > 0:
                    streams.stdout += payload[:room]
                if len(streams.stdout) > stdout_limit:
                    streams.output_exceeded = True
                    if stop_at_output_limit:
                        return streams
            elif stream_type == STDERR_STREAM:
                room = MAX_STDERR_BYTES - len(streams.stderr)
                if room > 0:
                    streams.stderr += payload[:room]


def _close_attach(attach):
    """
    Shut down and close the attach connection. Never raises.

    shutdown() closes the connection at once, even while other objects (the
    HTTP response, the stdin thread) still hold a reference to the socket;
    close() alone would leave it open until the last reference is closed.
    """
    if attach is None:
        return
    connection = getattr(attach, "_sock", attach)  # The raw socket.
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except Exception:
        pass  # Already closed.
    for item in (connection, attach):
        try:
            item.close()
        except Exception:
            pass


def _stop_container(client, container_id):
    """
    Kill the container; if that fails or times out, force-remove it.
    `client` must be the short-timeout client.
    Returns True when the container is no longer running (stopped or gone).
    """
    short_id = container_id[:12]
    try:
        client.api.kill(container_id)
        return True
    except docker.errors.NotFound:
        return True  # Already gone.
    except docker.errors.APIError as error:
        if error.status_code == 409:
            return True  # It had already stopped.
        logger.warning("Killing sandbox container %s failed: %s", short_id, error)
    except Exception as error:  # e.g. requests ReadTimeout.
        logger.warning("Killing sandbox container %s failed: %s", short_id, error)

    # Fallback: force remove (kills it too).
    try:
        client.api.remove_container(container_id, force=True)
        return True
    except docker.errors.NotFound:
        return True
    except Exception as error:
        logger.warning("Force-removing sandbox container %s failed: %s", short_id, error)

    # Both failed: it may still have stopped in the meantime.
    try:
        return not client.api.inspect_container(container_id)["State"].get("Running")
    except docker.errors.NotFound:
        return True
    except Exception as error:
        logger.error("Sandbox container %s may still be running: %s", short_id, error)
        return False


def _remove_container(client, container_id):
    """Force-remove a container (`client` = the short-timeout client). Never raises."""
    try:
        client.api.remove_container(container_id, force=True)
    except docker.errors.NotFound:
        pass
    except Exception:
        logger.exception("Could not remove sandbox container %s", container_id[:12])


def _parse_docker_time(value):
    """Docker times look like 2026-12-17T10:00:00.123456789Z (nanoseconds)."""
    if not value or value.startswith("0001-"):
        return None
    main, _, fraction = value.rstrip("Z").partition(".")
    fraction = fraction.split("+")[0]
    try:
        moment = datetime.strptime(main, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    microseconds = int((fraction + "000000")[:6]) if fraction.isdigit() else 0
    return moment.replace(microsecond=microseconds)


def _docker_run_time_ms(state):
    """How long the process ran, from Docker's start and finish times (None if unknown)."""
    started = _parse_docker_time(state.get("StartedAt"))
    finished = _parse_docker_time(state.get("FinishedAt"))
    if started is None or finished is None or finished < started:
        return None
    return int((finished - started).total_seconds() * 1000)


# --- Safety net: leftover sandbox objects -------------------------------------------

_ISO_TIME = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?$")


def _parse_volume_time(value):
    """Volume CreatedAt, e.g. 2026-12-17T10:00:00.123456789Z or ...+05:00 -> aware datetime (or None)."""
    match = _ISO_TIME.match(value or "")
    if not match:
        return None
    main, fraction, zone = match.groups()
    fraction = (fraction or "")[:6].ljust(6, "0")
    zone = "+00:00" if zone in (None, "Z") else zone
    try:
        return datetime.fromisoformat(f"{main}.{fraction}{zone}")
    except ValueError:
        return None


def cleanup_leftover_sandboxes(container_age_seconds=LEFTOVER_CONTAINER_AGE_SECONDS,
                               volume_age_seconds=LEFTOVER_VOLUME_AGE_SECONDS):
    """
    Safety net: force-remove sandbox containers and volumes (label
    codearena=sandbox) older than the given ages, e.g. left behind by a
    crashed worker or a Docker call that hung.

    Returns (containers removed, volumes removed). Never raises: if Docker
    cannot be reached (e.g. in the web container) it logs and returns (0, 0).
    Uses only short timeouts, so it never hangs for long.
    """
    label_filter = {"label": [f"{key}={value}" for key, value in LABELS.items()]}
    removed_containers = removed_volumes = 0
    try:
        client = docker.from_env(timeout=CONTROL_TIMEOUT_SECONDS)
    except Exception as error:
        logger.warning("Sandbox cleanup skipped, Docker is not reachable: %s", error)
        return 0, 0

    try:
        now = time.time()
        try:
            containers = client.api.containers(all=True, filters=label_filter)
        except Exception as error:
            logger.warning("Sandbox cleanup: could not list containers: %s", error)
            containers = []
        for item in containers:
            if now - item.get("Created", now) < container_age_seconds:
                continue
            try:
                client.api.remove_container(item["Id"], force=True)
                removed_containers += 1
            except docker.errors.NotFound:
                pass
            except Exception as error:
                logger.warning("Sandbox cleanup: could not remove container %s: %s", item["Id"][:12], error)

        try:
            volumes = client.api.volumes(filters=label_filter).get("Volumes") or []
        except Exception as error:
            logger.warning("Sandbox cleanup: could not list volumes: %s", error)
            volumes = []
        now_utc = datetime.now(timezone.utc)
        for item in volumes:
            created = _parse_volume_time(item.get("CreatedAt"))
            if created is None or (now_utc - created).total_seconds() < volume_age_seconds:
                continue  # Too new (or age unknown): it may still be in use.
            try:
                client.api.remove_volume(item["Name"], force=True)
                removed_volumes += 1
            except docker.errors.NotFound:
                pass
            except Exception as error:
                logger.warning("Sandbox cleanup: could not remove volume %s: %s", item["Name"], error)
    finally:
        try:
            client.close()
        except Exception:
            pass

    logger.info(
        "Sandbox cleanup: removed %d leftover container(s) and %d leftover volume(s).",
        removed_containers, removed_volumes,
    )
    return removed_containers, removed_volumes
