# bridge/tcp_bridge.py
# Lets Flask talk to the TCP chat server on behalf of browser users.
# One BridgeConnection = one real TCP connection to the chat server.

import json
import socket
import threading
import time
import uuid

from config import (
    BRIDGE_TARGET_HOST,
    BRIDGE_TARGET_PORT,
    ENCODING,
    MAX_LINE_LENGTH,
    RECV_BUFFER_SIZE,
    SOCKET_TIMEOUT_SECONDS,
)

HANDSHAKE_TIMEOUT_SECONDS = 5      # max wait for the server to answer a join
SESSION_IDLE_TIMEOUT_SECONDS = 300  # close sessions whose browser stopped polling
REAPER_INTERVAL_SECONDS = 5        # how often to look for idle sessions


class BridgeConnection:
    """One TCP connection to the chat server for one browser user."""

    def __init__(self):
        self.sock = None
        self.lock = threading.Lock()        # protects messages and connected
        self.send_lock = threading.Lock()   # one sender at a time
        self.messages = []                  # everything received from the server
        self.connected = False
        self.closed_by_user = False
        self.stop_event = threading.Event()
        self.last_seen = time.time()        # last time the browser asked for messages
        self.reader_thread = None

    # ---------- connecting ----------
    def open(self, username, pin, mode):
        """Connect and join (register or login). Returns "" on success, or an error text."""
        try:
            self.sock = socket.create_connection(
                (BRIDGE_TARGET_HOST, BRIDGE_TARGET_PORT), timeout=HANDSHAKE_TIMEOUT_SECONDS
            )
        except OSError as error:
            return f"Cannot reach the chat server: {error}"

        try:
            join_message = {"type": "join", "mode": mode, "username": username, "pin": pin}
            self.sock.sendall((json.dumps(join_message) + "\n").encode(ENCODING))
            first_message, leftover = self._read_first_message()
        except (OSError, ValueError) as error:
            self._close_socket()
            return f"Could not join the chat server: {error}"

        if first_message.get("type") != "join_ok":
            reason = first_message.get("message", "The server rejected the join request.")
            self._close_socket()
            return reason

        with self.lock:
            self.connected = True
            self.messages.append(first_message)

        self.reader_thread = threading.Thread(
            target=self._reader_loop, args=(leftover,), daemon=True
        )
        self.reader_thread.start()
        return ""

    def _read_first_message(self):
        """Read until the first complete line. Returns (message, leftover_bytes)."""
        buffer = b""
        while b"\n" not in buffer:
            data = self.sock.recv(RECV_BUFFER_SIZE)
            if not data:
                raise ConnectionError("server closed the connection")
            buffer += data
            if len(buffer) > MAX_LINE_LENGTH:
                raise ValueError("server reply too long")
        line, leftover = buffer.split(b"\n", 1)
        message = json.loads(line.decode(ENCODING))
        if not isinstance(message, dict):
            raise ValueError("invalid server reply")
        return message, leftover

    # ---------- receiving (background thread) ----------
    def _reader_loop(self, buffer):
        self.sock.settimeout(SOCKET_TIMEOUT_SECONDS)
        buffer = self._handle_lines(buffer)

        while not self.stop_event.is_set():
            try:
                data = self.sock.recv(RECV_BUFFER_SIZE)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break                       # server closed the connection
            buffer += data
            buffer = self._handle_lines(buffer)   # handles partial and multiple messages
            if len(buffer) > MAX_LINE_LENGTH:
                break

        self._mark_disconnected()

    def _handle_lines(self, buffer):
        """Store every complete line. Returns the leftover partial line."""
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            line = line.strip()
            if line == b"":
                continue
            try:
                message = json.loads(line.decode(ENCODING))
            except ValueError:
                continue                    # ignore an unreadable line
            if isinstance(message, dict):
                with self.lock:
                    self.messages.append(message)
        return buffer

    def _mark_disconnected(self):
        with self.lock:
            was_connected = self.connected
            self.connected = False
            if was_connected and not self.closed_by_user:
                self.messages.append(
                    {"type": "disconnected", "message": "Connection to the chat server was lost."}
                )

    # ---------- sending and polling ----------
    def send(self, message):
        """Send one JSON message to the server. Returns (True, "") or (False, reason)."""
        if not self.connected:
            return False, "Not connected to the chat server."
        try:
            data = (json.dumps(message) + "\n").encode(ENCODING)
            with self.send_lock:
                self.sock.sendall(data)
            return True, ""
        except (OSError, TypeError, ValueError):
            return False, "Could not send the message."

    def poll(self, since):
        """Return (new_messages, next_index, connected)."""
        self.last_seen = time.time()
        since = max(0, since)
        with self.lock:
            return list(self.messages[since:]), len(self.messages), self.connected

    # ---------- closing ----------
    def close(self):
        """Leave politely and close the TCP connection."""
        if self.connected:
            self.send({"type": "leave"})
        self.closed_by_user = True
        self.stop_event.set()
        self._close_socket()
        if self.reader_thread is not None and self.reader_thread is not threading.current_thread():
            self.reader_thread.join(timeout=2)
        with self.lock:
            self.connected = False

    def _close_socket(self):
        if self.sock is None:
            return
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class TCPBridge:
    """Keeps all browser sessions: session_id -> BridgeConnection."""

    def __init__(self):
        self._sessions = {}
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        threading.Thread(target=self._reaper_loop, daemon=True).start()

    def connect(self, username, pin, mode):
        """Returns (session_id, "") on success or (None, error_text)."""
        connection = BridgeConnection()
        error = connection.open(username, pin, mode)
        if error:
            return None, error
        session_id = uuid.uuid4().hex
        with self._lock:
            self._sessions[session_id] = connection
        return session_id, ""

    def _get(self, session_id):
        with self._lock:
            return self._sessions.get(session_id)

    def send(self, session_id, message):
        connection = self._get(session_id)
        if connection is None:
            return False, "Session not found. Please connect again."
        return connection.send(message)

    def poll(self, session_id, since):
        """Returns (messages, next_index, connected) or None if the session is unknown."""
        connection = self._get(session_id)
        if connection is None:
            return None
        return connection.poll(since)

    def disconnect(self, session_id):
        """Close one session. Returns True if it existed."""
        with self._lock:
            connection = self._sessions.pop(session_id, None)
        if connection is None:
            return False
        connection.close()
        return True

    def _reaper_loop(self):
        """Close sessions whose browser stopped asking for messages."""
        while not self._stop_event.wait(REAPER_INTERVAL_SECONDS):
            now = time.time()
            with self._lock:
                stale = [
                    session_id
                    for session_id, connection in self._sessions.items()
                    if now - connection.last_seen > SESSION_IDLE_TIMEOUT_SECONDS
                ]
            for session_id in stale:
                self.disconnect(session_id)

    def shutdown(self):
        """Close every session (used when Flask stops)."""
        self._stop_event.set()
        with self._lock:
            session_ids = list(self._sessions.keys())
        for session_id in session_ids:
            self.disconnect(session_id)