# Kaynak: AeroTizen cli/src/aerotizen/sdb.py (MIT, (c) 2026 Hamza El Alaoui); yalniz kurulum icin gereken kisim birakildi.
"""Minimal pure-Python client for Samsung's Smart Development Bridge (sdb).


sdb is a fork of Android's adb wire protocol. Talking to the TV directly over
TCP 26101 means no Tizen Studio, no x86-only binaries and no local sdb server.
Protocol details follow Samsung's sdb and the MIT-licensed TizenSdb.Core client.

Retail TVs only accept a handful of shell verbs ("0 vd_applist",
"0 vd_appuninstall <appid>", "0 was_execute <appid>", "0 getduid", ...) and
only from the Host PC IP set in the TV's Developer Mode dialog.
"""

import re
import socket
import struct
import time

PORT = 26101
VERSION = 0x01000000
MAX_DATA = 256 * 1024
UNINSTALL_FAILURE = re.compile(
    r"\b(?:fail(?:ed|ure)?|can\s*not|denied|not (?:allowed|permitted)|1009)\b", re.IGNORECASE
)

CNXN, AUTH, OPEN, OKAY, WRTE, CLSE = (
    struct.unpack("<I", c)[0] for c in (b"CNXN", b"AUTH", b"OPEN", b"OKAY", b"WRTE", b"CLSE")
)
NAMES = {CNXN: "CNXN", AUTH: "AUTH", OPEN: "OPEN", OKAY: "OKAY", WRTE: "WRTE", CLSE: "CLSE"}


class SdbError(Exception):
    pass


def uninstall_failure_line(reply):
    return next((line.strip() for line in reply.splitlines() if UNINSTALL_FAILURE.search(line)), "")


