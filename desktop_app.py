import webview
import threading
import time
import os
import sys
import uvicorn
from rag_api import app


def run_server():
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="error")


def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    t = threading.Thread(target=run_server, daemon=True)
    t.start()
    time.sleep(2)

    webview.create_window(
        "知源助手 · API版",
        "http://127.0.0.1:8000",
        width=1100,
        height=750,
        min_size=(800, 500),
    )
    webview.start()


if __name__ == "__main__":
    main()
