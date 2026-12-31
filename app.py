# app.py
# Starts the Flask web application (port 5000).
# The TCP chat server (port 5048) must be started separately:
#     python -m server.tcp_server

import atexit

from flask import Flask

from bridge.tcp_bridge import TCPBridge
from config import FLASK_HOST, FLASK_PORT
from routes.chat_routes import create_chat_blueprint


def create_app():
    """Build the Flask app and connect it to the TCP bridge."""
    app = Flask(__name__)

    # Browsers always check for a newer CSS/JS file, so nobody sees an old page.
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

    bridge = TCPBridge()                       # one shared bridge for all browser users
    app.register_blueprint(create_chat_blueprint(bridge))

    # When Flask stops, close every TCP connection the bridge opened.
    atexit.register(bridge.shutdown)
    return app


app = create_app()


if __name__ == "__main__":
    print(f"[FLASK] Web interface on http://{FLASK_HOST}:{FLASK_PORT}")
    print("[FLASK] Make sure the TCP server is running: python -m server.tcp_server")
    try:
        # threaded=True lets several browsers be served at the same time.
        # debug is off so the app (and its bridge) starts only once.
        app.run(host=FLASK_HOST, port=FLASK_PORT, threaded=True, debug=False)
    except OSError as error:
        print(f"[FLASK] Could not start on port {FLASK_PORT}: {error}")