class Sdb:
    def __init__(self, host, port=PORT, timeout=15, *, source_address=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.source_address = source_address
        self.sock = None
        self.banner = ""
        self.max_data = 4096
        self._next_id = 1

    # -- framing -------------------------------------------------------------
    def _send(self, cmd, arg0, arg1, payload=b""):
        header = struct.pack(
            "<6I", cmd, arg0, arg1, len(payload), sum(payload) & 0xFFFFFFFF, cmd ^ 0xFFFFFFFF
        )
        self.sock.sendall(header + payload)

    def _recv_exact(self, n, deadline=None):
        buf = b""
        while len(buf) < n:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SdbError("SDB request deadline exceeded")
                self.sock.settimeout(remaining)
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise SdbError("connection closed by TV")
            buf += chunk
        return buf

    def _recv(self, deadline=None, max_frame=None):
        cmd, arg0, arg1, length, _checksum, magic = struct.unpack("<6I", self._recv_exact(24, deadline))
        if max_frame is not None and length > max_frame:
            raise SdbError("SDB frame size limit exceeded")
        if magic != cmd ^ 0xFFFFFFFF:
            raise SdbError(f"bad frame magic for {cmd:#x}")
        return cmd, arg0, arg1, self._recv_exact(length, deadline) if length else b""

    # -- session -------------------------------------------------------------
    def connect(self, attempts=3):
        # The TV sometimes resets a handshake that arrives right after a previous
        # session closed; a short retry gets through.
        for attempt in range(attempts):
            try:
                return self._connect_once()
            except (SdbError, OSError) as e:
                self.close()
                if attempt == attempts - 1:
                    if isinstance(e, SdbError):
                        raise
                    raise SdbError(str(e)) from e
                time.sleep(2)

    def _connect_once(self):
        try:
            options = {"source_address": (self.source_address, 0)} if self.source_address else {}
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout, **options)
        except OSError as e:
            raise SdbError(
                f"cannot reach {self.host}:{self.port} ({e}). "
                "Is Developer Mode on, with this computer's IP, and was the TV restarted?"
            ) from e
        self._send(CNXN, VERSION, MAX_DATA, b"host::aerotizen\0")
        try:
            cmd, _arg0, arg1, payload = self._recv()
        except (SdbError, OSError) as e:
            raise SdbError(
                "TV closed the connection during handshake. Usually the Developer Mode "
                "Host PC IP doesn't match this computer, or the TV wasn't restarted."
            ) from e
        if cmd == AUTH:
            raise SdbError("TV asked for key authentication, which this client doesn't support yet.")
        if cmd != CNXN:
            raise SdbError(f"unexpected handshake reply {NAMES.get(cmd, hex(cmd))}")
        self.max_data = min(MAX_DATA, arg1 or MAX_DATA)
        self.banner = payload.decode(errors="replace").strip("\0")
        return self

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None

    def __enter__(self):
        # `with Sdb(host).connect() as s` must not open a second session; the TV allows one.
        return self if self.sock else self.connect()

    def __exit__(self, *exc):
        self.close()

    # -- services ------------------------------------------------------------
    def service(self, name):
        """Open a stream to `name` (e.g. "shell:0 vd_applist") and return all output."""
        return self._service(name)

    def _service(self, name, deadline=None, max_output=None):
        local_id = self._next_id
        self._next_id += 1
        self._send(OPEN, local_id, 0, name.encode() + b"\0")
        out = bytearray()
        remote_id = None
        while True:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SdbError("SDB command deadline exceeded")
                self.sock.settimeout(remaining)
            cmd, arg0, arg1, payload = self._recv()
            if arg1 != local_id:
                continue
            if cmd == OKAY:
                remote_id = arg0
            elif cmd == WRTE:
                out += payload
                if max_output is not None and len(out) > max_output:
                    raise SdbError("SDB command output limit exceeded")
                self._send(OKAY, local_id, arg0)
            elif cmd == CLSE:
                if remote_id is not None:
                    self._send(CLSE, local_id, arg0)
                return out.decode(errors="replace")

    def push(self, data, remote_path):
        """Upload bytes to remote_path using the adb-style sync protocol."""
        local_id = self._next_id
        self._next_id += 1
        self._send(OPEN, local_id, 0, b"sync:\0")
        remote_id = None
        while remote_id is None:
            cmd, arg0, arg1, _payload = self._recv()
            if arg1 != local_id:
                continue
            if cmd == CLSE:
                raise SdbError("TV refused the file transfer")
            if cmd == OKAY:
                remote_id = arg0

        def write(chunk):
            self._send(WRTE, local_id, remote_id, chunk)
            while True:  # each WRTE must be acknowledged before the next
                cmd, _arg0, arg1, _p = self._recv()
                if arg1 == local_id and cmd == OKAY:
                    return
                if arg1 == local_id and cmd == CLSE:
                    raise SdbError("TV closed the file transfer")

        def packet(tag, payload):
            return tag + struct.pack("<I", len(payload)) + payload

        path = remote_path.encode()
        write(packet(b"SEND", path))
        for i in range(0, len(data), 64 * 1024):
            write(packet(b"DATA", data[i : i + 64 * 1024]))
        write(packet(b"DONE", struct.pack("<I", int(time.time()))))

        reply = b""
        while len(reply) < 8:
            cmd, arg0, arg1, payload = self._recv()
            if arg1 != local_id:
                continue
            if cmd == WRTE:
                reply += payload
                self._send(OKAY, local_id, arg0)
            elif cmd == CLSE:
                break
        self._send(CLSE, local_id, remote_id)
        if reply[:4] != b"OKAY":
            raise SdbError(f"upload failed: {reply[8:].decode(errors='replace') or reply!r}")

    def install(self, app_id, wgt_bytes, tool_path):
        remote = f"{tool_path}/{app_id.split('.')[0]}.wgt"
        self.push(wgt_bytes, remote)
        return self.shell(f"0 vd_appinstall {app_id} {remote}")
    def shell(self, command):
        return self.service(f"shell:{command}")

    def capability(self):
        caps = {}
        for line in self.service("capability:").splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                caps[key.strip(" \x00�")] = value.strip()
        return caps

    def applist(self):
        return self.shell("0 vd_applist")

    def uninstall(self, app_id):
        """Remove the package that owns app_id. The TV expects the app ID, not the package ID."""
        return self.shell(f"0 vd_appuninstall {app_id}")

    def launch(self, appid):
        return self.shell(f"0 was_execute {appid}")

    def duid(self):
        return self.shell("0 getduid").strip()
