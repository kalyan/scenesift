"""SceneSift."""
import os

# python.org builds of Python on macOS ship without root certificates, which breaks the
# first-run model downloads (YOLO, EasyOCR, face models). Use certifi's bundle instead.
try:
    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:  # pragma: no cover
    pass

# Local-only promise: stop Ultralytics from checking for updates or sending usage analytics.
os.environ.setdefault("YOLO_OFFLINE", "1")

# Version of this release and the day it was released. Licences cover every version released on
# or before their "updates_until" date (see vsa/licensing.py). Update both with each release.
__version__ = "1.0.0"
RELEASE_DATE = "2026-12-22"
