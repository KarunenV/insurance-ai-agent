"""
PDF Agent — Desktop App
========================
Launches a local Flask API server + PyWebview window.
The HTML/CSS/JS UI lives in ui/index.html.

Run:
    python main.py
"""

import threading
import webview
from server import create_app

def start_server(app):
    app.run(host="127.0.0.1", port=5001, debug=False, use_reloader=False)

if __name__ == "__main__":
    app = create_app()

    # Start Flask in a background thread
    t = threading.Thread(target=start_server, args=(app,), daemon=True)
    t.start()

    # Open PyWebview window pointing at local server
    webview.create_window(
        "PDF Agent",
        "http://127.0.0.1:5001",
        width=1100,
        height=750,
        min_size=(800, 600),
        resizable=True,
    )
    webview.start()
