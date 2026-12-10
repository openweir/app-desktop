"""One UI per user (docs/ui.md §8).

The first UI holds a lock file in the user's data directory and listens on a local server.
A later one finds the lock taken, asks the first to show its window, or hands it the
install link it was started with (docs/release.md §7), and exits. ``--quit`` asks the
first to quit instead and waits until it has let go of the lock. The lock
decides, not the server: QLockFile notices a lock left by a process that died, and two UIs
started at once cannot both take it.

On Linux a later UI also passes on the token its launcher gave it, with which the first may
bring its window to the front (desktop/activation.py). The line then ends in
``\t<NAME>=<token>`` fields, which nothing else sends: macOS and Windows have no such tokens.

The server's name is derived from the user, the lock's directory and a random key kept beside
the lock (``ui.key``, readable by the user alone), so other data directories (the preview) have
their own and other users cannot work it out ahead of time. A name proves nothing, though:
Windows lists every pipe to every user, and anyone can take a name while this user's UI is not
listening on it (on Linux in a shared /tmp too). So a later UI and ``--quit`` write only to a
server that runs as their own user: on Windows the user in the token of the pipe's server
process, elsewhere the uid of the socket's peer. The first UI likewise reads only from a client
that runs as its user, and finding its name taken, makes a new key and listens on that.
"""

from __future__ import annotations

import ctypes
import getpass
import hashlib
import logging
import os
import re
import secrets
import socket as sockets
import struct
import sys
from collections.abc import Callable, Mapping
from ctypes import wintypes
from functools import partial
from pathlib import Path

from PySide6.QtCore import QDeadlineTimer, QLockFile, QObject, QThread, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from openweir.desktop import activation, windows_identity
from openweir.product import PRODUCT_ID

LOCK_NAME = "ui.lock"
KEY_NAME = "ui.key"
_KEY = re.compile(r"[0-9a-f]{32}")
# One line per connection: show the window, open a link (which shows it too), or quit. The
# first two may carry the launch's tokens, each after a tab.
ACTIVATE = b"activate\n"
OPEN = b"open "
QUIT = b"quit\n"
FIELD = b"\t"
MAX_MESSAGE = 16 * 1024  # a line longer than this is dropped
CONNECT_TIMEOUT_MS = 500
# The first UI takes the lock before it listens; give it this long to start listening.
CONNECT_ATTEMPTS = 6
# Qt's Windows pipes have no buffer: the write completes only when the first UI reads it,
# and closing the socket before then drops the message. The first UI may still be loading
# its window, so wait well past a connection attempt.
DELIVER_TIMEOUT_MS = 5000
# How long ``ask_to_quit`` waits by default for the first UI to go, and how often it looks.
QUIT_TIMEOUT_MS = 10_000
QUIT_POLL_MS = 100

_log = logging.getLogger(__name__)


def server_name(directory: Path, key: str, user: str | None = None) -> str:
    """Unique per user, data directory and ``key``, the directory's ``ui.key``."""
    user = getpass.getuser() if user is None else user
    digest = hashlib.sha256(f"{user}\0{directory.resolve()}\0{key}".encode()).hexdigest()
    return f"{PRODUCT_ID}-{digest[:32]}"


def read_key(directory: Path) -> str | None:
    """The key the first UI's server is named with; None while there is none."""
    try:
        key = (directory / KEY_NAME).read_text(encoding="ascii").strip()
    except OSError, UnicodeError:
        return None
    return key if _KEY.fullmatch(key) else None


def _own_key(directory: Path) -> str:
    """The key, made when there is none or it is damaged. Only the UI holding the lock calls
    this, so nothing else writes it meanwhile; a UI asking reads it again on every attempt.
    Readable by this user alone: mode 0600, and on Windows the data directory's own ACL in the
    user's profile."""
    key = read_key(directory)
    return key if key is not None else _new_key(directory)


def _new_key(directory: Path) -> str:
    """A new key in place of the one there, which a later UI reads on its next attempt."""
    key = secrets.token_hex(16)
    path = directory / KEY_NAME
    part = path.with_name(KEY_NAME + ".part")
    part.unlink(missing_ok=True)
    descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as file:
        file.write(key + "\n")
    os.replace(part, path)
    return key


def _serves_this_user(socket: QLocalSocket) -> bool:
    """Whether the server ``socket`` is connected to runs as this process's user."""
    descriptor = socket.socketDescriptor()
    if descriptor == -1:
        return False
    if sys.platform == "win32":
        return _pipe_server_is_this_user(descriptor)
    return _peer_uid(descriptor) == os.geteuid()


