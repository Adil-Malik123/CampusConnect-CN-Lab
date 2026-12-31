# tests/test_chat.py
# Automatic tests for the CampusConnect TCP server (Part B).
# Each test starts its own server on a free port and uses a temporary data folder,
# so your real accounts, history and port 5048 are never touched.
#
# Run from the CampusConnect_PartB folder:
#     python -m unittest tests.test_chat -v

import io
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

# Lets this file find the project folders when it is run directly.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from server.message_handler import MessageHandler  # noqa: E402
from server.tcp_server import TCPServer  # noqa: E402
from server.user_manager import UserManager  # noqa: E402


class ChatTestClient:
    """A small TCP client that reads newline-delimited JSON the correct way."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.buffer = b""
        self.seen = []          # every message received so far

    def send(self, message):
        self.sock.sendall((json.dumps(message) + "\n").encode("utf-8"))

    def send_raw(self, data):
        self.sock.sendall(data)

    def receive(self, timeout=3):
        """Return the next complete message, or None if the connection was closed."""
        self.sock.settimeout(timeout)
        while b"\n" not in self.buffer:
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                raise AssertionError("Timed out waiting for a message")
            except OSError:
                return None
            if not data:
                return None
            self.buffer += data
        line, self.buffer = self.buffer.split(b"\n", 1)
        message = json.loads(line.decode("utf-8"))
        self.seen.append(message)
        return message

    def wait_for(self, message_type, timeout=3):
        """Read messages until one of the given type arrives, and return it."""
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise AssertionError(f"Timed out waiting for a '{message_type}' message")
            message = self.receive(remaining)
            if message is None:
                raise AssertionError(f"Connection closed while waiting for '{message_type}'")
            if message.get("type") == message_type:
                return message

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class ChatServerTestCase(unittest.TestCase):
    """Starts a fresh server before every test."""

    def setUp(self):
        # Hide the server's print messages while the tests run.
        real_stdout = sys.stdout
        sys.stdout = io.StringIO()
        self.addCleanup(self._restore_stdout, real_stdout)

        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, True)

        self.server = TCPServer(host="127.0.0.1", port=0)   # port 0 = any free port
        self.manager = UserManager(
            os.path.join(self.temp_dir, "accounts.json"),
            os.path.join(self.temp_dir, "history.json"),
        )
        self.server.user_manager = self.manager
        self.server.message_handler = MessageHandler(self.manager)

        self.server_thread = threading.Thread(target=self.server.start, daemon=True)
        self.addCleanup(self._stop_server)
        self.server_thread.start()
        self.port = self._wait_for_port()

        self.clients = []
        self.addCleanup(self._close_clients)

    # ---------- cleanup helpers ----------
    @staticmethod
    def _restore_stdout(real_stdout):
        sys.stdout = real_stdout

    def _stop_server(self):
        self.server.stop()
        self.server_thread.join(timeout=3)

    def _close_clients(self):
        for client in self.clients:
            client.close()

    def _wait_for_port(self):
        deadline = time.time() + 5
        while time.time() < deadline:
            listen_socket = self.server.listen_socket
            if listen_socket is not None:
                try:
                    port = listen_socket.getsockname()[1]
                except OSError:
                    port = 0
                if port != 0:
                    time.sleep(0.1)       # give listen() a moment to start
                    return port
            time.sleep(0.05)
        self.fail("The test server did not start")

    # ---------- helpers used by the tests ----------
    def new_client(self):
        client = ChatTestClient(self.port)
        self.clients.append(client)
        return client

    def try_join(self, username, pin="1234", mode="register"):
        """Send a join request and return the server's first reply."""
        client = self.new_client()
        client.send({"type": "join", "mode": mode, "username": username, "pin": pin})
        return client.receive()

    def connect_user(self, username, pin="1234", mode="register"):
        """Join successfully and return the connected client."""
        client = self.new_client()
        client.send({"type": "join", "mode": mode, "username": username, "pin": pin})
        client.wait_for("join_ok")
        return client


