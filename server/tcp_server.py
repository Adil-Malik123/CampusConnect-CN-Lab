# server/tcp_server.py
# The TCP chat server (port 5048). Run it with:  python -m server.tcp_server

import socket
import threading

from config import SOCKET_TIMEOUT_SECONDS, TCP_SERVER_HOST, TCP_SERVER_PORT
from server.client_handler import ClientHandler
from server.message_handler import MessageHandler
from server.user_manager import UserManager


class TCPServer:
    def __init__(self, host=TCP_SERVER_HOST, port=TCP_SERVER_PORT):
        self.host = host
        self.port = port
        self.listen_socket = None
        self.shutdown_event = threading.Event()
        self.user_manager = UserManager()
        self.message_handler = MessageHandler(self.user_manager)
        self.client_threads = []

    def start(self):
        """Bind, listen, and accept clients until stop() is called."""
        self.listen_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Lets the server restart immediately without "address already in use".
        self.listen_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        try:
            self.listen_socket.bind((self.host, self.port))
            self.listen_socket.listen()
        except OSError as error:
            print(f"[SERVER] Could not start on port {self.port}: {error}")
            print("[SERVER] Is another copy of the server already running?")
            self.listen_socket.close()
            return False

        # Timeout lets the accept loop notice the shutdown flag.
        self.listen_socket.settimeout(SOCKET_TIMEOUT_SECONDS)
        print(f"[SERVER] Listening on {self.host}:{self.port} (TCP). Press Ctrl+C to stop.")

        self._accept_loop()
        return True

    def _accept_loop(self):
        while not self.shutdown_event.is_set():
            try:
                client_socket, address = self.listen_socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break                          # listening socket was closed

            handler = ClientHandler(client_socket, address, self.message_handler, self.shutdown_event)
            thread = threading.Thread(target=handler.run, daemon=True)
            thread.start()

            # Forget finished threads so the list does not grow forever.
            self.client_threads = [t for t in self.client_threads if t.is_alive()]
            self.client_threads.append(thread)

    def stop(self):
        """Tell clients, stop accepting new ones, and wait briefly for threads."""
        if self.shutdown_event.is_set():
            return
        print("\n[SERVER] Shutting down...")
        self.user_manager.broadcast({"type": "error", "message": "Server is shutting down."})
        self.shutdown_event.set()

        if self.listen_socket is not None:
            try:
                self.listen_socket.close()
            except OSError:
                pass

        for thread in self.client_threads:
            thread.join(timeout=3)
        print("[SERVER] Server stopped.")


def main():
    server = TCPServer()
    try:
        server.start()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


if __name__ == "__main__":
    main()