def _client_is_this_user(socket: QLocalSocket) -> bool:
    """Whether the process that connected to this UI's server runs as this process's user."""
    descriptor = socket.socketDescriptor()
    if descriptor == -1:
        return False
    if sys.platform == "win32":
        return _pipe_process_is_this_user(_pipe_client_pid(descriptor))
    return _peer_uid(descriptor) == os.geteuid()


def _pipe_server_is_this_user(handle: int) -> bool:
    return _pipe_process_is_this_user(_pipe_server_pid(handle))


def _pipe_process_is_this_user(pid: int | None) -> bool:
    """The kernel names the process at the pipe's other end, and that process's token its
    user; another user's process does not let this one read its token, which counts as not."""
    user = windows_identity.current_sid()
    return pid is not None and bool(user) and windows_identity.process_sid(pid) == user


def _pipe_server_pid(handle: int) -> int | None:
    """The process serving the named pipe ``handle``; None when the kernel does not say."""
    return _pipe_pid(handle, "GetNamedPipeServerProcessId")


def _pipe_client_pid(handle: int) -> int | None:
    """The process that connected to the named pipe ``handle``."""
    return _pipe_pid(handle, "GetNamedPipeClientProcessId")


def _pipe_pid(handle: int, function: str) -> int | None:
    if sys.platform != "win32":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    call = getattr(kernel, function)
    call.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG))
    call.restype = wintypes.BOOL
    pid = wintypes.ULONG()
    if not call(handle, ctypes.byref(pid)):
        return None
    return pid.value


def _served(name: str) -> bool:
    """Whether a process listens on ``name`` already."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    served = socket.waitForConnected(CONNECT_TIMEOUT_MS)
    socket.abort()
    return served


def _peer_uid(descriptor: int) -> int | None:
    """The uid of the process at the other end of the Unix socket ``descriptor``; the
    server's as it listened. None when the system does not say."""
    if sys.platform == "win32":
        return None
    try:
        if sys.platform == "linux":
            with sockets.fromfd(descriptor, sockets.AF_UNIX, sockets.SOCK_STREAM) as peer:
                credentials = peer.getsockopt(
                    sockets.SOL_SOCKET, sockets.SO_PEERCRED, struct.calcsize("3i")
                )
            _pid, uid, _gid = struct.unpack("3i", credentials)
            return uid
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib" if sys.platform == "darwin" else None)
        peer_uid, peer_gid = ctypes.c_uint32(), ctypes.c_uint32()
        if libc.getpeereid(descriptor, ctypes.byref(peer_uid), ctypes.byref(peer_gid)) != 0:
            return None
        return peer_uid.value
    except OSError:
        return None


def _allow_foreground() -> None:
    """Let the first UI bring its window to the front. Windows only lets the foreground
    process do that, and this one is: the user just started it."""
    if sys.platform == "win32":
        asfw_any = -1
        ctypes.windll.user32.AllowSetForegroundWindow(asfw_any)


def message(link: str | None, tokens: Mapping[str, str] | None = None) -> bytes:
    """What a later UI sends: ``activate``, or ``open <link>``, with the ``tokens`` it was
    launched with (activation.launch_tokens) as ``\t<NAME>=<token>`` fields."""
    if link is None:
        line = ACTIVATE.removesuffix(b"\n")
    else:
        # A link has no line breaks or tabs; were it given some, they go.
        line = OPEN + re.sub(r"[\r\n\t]", "", link).encode()
    for name, token in (tokens or {}).items():
        if name in activation.TOKEN_NAMES and activation.valid(token):
            line += FIELD + f"{name}={token}".encode("ascii")
    return line + b"\n"


def _tokens(fields: list[bytes]) -> dict[str, str]:
    """The tokens in a line's ``NAME=token`` fields; others are left out."""
    tokens: dict[str, str] = {}
    for field in fields:
        name, _, token = field.decode("ascii", "replace").partition("=")
        if name in activation.TOKEN_NAMES and activation.valid(token):
            tokens[name] = token
    return tokens


def ask_to_quit(directory: Path, timeout_ms: int = QUIT_TIMEOUT_MS) -> bool:
    """Ask the UI running for this user and ``directory`` to quit, and wait until it has
    let go of its lock. True when no UI runs any more, False when one still does after
    ``timeout_ms``. Creates nothing when none runs."""
    path = directory / LOCK_NAME
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)
    deadline = QDeadlineTimer(timeout_ms)
    asked = False
    while not _released(lock, path):
        if deadline.hasExpired():
            return False
        if asked:
            QThread.msleep(QUIT_POLL_MS)
        else:
            # On Windows the write waits for the first UI to read it, which it does only
            # once it is idle; give it all the time there is.
            remaining = max(deadline.remainingTime(), 0)
            asked = _send(directory, QUIT, CONNECT_ATTEMPTS, remaining)
    return True


