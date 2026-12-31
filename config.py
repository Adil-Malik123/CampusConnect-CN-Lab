# config.py
# Central settings for CampusConnect Part B.
# Every other file imports its values from here.

import os

# ---------------- TCP chat server (port 5048) ----------------
# 0.0.0.0 means "accept connections on every network adapter of this laptop".
TCP_SERVER_HOST = "0.0.0.0"
TCP_SERVER_PORT = 5048

# Address the Flask bridge uses to reach the TCP server.
# Flask and the TCP server run on the SAME laptop (the server laptop),
# so the bridge connects to itself using 127.0.0.1 (localhost).
# Do not put an invented IP here. Other laptops never use this value.
BRIDGE_TARGET_HOST = "127.0.0.1"
BRIDGE_TARGET_PORT = TCP_SERVER_PORT

# ---------------- Flask web server (port 5000) ----------------
FLASK_HOST = "0.0.0.0"
FLASK_PORT = 5000

# ---------------- Message and network settings ----------------
ENCODING = "utf-8"            # text encoding used on the TCP connection
RECV_BUFFER_SIZE = 4096       # bytes read per recv() call
MAX_MESSAGE_LENGTH = 500      # longest allowed chat message
MAX_LINE_LENGTH = 8192        # longest allowed JSON line (protects the server)
SOCKET_TIMEOUT_SECONDS = 1.0  # lets loops check for shutdown regularly

# ---------------- Username and PIN rules ----------------
MIN_USERNAME_LENGTH = 2       # shortest allowed username
MAX_USERNAME_LENGTH = 20      # longest allowed username
MIN_USERNAME_LETTERS = 2      # a username needs at least this many letters (A-Z)
PIN_LENGTH = 4                # PIN is exactly this many digits
PIN_HASH_ITERATIONS = 100000  # makes guessing a stored PIN slower

# ---------------- Saved data (accounts and chat history) ----------------
# These files are created on the server laptop. The "data" folder is
# created automatically the first time it is needed.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
ACCOUNTS_FILE = os.path.join(DATA_DIR, "accounts.json")   # usernames, PIN hashes, last seen
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")     # saved chat messages
MAX_HISTORY_MESSAGES = 1000    # newest messages kept; older ones are dropped