# routes/chat_routes.py
# The web addresses (routes) the browser uses. They pass work to the TCP bridge.

from flask import Blueprint, jsonify, render_template, request


def create_chat_blueprint(bridge):
    """Build the blueprint. 'bridge' is the shared TCPBridge made in app.py."""
    chat = Blueprint("chat", __name__)

    def error_response(text, status=400):
        return jsonify({"ok": False, "error": text}), status

    def read_json():
        """Return the JSON body as a dict (empty dict if it is missing or invalid)."""
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    # ---------- the chat page ----------
    @chat.route("/")
    def index():
        return render_template("index.html")

    # ---------- register or log in ----------
    @chat.route("/api/connect", methods=["POST"])
    def connect():
        data = read_json()
        mode = data.get("mode")
        username = data.get("username")
        pin = data.get("pin")

        if mode not in ("register", "login"):
            return error_response("Please choose Register or Login.")
        if not isinstance(username, str) or username.strip() == "":
            return error_response("Please enter a username.")
        if not isinstance(pin, str) or pin == "":
            return error_response("Please enter your PIN.")

        # When registering, the PIN must be typed twice and match.
        if mode == "register" and data.get("confirm_pin") != pin:
            return error_response("PIN and Confirm PIN do not match.")

        # The TCP server does the real checking (username rules, PIN rules, account).
        session_id, error = bridge.connect(username.strip(), pin, mode)
        if error:
            return error_response(error)
        return jsonify({"ok": True, "session_id": session_id})

    # ---------- send ----------
    @chat.route("/api/send", methods=["POST"])
    def send():
        data = read_json()
        session_id = data.get("session_id")
        message_type = data.get("type")
        if not isinstance(session_id, str):
            return error_response("Missing session.")

        # Build the TCP message ourselves; never forward the browser's JSON as-is.
        if message_type == "public":
            tcp_message = {"type": "public", "message": data.get("message")}
        elif message_type == "private":
            tcp_message = {"type": "private", "to": data.get("to"), "message": data.get("message")}
        elif message_type in ("delete_me", "delete_all"):
            message_id = data.get("id")
            if not isinstance(message_id, str) or message_id == "":
                return error_response("Missing message ID.")
            tcp_message = {"type": message_type, "id": message_id}
        elif message_type == "users":
            tcp_message = {"type": "users"}
        else:
            return error_response("Unknown message type.")

        sent, error = bridge.send(session_id, tcp_message)
        if not sent:
            return error_response(error)
        return jsonify({"ok": True})

    # ---------- get new messages ----------
    @chat.route("/api/poll")
    def poll():
        session_id = request.args.get("session_id", "")
        try:
            since = int(request.args.get("since", "0"))
        except ValueError:
            return error_response("Invalid 'since' value.")

        result = bridge.poll(session_id, since)
        if result is None:
            return error_response("Session not found. Please connect again.", 404)

        messages, next_index, connected = result
        return jsonify(
            {"ok": True, "messages": messages, "next": next_index, "connected": connected}
        )

    # ---------- leave ----------
    @chat.route("/api/disconnect", methods=["POST"])
    def disconnect():
        session_id = read_json().get("session_id")
        if isinstance(session_id, str):
            bridge.disconnect(session_id)
        return jsonify({"ok": True})

    return chat