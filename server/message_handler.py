# server/message_handler.py
# Understands each JSON message from a client and acts on it.

import json

from config import ENCODING, MAX_MESSAGE_LENGTH
from server.user_manager import current_time, new_message_id


def send_direct(sock, message):
    """Send one JSON line straight to a socket (used before a user is registered)."""
    try:
        sock.sendall((json.dumps(message) + "\n").encode(ENCODING))
        return True
    except (OSError, TypeError, ValueError):
        return False


class MessageHandler:
    def __init__(self, user_manager):
        self.users = user_manager

    # ---------- reading and checking ----------
    @staticmethod
    def parse_line(raw_line):
        """Turn one received line (bytes) into a dict. Returns (message, error)."""
        try:
            text = raw_line.decode(ENCODING)
        except UnicodeDecodeError:
            return None, "Invalid text encoding."

        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            return None, "Invalid JSON."

        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            return None, "Message must be a JSON object with a type field."
        return message, ""

    @staticmethod
    def clean_text(text):
        """Check chat text. Returns (clean_text, error)."""
        if not isinstance(text, str):
            return None, "Message must be text."
        text = text.strip()
        if text == "":
            return None, "Message cannot be empty."
        if len(text) > MAX_MESSAGE_LENGTH:
            return None, f"Message is too long (max {MAX_MESSAGE_LENGTH} characters)."
        return text, ""

    @staticmethod
    def clean_message_id(message_id):
        """A message ID must be a short text. Returns the ID or None."""
        if isinstance(message_id, str) and 0 < len(message_id) <= 64:
            return message_id
        return None

    def send_error(self, username, reason):
        self.users.send_to_user(username, {"type": "error", "message": reason})

    def _presence(self):
        """The online list and the full member list (with last seen)."""
        return {"users": self.users.get_user_list(), "members": self.users.get_members()}

    def _find_registered_name(self, name):
        """Return the registered spelling of a username, or None if nobody has it."""
        if not isinstance(name, str):
            return None
        for member in self.users.get_members():
            if member["username"].lower() == name.lower():
                return member["username"]
        return None

    # ---------- joining ----------
    def handle_join(self, sock, message):
        """Handle the first message (register or login). Returns the username, or None."""
        if message.get("type") != "join":
            send_direct(sock, {"type": "error", "message": "First message must be a join request."})
            return None

        mode = message.get("mode")
        username = message.get("username")
        pin = message.get("pin")

        if mode == "register":
            joined, reason, real_name = self.users.register_user(username, pin, sock)
        elif mode == "login":
            joined, reason, real_name = self.users.login_user(username, pin, sock)
        else:
            send_direct(sock, {"type": "error", "message": "Join mode must be register or login."})
            return None

        if not joined:
            send_direct(sock, {"type": "error", "message": reason})
            return None

        presence = self._presence()

        # 1) Tell the user the join worked (kept small on purpose).
        self.users.send_to_user(real_name, {"type": "join_ok", "username": real_name, **presence})

        # 2) Send saved history, one small line per message.
        for entry in self.users.get_history_for(real_name):
            self.users.send_to_user(real_name, {"type": "history", "entry": entry})

        # 3) Tell everyone else.
        self.users.broadcast(
            {"type": "user_joined", "username": real_name, **presence},
            exclude=real_name,
        )
        return real_name

    # ---------- messages from a joined user ----------
    def handle_message(self, username, message):
        """Handle one message. Returns False if the user wants to leave, else True."""
        msg_type = message["type"]

        if msg_type == "public":
            text, error = self.clean_text(message.get("message"))
            if error:
                self.send_error(username, error)
            else:
                public_message = {
                    "type": "public",
                    "id": new_message_id(),
                    "from": username,
                    "message": text,
                    "time": current_time(),
                }
                self.users.add_history(public_message)
                self.users.broadcast(public_message)

        elif msg_type == "private":
            self._handle_private(username, message)

        elif msg_type == "delete_me":
            self._handle_delete_for_me(username, message)

        elif msg_type == "delete_all":
            self._handle_delete_for_everyone(username, message)

        elif msg_type == "users":
            self.users.send_to_user(username, {"type": "users", **self._presence()})

        elif msg_type == "leave":
            return False

        elif msg_type == "join":
            self.send_error(username, "You have already joined.")

        else:
            self.send_error(username, "Unknown message type.")

        return True

    def _handle_private(self, username, message):
        """Private message to any registered user. Offline users get it when they log in."""
        requested = message.get("to")
        if not isinstance(requested, str) or requested == "":
            self.send_error(username, "Private message needs a recipient.")
            return

        recipient = self._find_registered_name(requested)
        if recipient is None:
            self.send_error(username, f"User '{requested}' is not registered.")
            return
        if recipient.lower() == username.lower():
            self.send_error(username, "You cannot send a private message to yourself.")
            return

        text, error = self.clean_text(message.get("message"))
        if error:
            self.send_error(username, error)
            return

        private_message = {
            "type": "private",
            "id": new_message_id(),
            "from": username,
            "to": recipient,
            "message": text,
            "time": current_time(),
        }
        self.users.add_history(private_message)                  # always saved
        self.users.send_to_user(recipient, private_message)      # shown now if online
        self.users.send_to_user(username, private_message)       # copy for the sender

    # ---------- deleting messages ----------
    def _handle_delete_for_me(self, username, message):
        """Hide a message from this user only."""
        message_id = self.clean_message_id(message.get("id"))
        if message_id is None:
            self.send_error(username, "Invalid message ID.")
            return

        deleted, reason = self.users.delete_for_me(username, message_id)
        if not deleted:
            self.send_error(username, reason)
            return
        self.users.send_to_user(
            username, {"type": "message_deleted", "id": message_id, "scope": "me"}
        )

    def _handle_delete_for_everyone(self, username, message):
        """Mark the sender's own message as deleted and tell everyone who can see it."""
        message_id = self.clean_message_id(message.get("id"))
        if message_id is None:
            self.send_error(username, "Invalid message ID.")
            return

        deleted, reason, info = self.users.delete_for_everyone(username, message_id)
        if not deleted:
            self.send_error(username, reason)
            return

        notice = {"type": "message_deleted", "id": message_id, "scope": "all"}
        if info["type"] == "public":
            self.users.broadcast(notice)
        else:
            # Private message: only the two people in it are told.
            self.users.send_to_user(info["from"], notice)
            self.users.send_to_user(info["to"], notice)

    # ---------- leaving ----------
    def handle_disconnect(self, username):
        """Mark the user offline and tell everyone. Safe to call more than once."""
        if self.users.remove_user(username):
            self.users.broadcast({"type": "user_left", "username": username, **self._presence()})