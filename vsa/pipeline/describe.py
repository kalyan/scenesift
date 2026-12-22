"""Plain-English scene descriptions from a local Ollama vision model.

Runs as one background thread that works through motion events whose desc_status is
'pending'. If Ollama is not running, it waits and checks again, so events recorded while
it was off are described once it comes up.
"""
from __future__ import annotations

import base64
import logging
import threading
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)


class Describer:
    def __init__(self, cfg: dict, db):
        self.cfg = cfg["describe"]
        self.db = db
        self.thumbs = Path(cfg["data_dir"]) / "thumbs"
        self.url = self.cfg["ollama_url"].rstrip("/")
        self.model = self.cfg["model"]
        self.available = False
        self.message = "Not checked yet"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()

    # -- status --------------------------------------------------------------
    def check(self) -> bool:
        if not self.cfg.get("enabled", True):
            self.available, self.message = False, "Scene descriptions are turned off in config.yaml"
            return False
        try:
            r = requests.get(f"{self.url}/api/tags", timeout=3)
            r.raise_for_status()
            names = {m.get("name", "") for m in r.json().get("models", [])}
            base = self.model.split(":")[0]
            if self.model in names or f"{self.model}:latest" in names or any(n.split(":")[0] == base and ":" not in self.model for n in names):
                self.available, self.message = True, f"Describing with {self.model}"
            else:
                self.available = False
                self.message = f"Ollama is running but the model is missing. Run: ollama pull {self.model}"
        except requests.RequestException:
            self.available = False
            self.message = "Ollama is not running, so scene descriptions are paused. Start it with: ollama serve"
        return self.available

    # -- work ----------------------------------------------------------------
    MAX_SIDE = 512  # smaller upload; Ollama rescales for the model itself, so this does not change speed much

    def _encode(self, path: Path) -> str:
        import cv2

        img = cv2.imread(str(path))
        if img is None:
            raise ValueError(f"cannot read {path}")
        h, w = img.shape[:2]
        scale = self.MAX_SIDE / max(h, w)
        if scale < 1:
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return base64.b64encode(buf.tobytes()).decode()

    def describe_image(self, path: Path, prompt: str | None = None) -> str:
        img = self._encode(path)
        r = requests.post(
            f"{self.url}/api/generate",
            json={"model": self.model, "prompt": prompt or self.cfg["prompt"], "images": [img], "stream": False,
                  "options": {"temperature": 0.2}},
            timeout=self.cfg.get("timeout", 600),
        )
        r.raise_for_status()
        return " ".join(r.json().get("response", "").split())

    def run_once(self) -> bool:
        """Describe one pending event. Returns True if there was work."""
        item = self.db.next_pending_description()
        if not item:
            return False
        path = self.thumbs / item["thumb"]
        try:
            text = self.describe_image(path)
            self.db.set_description(item["id"], text or None, "done" if text else "failed")
        except requests.ConnectionError:
            self.available = False
            self.check()
            return False
        except Exception as e:  # bad image, model error, timeout: don't retry forever
            log.warning("description failed for event %s: %s", item["id"], e)
            self.db.set_description(item["id"], None, "failed")
        return True

    def _loop(self):
        while not self._stop.is_set():
            if not self.available and not self.check():
                self._wake.wait(15)
                self._wake.clear()
                continue
            if not self.run_once():
                self._wake.wait(3)
                self._wake.clear()

    def poke(self):
        self._wake.set()

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="describer", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def drain(self, poll: float = 1.0):
        """Describe everything pending, then return (used by the command line)."""
        if not self.check():
            return False
        while self.run_once():
            pass
        return True