class TestJoining(ChatServerTestCase):

    def test_register_and_join(self):
        ali = self.connect_user("Ali")
        join = ali.seen[0]
        self.assertEqual(join["type"], "join_ok")
        self.assertEqual(join["username"], "Ali")
        self.assertEqual(join["users"], ["Ali"])

    def test_three_clients_at_the_same_time(self):
        self.connect_user("Ali")
        self.connect_user("Sara")
        omar = self.connect_user("Omar")
        self.assertEqual(omar.seen[0]["users"], ["Ali", "Omar", "Sara"])

    def test_online_users_list(self):
        ali = self.connect_user("Ali")
        self.connect_user("Sara")
        ali.send({"type": "users"})
        reply = ali.wait_for("users")
        self.assertEqual(reply["users"], ["Ali", "Sara"])

    def test_duplicate_username_rejected(self):
        self.connect_user("Ali")
        reply = self.try_join("ali", mode="register")     # same name, different case
        self.assertEqual(reply["type"], "error")
        self.assertIn("already registered", reply["message"])

    def test_username_needs_two_letters(self):
        for bad_name in ("1234", "a1"):
            reply = self.try_join(bad_name)
            self.assertEqual(reply["type"], "error")
            self.assertIn("at least 2 letters", reply["message"])
        self.connect_user("ab12")        # two letters plus numbers is allowed

    def test_pin_must_be_four_digits(self):
        reply = self.try_join("Ali", pin="12")
        self.assertEqual(reply["type"], "error")
        self.assertIn("4 digits", reply["message"])

    def test_login_with_wrong_pin(self):
        self.connect_user("Ali", pin="1234")
        reply = self.try_join("Ali", pin="9999", mode="login")
        self.assertEqual(reply["type"], "error")
        self.assertIn("Wrong username or PIN", reply["message"])

    def test_login_when_already_logged_in(self):
        self.connect_user("Ali")
        reply = self.try_join("Ali", mode="login")
        self.assertEqual(reply["type"], "error")
        self.assertIn("already logged in", reply["message"])

    def test_login_unknown_account(self):
        reply = self.try_join("Nobody", mode="login")
        self.assertEqual(reply["type"], "error")
        self.assertIn("Account not found", reply["message"])

    def test_login_after_leaving_keeps_registered_name(self):
        sara = self.connect_user("Sara")
        ali = self.connect_user("Ali")
        sara.wait_for("user_joined")
        ali.send({"type": "leave"})
        sara.wait_for("user_left")

        back = self.connect_user("ali", mode="login")      # typed in lower case
        self.assertEqual(back.seen[0]["username"], "Ali")  # the registered spelling

    def test_bad_first_message_closes_connection(self):
        client = self.new_client()
        client.send_raw(b"garbage\n")
        self.assertIn("Invalid JSON", client.receive()["message"])
        self.assertIsNone(client.receive())                # the server closed the connection

        other = self.new_client()
        other.send({"type": "public", "message": "hi"})
        self.assertIn("must be a join request", other.receive()["message"])


