#!/usr/bin/env python3
"""Satellite Studio V11 local file-protocol client; Python standard library only.

This is an external agent transport, not an AI model or a background service.
Never prints the local session token. See docs/AI-Agent-Guide.md.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid


MAX_REQUEST_BYTES = 131072
SECRET_KEYS = {"token", "session_token", "password", "cookie", "authorization", "access_token", "refresh_token"}


class ClientError(Exception):
    """A credential-free client error suitable for displaying to an operator."""


class ResponseTimeout(ClientError):
    pass


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        raise ClientError("Cannot read a valid local JSON file: " + str(path)) from None


def _atomic_json(path: Path, value, *, max_bytes=None):
    payload = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if max_bytes is not None and len(payload) > max_bytes:
        raise ClientError("Request exceeds the 131072-byte protocol limit.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _local_control() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise ClientError("LOCALAPPDATA is unavailable; pass --session and --client-state explicitly.")
    return Path(local) / "SatelliteStudioV11" / "control"


def _public(value, token=""):
    if isinstance(value, dict):
        return {key: ("[redacted]" if str(key).lower() in SECRET_KEYS else _public(item, token))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_public(item, token) for item in value]
    if isinstance(value, str) and token:
        return value.replace(token, "[redacted]")
    return value


def _client_id(explicit, state_file: Path):
    if explicit is not None:
        identity = explicit
    elif state_file.exists():
        state = _load_json(state_file)
        identity = state.get("client_id") if isinstance(state, dict) else None
    else:
        identity = "agent_" + uuid.uuid4().hex
        _atomic_json(state_file, {"client_id": identity})
    if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identity):
        raise ClientError("client_id must contain 1-64 ASCII letters, digits, underscores or hyphens.")
    return identity


def _restrict_secret_file(path: Path):
    """Remove inherited file access before writing any secret bytes."""
    if os.name != "nt":
        path.chmod(0o600)
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    security.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    token_handle = wintypes.HANDLE()
    sid_string = wintypes.LPWSTR()
    try:
        if not security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token_handle)):
            raise ClientError("Cannot protect the temporary credential file.")
        size = wintypes.DWORD()
        security.GetTokenInformation(token_handle, 1, None, 0, ctypes.byref(size))
        if not size.value:
            raise ClientError("Cannot inspect the current Windows user identity.")
        information = ctypes.create_string_buffer(size.value)
        if not security.GetTokenInformation(token_handle, 1, information, size, ctypes.byref(size)):
            raise ClientError("Cannot inspect the current Windows user identity.")
        sid_pointer = ctypes.cast(information, ctypes.POINTER(ctypes.c_void_p))[0]
        if not security.ConvertSidToStringSidW(sid_pointer, ctypes.byref(sid_string)):
            raise ClientError("Cannot inspect the current Windows user identity.")
        # The new file is still empty. Grant only the current SID before writing
        # key bytes; never place the key in subprocess arguments or output.
        try:
            result = subprocess.run(["icacls.exe", str(path), "/inheritance:r", "/grant:r", "*" + sid_string.value + ":(F)"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=10, creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        except (OSError, subprocess.SubprocessError):
            raise ClientError("Cannot restrict temporary credential-file permissions.") from None
        if result.returncode:
            raise ClientError("Cannot restrict temporary credential-file permissions.")
    finally:
        if sid_string:
            kernel.LocalFree(ctypes.cast(sid_string, ctypes.c_void_p))
        if token_handle:
            kernel.CloseHandle(token_handle)


class StudioClient:
    """One request at a time; connection and lease renewal remain explicit.

    Recreate the client after a Studio restart or control enable/disable. A timed
    out mutation is not retried: it may already have happened in the real UI.
    """

    def __init__(self, *, session_file=None, discovery_file=None, client_id=None,
                 client_state=None, timeout=30.0):
        if not 0 < timeout <= 3600:
            raise ClientError("Timeout must be greater than zero and at most 3600 seconds.")
        self.timeout = float(timeout)
        if session_file is not None:
            self.session_file = Path(session_file).expanduser().resolve()
        else:
            discovery_path = Path(discovery_file).expanduser().resolve() if discovery_file else _local_control() / "discovery.json"
            discovery = _load_json(discovery_path)
            if not isinstance(discovery, dict) or not isinstance(discovery.get("session_file"), str):
                raise ClientError("Discovery has no session_file. Open Studio V8 and enable AI connection.")
            located = Path(discovery["session_file"]).expanduser()
            self.session_file = (located if located.is_absolute() else discovery_path.parent / located).resolve()
        self.session = _load_json(self.session_file)
        if not isinstance(self.session, dict) or not isinstance(self.session.get("token"), str) or not self.session["token"]:
            raise ClientError("Session has no local credential. Reconnect through Studio V8.")
        self._token = self.session["token"]
        state_parent = (self.session_file.parent.parent.parent
                        if self.session_file.parent.parent.name == "sessions" else self.session_file.parent)
        state_file = Path(client_state).expanduser().resolve() if client_state else state_parent / "agent_client.json"
        self.client_id = _client_id(client_id, state_file)
        self.requests = self._session_directory("requests_dir", "requests")
        self.responses = self._session_directory("responses_dir", "responses")

    def _session_directory(self, key, fallback):
        raw = self.session.get(key, fallback)
        if not isinstance(raw, str):
            raise ClientError("Invalid local session directory metadata.")
        directory = Path(raw).expanduser()
        directory = (directory if directory.is_absolute() else self.session_file.parent / directory).resolve()
        if directory.parent != self.session_file.parent.resolve() or directory.name != fallback:
            raise ClientError("Request/response directories must belong to the selected session endpoint.")
        return directory

    def discovery(self):
        """Metadata only. A discovery file is not proof of a live connection."""
        return _public({"session_file": str(self.session_file), "client_id": self.client_id,
                        "session": self.session, "liveness_verified": False}, self._token)

    def request(self, command, args=None):
        if not isinstance(command, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", command):
            raise ClientError("Invalid command name.")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ClientError("Command arguments must be a JSON object.")
        if not self.requests.is_dir() or not self.responses.is_dir():
            raise ClientError("Session endpoint is missing. Open Studio V8 and rediscover it.")
        request_id = uuid.uuid4().hex
        request = {"id": request_id, "token": self._token, "client_id": self.client_id,
                   "command": command, "args": args}
        request_file = self.requests / (request_id + ".json")
        response_file = self.responses / (request_id + ".json")
        _atomic_json(request_file, request, max_bytes=MAX_REQUEST_BYTES)
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if response_file.is_file():
                response = _load_json(response_file)
                if not isinstance(response, dict) or response.get("id") != request_id or type(response.get("ok")) is not bool:
                    raise ClientError("Invalid response envelope for request " + request_id + ".")
                return _public(response, self._token)
            time.sleep(min(0.02, max(0, deadline - time.monotonic())))
        raise ResponseTimeout("No response for request " + request_id + ". Outcome is unknown; do not repeat a mutation. "
                              "Inspect Studio status, catalog and " + str(response_file) + " first.")

    def set_key(self, provider, secret):
        """Pass a one-use local file, never the key, through request JSON."""
        if provider not in ("vworld", "google"):
            raise ClientError("Supported key providers are vworld and google.")
        if not isinstance(secret, str):
            raise ClientError("Credential input must be text.")
        secret = secret.strip("\r\n")
        payload = secret.encode("utf-8")
        if not 1 <= len(payload) <= 4096 or any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in secret):
            raise ClientError("Key must be 1-4096 UTF-8 bytes without whitespace or control characters.")
        folder = self.session_file.parent / "secrets"
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or folder.resolve() != folder:
            raise ClientError("The session credential directory must not be a link.")
        path = folder / (uuid.uuid4().hex + ".txt")
        descriptor = None
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            _restrict_secret_file(path)
            with os.fdopen(descriptor, "wb") as stream:
                descriptor = None
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            response = self.request("set_api_key", {"provider": provider, "secret_file": str(path)})
            return _public(response, secret)
        finally:
            if descriptor is not None:
                os.close(descriptor)
            # The server consumes the file before persisting the key. Also clean
            # up on rejection, interruption or timeout if it was not consumed.
            path.unlink(missing_ok=True)

    def watch(self, *, name="External agent", interval=2.0, duration=None):
        """Foreground observation transport; no model, daemon or workflow actions."""
        if not 1 <= interval <= 10:
            raise ClientError("Watch interval must be between 1 and 10 seconds.")
        if duration is not None and not 0 < duration < float("inf"):
            raise ClientError("Watch duration must be finite and greater than zero.")
        def emit(event, **values):
            print(json.dumps(_public({"event": event, **values}, self._token), ensure_ascii=False, allow_nan=False), flush=True)
        def require(response):
            if not response.get("ok"):
                raise ClientError(str(response.get("error") or "Studio rejected a watch request."))
            return response.get("result") or {}
        claimed = False
        last_status = None
        last_log = None
        cursor = 0
        exit_code = 0
        try:
            claim = require(self.request("agent_connect", {"client_id": self.client_id, "name": name}))
            claimed = True
            require(self.request("set_agent_mode", {"mode": "observe"}))
            emit("connected", client_id=self.client_id, mode="observe", result=claim)
            description = require(self.request("describe"))
            commands = description.get("commands") or {}
            has_history = "ui_history" in commands
            has_run_log = "read_run_log" in commands
            started = time.monotonic()
            next_heartbeat = started
            next_poll = started
            stop_at = started + duration if duration is not None else float("inf")
            while time.monotonic() < stop_at:
                now = time.monotonic()
                if now >= next_heartbeat:
                    require(self.request("heartbeat"))
                    next_heartbeat = time.monotonic() + 15.0
                if now >= next_poll:
                    current = require(self.request("status"))
                    comparable = dict(current)
                    connection = dict(comparable.get("agent_connection") or {})
                    # Lease countdowns are not meaningful application changes.
                    for key in ("seconds_remaining", "last_seen", "lease_expires", "heartbeat_at"):
                        connection.pop(key, None)
                    comparable["agent_connection"] = connection
                    encoded = json.dumps(comparable, ensure_ascii=False, sort_keys=True)
                    if encoded != last_status:
                        emit("status", result=current)
                        last_status = encoded
                    if has_history:
                        history = require(self.request("ui_history", {"after": cursor, "limit": 200}))
                        retained_from = history.get("retained_from", 0)
                        if isinstance(retained_from, int) and retained_from > cursor + 1:
                            emit("history_gap", after=cursor, retained_from=retained_from,
                                 detail="Earlier in-app events are no longer retained; do not infer missing user steps.")
                        if history.get("events"):
                            emit("activity", result=history)
                        cursor = history.get("cursor", cursor)
                    if has_run_log:
                        log = require(self.request("read_run_log", {"limit": 80}))
                        encoded_log = json.dumps(log, ensure_ascii=False, sort_keys=True)
                        if encoded_log != last_log and (log.get("lines") or last_log is not None):
                            emit("run_log", result=log)
                        last_log = encoded_log
                    next_poll = time.monotonic() + interval
                remaining = min(next_poll, next_heartbeat, stop_at) - time.monotonic()
                if remaining > 0:
                    time.sleep(min(remaining, 0.5))
        except KeyboardInterrupt:
            emit("watch_stopped", reason="interrupted")
            exit_code = 130
        finally:
            if claimed:
                try:
                    disconnected = self.request("agent_disconnect")
                    emit("disconnected" if disconnected.get("ok") else "disconnect_rejected", response=disconnected)
                except (ClientError, OSError, ValueError, KeyboardInterrupt):
                    emit("disconnect_unconfirmed", detail="Could not verify release; the server lease expires without further heartbeat.")
        return exit_code


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    endpoint = parser.add_mutually_exclusive_group()
    endpoint.add_argument("--session", help="Explicit per-process session.json path")
    endpoint.add_argument("--discovery", help="Override default discovery.json path")
    parser.add_argument("--client-id", help="Stable ID for this external agent (default: persisted locally)")
    parser.add_argument("--client-state", help="Local JSON identity store for this agent profile")
    parser.add_argument("--timeout", type=float, default=30.0, help="Response timeout in seconds; no automatic retries")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("discover", "status", "connect", "call", "heartbeat", "disconnect", "set-key", "mode", "watch"):
        item = sub.add_parser(name)
        if name != "watch":
            item.add_argument("--save", help="Atomically save the sanitized response as JSON")
        if name == "connect":
            item.add_argument("--name", default="External agent", help="Actual external agent name for the live badge")
        if name == "set-key":
            item.add_argument("--provider", required=True, choices=("vworld", "google"))
            item.add_argument("--secret-stdin", action="store_true", help="Read key from a non-logging stdin channel; otherwise prompt without echo")
        if name == "mode":
            item.add_argument("mode", choices=("observe", "assist"), help="Assist only for the user's requested help; observe is the default")
        if name == "watch":
            item.add_argument("--name", default="External agent")
            item.add_argument("--interval", type=float, default=2.0, help="Observe every 1-10 seconds (default: 2); changes only")
            item.add_argument("--duration", type=float, help="Optional finite watch duration in seconds; otherwise until Ctrl+C")
        if name == "call":
            item.add_argument("command")
            args = item.add_mutually_exclusive_group()
            args.add_argument("--args-file", help="UTF-8 JSON object containing command arguments")
            args.add_argument("--args-json", help="Inline JSON object; prefer --args-file in shells")
    return parser


def main(argv=None):
    options = _parser().parse_args(argv)
    client = None
    try:
        client = StudioClient(session_file=options.session, discovery_file=options.discovery,
                              client_id=options.client_id, client_state=options.client_state, timeout=options.timeout)
        save_option = getattr(options, "save", None)
        target = Path(save_option).expanduser().resolve() if save_option else None
        if target is not None:
            control_root = (client.session_file.parent.parent.parent
                            if client.session_file.parent.parent.name == "sessions" else client.session_file.parent)
            if target.is_relative_to(control_root):
                raise ClientError("Save responses outside the live control directory.")
        if options.action == "discover":
            response = client.discovery()
        elif options.action == "connect":
            response = client.request("agent_connect", {"client_id": client.client_id, "name": options.name})
        elif options.action == "heartbeat":
            response = client.request("heartbeat")
        elif options.action == "disconnect":
            response = client.request("agent_disconnect")
        elif options.action == "status":
            response = client.request("status")
        elif options.action == "mode":
            response = client.request("set_agent_mode", {"mode": options.mode})
        elif options.action == "watch":
            return client.watch(name=options.name, interval=options.interval, duration=options.duration)
        elif options.action == "set-key":
            current = client.request("status")
            connection = (current.get("result") or {}).get("agent_connection") or {}
            if not current.get("ok") or not connection.get("connected") or connection.get("client_id") != client.client_id:
                raise ClientError("Explicitly connect this client before entering an API key.")
            if connection.get("mode") != "assist":
                raise ClientError("Switch to assist mode for the user's requested key update before entering the key.")
            if options.secret_stdin:
                secret = sys.stdin.read(4099)
                if len(secret) == 4099:
                    raise ClientError("Credential input is too long.")
            else:
                if not sys.stdin.isatty():
                    raise ClientError("Interactive key entry requires a terminal; use --secret-stdin only with a non-logging input channel.")
                secret = getpass.getpass("Studio " + options.provider + " API key (hidden): ")
            response = client.set_key(options.provider, secret)
            secret = None
        else:
            args = _load_json(Path(options.args_file)) if options.args_file else json.loads(options.args_json or "{}")
            response = client.request(options.command, args)
        if target is not None:
            _atomic_json(target, response)
        print(json.dumps(response, ensure_ascii=False, indent=2, allow_nan=False))
        return 1 if response.get("ok") is False else 0
    except ResponseTimeout as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except (ClientError, OSError, ValueError, TypeError) as exc:
        message = str(exc) if isinstance(exc, ClientError) else "Client input or local file operation failed (" + type(exc).__name__ + ")."
        print(_public(message, client._token if client else ""), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Any submitted request may still run; inspect status before retrying.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
