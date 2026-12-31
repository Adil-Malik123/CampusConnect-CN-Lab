# server/user_manager.py
# Keeps registered accounts, online users, last-seen times and chat history,
# and sends JSON messages to users. Several client threads use this at the
# same time, so a lock protects all the data.

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone

from config import (
    ACCOUNTS_FILE,
    DATA_DIR,
    ENCODING,
    HISTORY_FILE,
    MAX_HISTORY_MESSAGES,
    MAX_USERNAME_LENGTH,
    MIN_USERNAME_LENGTH,
    MIN_USERNAME_LETTERS,
    PIN_HASH_ITERATIONS,
    PIN_LENGTH,
)


def current_time():
    """Current time in UTC as text (the browser shows it in local time)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_message_id():
    """A short random ID so a message can be found again (for deleting)."""
    return secrets.token_hex(6)


class UserManager:
    """Stores accounts, online users, history and sends messages."""

    def __init__(self, accounts_file=ACCOUNTS_FILE, history_file=HISTORY_FILE):
        self._lock = threading.Lock()       # protects everything below
        self._users = {}                    # online: lowercase name -> {"username","sock","send_lock"}
        self._accounts_file = accounts_file
        self._history_file = history_file
        self._accounts = self._load_json(accounts_file, {})   # lowercase name -> account dict
        self._history = self._load_json(history_file, [])     # list of message dicts
        self._add_missing_ids()

    # ---------- reading and writing the data files ----------
    @staticmethod
    def _load_json(path, default):
        """Load a JSON file. A missing file gives the default value."""
        try:
            with open(path, "r", encoding=ENCODING) as file:
                data = json.load(file)
            if isinstance(data, type(default)):
                return data
            raise ValueError("wrong data type")
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            # Unreadable file: keep a copy so nothing is lost, then start fresh.
            print(f"[SERVER] Warning: could not read {path}. Starting with empty data.")
            try:
                os.replace(path, path + ".bad")
            except OSError:
                pass
            return default

    @staticmethod
    def _save_json(path, data):
        """Save a JSON file safely (write a temporary file, then swap it in)."""
        try:
            os.makedirs(os.path.dirname(path) or DATA_DIR, exist_ok=True)
            temp_path = path + ".tmp"
            with open(temp_path, "w", encoding=ENCODING) as file:
                json.dump(data, file, indent=2)
            os.replace(temp_path, path)
        except OSError as error:
            print(f"[SERVER] Warning: could not save {path}: {error}")

    def _add_missing_ids(self):
        """Give an ID to older saved messages so they can be deleted too."""
        self._history = [entry for entry in self._history if isinstance(entry, dict)]
        changed = False
        for entry in self._history:
            if not entry.get("id"):
                entry["id"] = new_message_id()
                changed = True
        if changed:
            self._save_json(self._history_file, self._history)

    # ---------- checking username and PIN ----------
    @staticmethod
    def validate_username(username):
        """Return (True, "") if the username is allowed, else (False, reason)."""
        if not isinstance(username, str) or username == "":
            return False, "Username cannot be empty."
        if len(username) < MIN_USERNAME_LENGTH or len(username) > MAX_USERNAME_LENGTH:
            return False, (
                f"Username must be {MIN_USERNAME_LENGTH} to {MAX_USERNAME_LENGTH} characters."
            )
        if not re.fullmatch(r"[A-Za-z0-9_]+", username):
            return False, "Username can only contain letters, numbers and underscore."
        letters = sum(1 for character in username if character.isalpha())
        if letters < MIN_USERNAME_LETTERS:
            return False, f"Username must contain at least {MIN_USERNAME_LETTERS} letters."
        return True, ""

    @staticmethod
    def validate_pin(pin):
        """Return (True, "") if the PIN has exactly PIN_LENGTH digits."""
        if not isinstance(pin, str) or not re.fullmatch(rf"[0-9]{{{PIN_LENGTH}}}", pin):
            return False, f"PIN must be exactly {PIN_LENGTH} digits."
        return True, ""

    @staticmethod
    def _hash_pin(pin, salt_hex):
        """Turn a PIN into a hash. The PIN itself is never stored."""
        digest = hashlib.pbkdf2_hmac(
            "sha256", pin.encode(ENCODING), bytes.fromhex(salt_hex), PIN_HASH_ITERATIONS
        )
        return digest.hex()

    # ---------- registering and logging in ----------
    def register_user(self, username, pin, sock):
        """Create a new account and mark it online. Returns (ok, reason, username)."""
        valid, reason = self.validate_username(username)
        if not valid:
            return False, reason, None
        valid, reason = self.validate_pin(pin)
        if not valid:
            return False, reason, None

        key = username.lower()
        with self._lock:
            if key in self._accounts:
                return False, "Username already registered. Please log in.", None

            salt_hex = secrets.token_hex(16)
            self._accounts[key] = {
                "username": username,
                "salt": salt_hex,
                "pin_hash": self._hash_pin(pin, salt_hex),
                "last_seen": None,
            }
            self._save_json(self._accounts_file, self._accounts)
            self._users[key] = {"username": username, "sock": sock, "send_lock": threading.Lock()}
        return True, "", username

    def login_user(self, username, pin, sock):
        """Check name and PIN, then mark the user online. Returns (ok, reason, username)."""
        valid, reason = self.validate_username(username)
        if not valid:
            return False, reason, None
        valid, reason = self.validate_pin(pin)
        if not valid:
            return False, reason, None

        key = username.lower()
        with self._lock:
            account = self._accounts.get(key)
            if account is None:
                return False, "Account not found. Please register first.", None

            expected = account["pin_hash"]
            actual = self._hash_pin(pin, account["salt"])
            if not hmac.compare_digest(expected, actual):
                return False, "Wrong username or PIN.", None

            if key in self._users:
                return False, "This account is already logged in.", None

            real_name = account["username"]          # keep the name as it was registered
            self._users[key] = {"username": real_name, "sock": sock, "send_lock": threading.Lock()}
        return True, "", real_name

    def remove_user(self, username):
        """Mark a user offline and save the last-seen time. True if the user was online."""
        if not isinstance(username, str):
            return False
        key = username.lower()
        with self._lock:
            if self._users.pop(key, None) is None:
                return False
            account = self._accounts.get(key)
            if account is not None:
                account["last_seen"] = current_time()
                self._save_json(self._accounts_file, self._accounts)
        return True

    # ---------- who is online ----------
    def user_exists(self, username):
        """True if the user is online right now."""
        if not isinstance(username, str):
            return False
        with self._lock:
            return username.lower() in self._users

    def account_exists(self, username):
        """True if the name is registered (online or offline)."""
        if not isinstance(username, str):
            return False
        with self._lock:
            return username.lower() in self._accounts

    def get_user_list(self):
        """Sorted list of usernames that are online."""
        with self._lock:
            return sorted(entry["username"] for entry in self._users.values())

    def get_members(self):
        """All registered users with their status. Online users come first."""
        with self._lock:
            members = [
                {
                    "username": account["username"],
                    "online": key in self._users,
                    "last_seen": account["last_seen"],
                }
                for key, account in self._accounts.items()
            ]
        members.sort(key=lambda member: (not member["online"], member["username"].lower()))
        return members

    # ---------- chat history ----------
    @staticmethod
    def _can_see(entry, key):
        """True if the user (lowercase name) is allowed to see this saved message."""
        if entry.get("type") == "public":
            return True
        if entry.get("type") == "private":
            sender = str(entry.get("from", "")).lower()
            receiver = str(entry.get("to", "")).lower()
            return key in (sender, receiver)
        return False

    def _find_entry(self, message_id):
        """Find a saved message by ID. Call this only while holding the lock."""
        for entry in reversed(self._history):
            if entry.get("id") == message_id:
                return entry
        return None

    def add_history(self, entry):
        """Save one chat message (public or private) and keep only the newest ones."""
        with self._lock:
            self._history.append(dict(entry))     # a copy, so later changes stay inside history
            if len(self._history) > MAX_HISTORY_MESSAGES:
                self._history = self._history[-MAX_HISTORY_MESSAGES:]
            self._save_json(self._history_file, self._history)

    def get_history_for(self, username):
        """Messages this user may see. Hidden ones are skipped; deleted ones lose their text."""
        key = username.lower()
        with self._lock:
            result = []
            for entry in self._history:
                if not self._can_see(entry, key):
                    continue
                if key in entry.get("hidden_for", []):
                    continue                      # the user deleted it "for me"

                if entry.get("deleted"):
                    # Deleted for everyone: the text stays in the file but is never sent.
                    placeholder = {
                        "id": entry.get("id"),
                        "type": entry.get("type"),
                        "from": entry.get("from"),
                        "time": entry.get("time"),
                        "deleted": True,
                    }
                    if entry.get("type") == "private":
                        placeholder["to"] = entry.get("to")
                    result.append(placeholder)
                else:
                    result.append({k: v for k, v in entry.items() if k != "hidden_for"})
            return result

    def delete_for_me(self, username, message_id):
        """Hide a message from this user only. Returns (ok, reason)."""
        if not isinstance(message_id, str) or not isinstance(username, str):
            return False, "Invalid message."
        key = username.lower()
        with self._lock:
            entry = self._find_entry(message_id)
            if entry is None or not self._can_see(entry, key):
                return False, "Message not found."
            hidden = entry.setdefault("hidden_for", [])
            if key not in hidden:
                hidden.append(key)
                self._save_json(self._history_file, self._history)
        return True, ""

    def delete_for_everyone(self, username, message_id):
        """Mark a message as deleted for all. Only the sender may do this.
        Returns (ok, reason, info) where info says who must be told."""
        if not isinstance(message_id, str) or not isinstance(username, str):
            return False, "Invalid message.", None
        key = username.lower()
        with self._lock:
            entry = self._find_entry(message_id)
            if entry is None or not self._can_see(entry, key):
                return False, "Message not found.", None
            if str(entry.get("from", "")).lower() != key:
                return False, "You can only delete your own messages for everyone.", None
            if entry.get("deleted"):
                return False, "This message was already deleted.", None

            entry["deleted"] = True                # the text itself stays in the file
            self._save_json(self._history_file, self._history)
            info = {"type": entry.get("type"), "from": entry.get("from"), "to": entry.get("to")}
        return True, "", info

    # ---------- sending messages ----------
    @staticmethod
    def _send_json(sock, send_lock, message):
        """Send one JSON message ending with a newline. Returns True on success."""
        try:
            data = (json.dumps(message) + "\n").encode(ENCODING)
            with send_lock:             # one sender per socket at a time
                sock.sendall(data)
            return True
        except (OSError, TypeError, ValueError, AttributeError):
            return False

    def send_to_user(self, username, message):
        """Send a message to one online user. Returns True if it was sent."""
        if not isinstance(username, str):
            return False
        with self._lock:
            entry = self._users.get(username.lower())
        if entry is None:
            return False
        # Sending happens outside the lock so a slow client cannot block others.
        return self._send_json(entry["sock"], entry["send_lock"], message)

    def broadcast(self, message, exclude=None):
        """Send a message to everyone online (except 'exclude'). Returns names that failed."""
        exclude_key = exclude.lower() if isinstance(exclude, str) else None
        with self._lock:
            targets = [e for key, e in self._users.items() if key != exclude_key]

        failed = []
        for entry in targets:
            if not self._send_json(entry["sock"], entry["send_lock"], message):
                failed.append(entry["username"])
        return failed