class TestMessaging(ChatServerTestCase):

    def test_public_message(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")
        ali.send({"type": "public", "message": "Hello everyone"})

        for client in (ali, sara):
            message = client.wait_for("public")
            self.assertEqual(message["from"], "Ali")
            self.assertEqual(message["message"], "Hello everyone")
            self.assertTrue(message["id"])

    def test_private_message_reaches_only_two_people(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")
        omar = self.connect_user("Omar")

        ali.send({"type": "private", "to": "Sara", "message": "secret hello"})
        to_sara = sara.wait_for("private")
        self.assertEqual(to_sara["from"], "Ali")
        self.assertEqual(to_sara["message"], "secret hello")
        ali.wait_for("private")                            # the sender gets a copy

        ali.send({"type": "public", "message": "marker"})
        omar.wait_for("public")                            # Omar sees later public messages
        self.assertEqual([m for m in omar.seen if m["type"] == "private"], [])

    def test_private_message_to_offline_user_is_saved(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")
        ali.wait_for("user_joined")
        sara.send({"type": "leave"})
        ali.wait_for("user_left")

        ali.send({"type": "private", "to": "Sara", "message": "While you were away"})
        ali.wait_for("private")

        sara_again = self.connect_user("Sara", mode="login")
        entry = sara_again.wait_for("history")["entry"]
        self.assertEqual(entry["type"], "private")
        self.assertEqual(entry["from"], "Ali")
        self.assertEqual(entry["message"], "While you were away")

    def test_private_message_to_unregistered_user(self):
        ali = self.connect_user("Ali")
        ali.send({"type": "private", "to": "Ghost", "message": "hello"})
        self.assertIn("not registered", ali.wait_for("error")["message"])

    def test_private_message_to_self(self):
        ali = self.connect_user("Ali")
        ali.send({"type": "private", "to": "Ali", "message": "hello me"})
        self.assertIn("yourself", ali.wait_for("error")["message"])

    def test_invalid_messages(self):
        ali = self.connect_user("Ali")

        ali.send_raw(b"this is not json\n")
        self.assertIn("Invalid JSON", ali.wait_for("error")["message"])

        ali.send_raw(b"\xff\xfe\n")
        self.assertIn("Invalid text encoding", ali.wait_for("error")["message"])

        ali.send_raw(b"[1, 2, 3]\n")
        self.assertIn("JSON object", ali.wait_for("error")["message"])

        ali.send({"type": "nonsense"})
        self.assertIn("Unknown message type", ali.wait_for("error")["message"])

        ali.send({"type": "public", "message": "   "})
        self.assertIn("cannot be empty", ali.wait_for("error")["message"])

        ali.send({"type": "public", "message": "x" * 501})
        self.assertIn("too long", ali.wait_for("error")["message"])

        # After all those errors the connection still works.
        ali.send({"type": "public", "message": "still alive"})
        self.assertEqual(ali.wait_for("public")["message"], "still alive")

    def test_combined_and_split_messages(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")

        # Two messages in one TCP send.
        two = (
            json.dumps({"type": "public", "message": "one"}) + "\n"
            + json.dumps({"type": "public", "message": "two"}) + "\n"
        ).encode("utf-8")
        ali.send_raw(two)
        self.assertEqual(sara.wait_for("public")["message"], "one")
        self.assertEqual(sara.wait_for("public")["message"], "two")

        # One message split into two TCP sends.
        three = (json.dumps({"type": "public", "message": "three"}) + "\n").encode("utf-8")
        ali.send_raw(three[:10])
        time.sleep(0.3)
        ali.send_raw(three[10:])
        self.assertEqual(sara.wait_for("public")["message"], "three")


class TestPresence(ChatServerTestCase):

    def test_join_and_leave_notifications_with_last_seen(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")

        joined = ali.wait_for("user_joined")
        self.assertEqual(joined["username"], "Sara")
        self.assertIn("Sara", joined["users"])

        sara.send({"type": "leave"})
        left = ali.wait_for("user_left")
        self.assertEqual(left["username"], "Sara")
        self.assertNotIn("Sara", left["users"])

        member = [m for m in left["members"] if m["username"] == "Sara"][0]
        self.assertFalse(member["online"])
        self.assertIsNotNone(member["last_seen"])

    def test_unexpected_disconnect(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")
        ali.wait_for("user_joined")

        # Close the socket with a reset, like a crash or a pulled network cable.
        sara.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        sara.sock.close()

        self.assertEqual(ali.wait_for("user_left")["username"], "Sara")

    def test_server_shutdown_notifies_clients(self):
        ali = self.connect_user("Ali")
        self.server.stop()
        self.assertIn("shutting down", ali.wait_for("error")["message"])
        self.assertIsNone(ali.receive())                   # the connection is closed


class TestDeleting(ChatServerTestCase):

    def test_delete_for_everyone_keeps_text_in_file(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")
        ali.send({"type": "public", "message": "secret text"})
        message_id = sara.wait_for("public")["id"]

        # Only the sender may delete for everyone.
        sara.send({"type": "delete_all", "id": message_id})
        self.assertIn("only delete your own", sara.wait_for("error")["message"])

        ali.send({"type": "delete_all", "id": message_id})
        for client in (ali, sara):
            notice = client.wait_for("message_deleted")
            self.assertEqual(notice["id"], message_id)
            self.assertEqual(notice["scope"], "all")

        # The text is still in the storage file, only marked as deleted.
        with open(os.path.join(self.temp_dir, "history.json"), encoding="utf-8") as file:
            saved = file.read()
        self.assertIn("secret text", saved)
        self.assertIn('"deleted": true', saved)

    def test_delete_for_me_hides_only_for_that_user(self):
        ali = self.connect_user("Ali")
        sara = self.connect_user("Sara")
        ali.send({"type": "public", "message": "hide me"})
        message_id = sara.wait_for("public")["id"]

        sara.send({"type": "delete_me", "id": message_id})
        self.assertEqual(sara.wait_for("message_deleted")["scope"], "me")

        sara_ids = [entry["id"] for entry in self.manager.get_history_for("Sara")]
        ali_ids = [entry["id"] for entry in self.manager.get_history_for("Ali")]
        self.assertNotIn(message_id, sara_ids)
        self.assertIn(message_id, ali_ids)


if __name__ == "__main__":
    unittest.main()