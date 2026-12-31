# server/client_handler.py
# Runs in its own thread for each connected client.

import socket

from config import MAX_LINE_LENGTH, RECV_BUFFER_SIZE, SOCKET_TIMEOUT_SECONDS
from server.message_handler import send_direct


class ClientHandler:
    def __init__(self, client_socket, address, message_handler, shutdown_event):
        self.sock = client_socket
        self.address = address
        self.handler = message_handler
        self.shutdown_event = shutdown_event   # set by the server when it stops
        self.username = None

    def run(self):
        """Main loop for one client. Always cleans up when it ends."""
        print(f"[SERVER] Connection opened from {self.address}")
        try:
            self._receive_loop()
        except Exception as error:   # last safety net: one bad client must not crash the server
            print(f"[SERVER] Unexpected error with {self.address}: {error}")
        finally:
            self._cleanup()

    def _receive_loop(self):
        # A timeout lets the loop check the shutdown flag every second.
        self.sock.settimeout(SOCKET_TIMEOUT_SECONDS)
        buffer = b""

        while not self.shutdown_event.is_set():
            try:
                data = self.sock.recv(RECV_BUFFER_SIZE)
            except socket.timeout:
                continue                      # nothing received yet, check shutdown and retry
            except OSError:
                break                         # connection reset or closed unexpectedly

            if not data:
                break                         # client closed the connection normally

            buffer += data

            # TCP is a stream: process every COMPLETE line, keep any partial line.
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                line = line.strip()
                if line == b"":
                    continue
                if not self._process_line(line):
                    return

            if len(buffer) > MAX_LINE_LENGTH:
                send_direct(self.sock, {"type": "error", "message": "Message too long. Disconnecting."})
                return

    def _process_line(self, line):
        """Handle one complete line. Returns False when the connection should close."""
        message, error = self.handler.parse_line(line)

        if error:
            if self.username is None:
                send_direct(self.sock, {"type": "error", "message": error})
                return False                  # bad first message: close the connection
            self.handler.send_error(self.username, error)
            return True                       # joined users can try again

        if self.username is None:
            self.username = self.handler.handle_join(self.sock, message)
            if self.username is not None:
                print(f"[SERVER] {self.username} joined from {self.address}")
            return self.username is not None

        return self.handler.handle_message(self.username, message)

    def _cleanup(self):
        """Remove the user, tell others, and close the socket."""
        if self.username is not None:
            self.handler.handle_disconnect(self.username)
            print(f"[SERVER] {self.username} left")
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass                              # already closed by the other side
        try:
            self.sock.close()
        except OSError:
            pass
        print(f"[SERVER] Connection closed for {self.address}")