def _released(lock: QLockFile, path: Path) -> bool:
    """Whether no UI holds the lock; takes it for a moment to find out, as a lock whose
    process is gone only counts as free once taken."""
    if not path.exists():
        return True
    if lock.tryLock(0):
        lock.unlock()
        return True
    return False


def _send(directory: Path, line: bytes, attempts: int, deliver_ms: int) -> bool:
    """Connect to the first UI for ``directory`` and write ``line``; True once it was
    written. A server that runs as another user gets nothing: the line can carry an install
    link with a subscription's token."""
    for attempt in range(attempts):
        if attempt:
            QThread.msleep(CONNECT_TIMEOUT_MS)
        key = read_key(directory)
        if key is None:
            continue  # the first UI has the lock and is about to listen
        name = server_name(directory, key)
        socket = QLocalSocket()
        socket.connectToServer(name)
        if not socket.waitForConnected(CONNECT_TIMEOUT_MS):
            continue
        if not _serves_this_user(socket):
            _log.warning("%s is served by another user's process; nothing sent", name)
            socket.abort()
            continue
        socket.write(line)
        written = socket.waitForBytesWritten(deliver_ms)
        socket.disconnectFromServer()
        return written
    return False


class SingleInstance(QObject):
    activated = Signal()  # another UI started and asked for the window
    received = Signal(str)  # another UI was started with this install link
    quit_requested = Signal()  # ``--quit``: leave the UI; the tunnel keeps running

    def __init__(self, directory: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        directory.mkdir(parents=True, exist_ok=True)
        self._directory = directory
        self.name = ""  # the server's, once this UI listens
        self._lock = QLockFile(str(directory / LOCK_NAME))
        # A UI runs for days; only a lock whose process is gone is stale.
        self._lock.setStaleLockTime(0)
        self._server: QLocalServer | None = None

    def claim(self, link: str | None = None) -> bool:
        """True when this is the only UI, which then listens for the next ones. False when
        another UI runs; it has been asked to show its window, or given ``link``, and this
        one should exit."""
        if self._lock.tryLock(0):
            self._listen()
            return True
        self._notify(message(link, activation.launch_tokens()))
        return False

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        self._lock.unlock()

    def _listen(self) -> None:
        # Its name may be taken while no UI listens: by another process, or on Linux by another
        # user's file in /tmp. A new key gives a name no one could know to take.
        for renew in (False, True):
            try:
                key = (_new_key if renew else _own_key)(self._directory)
            except OSError as error:
                # The UI runs on; later ones cannot reach it and exit without showing it.
                _log.warning("cannot write %s: %s", KEY_NAME, error)
                return
            name = server_name(self._directory, key)
            if _served(name):
                continue
            server = QLocalServer(self)
            server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
            # A UI that crashed leaves its socket file behind on macOS; the lock says it is gone.
            QLocalServer.removeServer(name)
            server.newConnection.connect(self._accept)
            if server.listen(name):
                self.name, self._server = name, server
                return
            server.deleteLater()
        _log.warning("cannot listen for the next UIs")

    def _accept(self) -> None:
        if self._server is None:
            return
        # The server owns the sockets; a slot that captured one would outlive it.
        while (socket := self._server.nextPendingConnection()) is not None:
            socket.disconnected.connect(socket.deleteLater)
            if not _client_is_this_user(socket):
                _log.warning("refused a connection from another user's process")
                socket.abort()
                continue
            socket.readyRead.connect(self._read)

    def _read(self) -> None:
        socket = self.sender()
        if not isinstance(socket, QLocalSocket):
            return
        if not socket.canReadLine():
            if socket.bytesAvailable() > MAX_MESSAGE:
                socket.abort()
            return  # the rest of the line is on its way
        line = bytes(socket.readLine(MAX_MESSAGE + 1).data())
        if line == QUIT:
            self.quit_requested.emit()
        elif line.endswith(b"\n") and len(line) <= MAX_MESSAGE:
            command, *fields = line.removesuffix(b"\n").split(FIELD)
            show: Callable[[], None] | None = None
            if command == ACTIVATE.removesuffix(b"\n"):
                show = self.activated.emit
            elif command.startswith(OPEN):
                link = command[len(OPEN) :].decode("utf-8", "replace")
                show = partial(self.received.emit, link)
            if show is not None:
                # Shown with the launch's token, the window may come to the front.
                with activation.launched(_tokens(fields)):
                    show()
        socket.disconnectFromServer()

    def _notify(self, line: bytes) -> None:
        _allow_foreground()
        _send(self._directory, line, CONNECT_ATTEMPTS, DELIVER_TIMEOUT_MS)
