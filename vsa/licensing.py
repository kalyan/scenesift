"""Offline licence files.

A licence file is JSON: {"format": 1, "licence": {...}, "signature": "<base64>"}.
Flugelsoft Labs signs the "licence" part with its private Ed25519 key (tools/licence_tool.py);
the app checks the signature with the public key below. Nothing goes online.

Rules (licensing strategy, section 12):
- Paid and partner licences are *fallback* licences: the app keeps working for good on any
  version released on or before `updates_until` (+ a 30-day grace period). Newer versions
  are not covered until the customer renews.
- Trial licences stop at `updates_until`; the app then drops to evaluation mode.
- Evaluation mode (no valid licence): recorded files, search, summaries and exports work,
  with 1 live camera. New incident analysis and face recognition need a licence.
- Nothing a customer has already made (events, incidents, evidence packs) is ever locked.
"""
from __future__ import annotations

import base64
import json
from datetime import date, timedelta
from pathlib import Path

from . import RELEASE_DATE, __version__

# Flugelsoft Labs licence-signing public key (Ed25519, raw, base64). The matching private key
# lives only on Flugelsoft's own computer: see tools/licence_tool.py.
PUBLIC_KEY = "XadMuPzw2zUhDpXjSlJRATvkSX1dIUakhZpqpwQqahY="

GRACE_DAYS = 30
REMIND_DAYS = 30
CONTACT = "WhatsApp +91-9864011106"

EDITIONS = {
    "starter": {"name": "Starter", "live_cameras": 4, "incident_review": False, "installations": 1,
                "support": "Email, reply within 2 working days"},
    "professional": {"name": "Professional", "live_cameras": 16, "incident_review": True, "installations": 1,
                     "support": "Priority email, reply within 1 working day"},
    "site": {"name": "Site", "live_cameras": 16, "incident_review": True, "installations": 3,
             "support": "Named contact, same working day"},
    "trial": {"name": "Trial", "live_cameras": 16, "incident_review": True, "installations": 1,
              "support": "Trial support by email"},
    "nfr": {"name": "Partner (NFR)", "live_cameras": 16, "incident_review": True, "installations": 1,
            "support": "Partner support"},
}
ADDONS = {"faces": "Face recognition"}
FIELDS = ("licence_id", "customer", "edition", "live_cameras", "installations", "addons", "issued",
          "updates_until", "support", "reseller")

EVALUATION = {"live_cameras": 1, "incident_review": False, "faces": False}


def canonical(licence: dict) -> bytes:
    """The exact bytes that are signed."""
    return json.dumps(licence, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _public_key(b64: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    return Ed25519PublicKey.from_public_bytes(base64.b64decode(b64))


def _day(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def default_path(cfg: dict) -> Path:
    p = cfg.get("licence_file")
    return Path(p).expanduser() if p else Path(cfg["data_dir"]) / "licence.lic"


def verify(text: str, public_key: str | None = None) -> dict:
    """Return the licence fields if `text` is a genuine licence file; raise ValueError if not."""
    from cryptography.exceptions import InvalidSignature

    try:
        doc = json.loads(text)
        lic, sig = doc["licence"], base64.b64decode(doc["signature"])
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError("This is not a SceneSift licence file") from e
    try:
        _public_key(public_key or PUBLIC_KEY).verify(sig, canonical(lic))
    except (InvalidSignature, ValueError) as e:
        raise ValueError("The licence file's signature is not valid: it was changed or not issued by Flugelsoft Labs") from e
    if lic.get("edition") not in EDITIONS:
        raise ValueError(f"Unknown edition: {lic.get('edition')}")
    for k in ("licence_id", "customer", "issued", "updates_until"):
        if not lic.get(k):
            raise ValueError(f"The licence file has no {k}")
    _day(lic["issued"]), _day(lic["updates_until"])  # must be valid dates
    return lic


def _evaluation(state: str, message: str, lic: dict | None = None) -> dict:
    return {"state": state, "licensed": False, "edition": "Evaluation", "message": message,
            "banner": message, "licence": lic, **EVALUATION}


def _nice(d: date) -> str:
    """'21 Dec 2027' on every platform (Windows strftime has no %-d)."""
    return f"{d.day} {d.strftime('%b %Y')}"

def status(text: str | None, today: date | None = None, release_date: str | date = RELEASE_DATE,
           public_key: str | None = None) -> dict:
    """Work out what this copy of the app may do. `text` is the licence file's content (or None)."""
    today = today or date.today()
    release = _day(release_date)
    if not text:
        return _evaluation("unlicensed", "Evaluation copy: 1 live camera; incident analysis and face recognition "
                                         f"need a licence. For licensing, {CONTACT}.")
    try:
        lic = verify(text, public_key)
    except ValueError as e:
        return _evaluation("invalid", f"{e}. Running as an evaluation copy.")

    ed = EDITIONS[lic["edition"]]
    until = _day(lic["updates_until"])
    base = {
        "licensed": True, "licence": lic, "edition": ed["name"],
        "live_cameras": int(lic.get("live_cameras") or ed["live_cameras"]),
        "incident_review": ed["incident_review"],
        "faces": lic["edition"] == "trial" or "faces" in (lic.get("addons") or []),
        "updates_until": until.isoformat(), "support": lic.get("support") or ed["support"],
    }
    nice = _nice(until)

    if lic["edition"] == "trial":
        if today > until:
            return _evaluation("trial_ended", f"The trial ended on {nice}. Running as an evaluation copy; "
                                              f"your data is untouched. To buy a licence, {CONTACT}.", lic)
        left = (until - today).days
        return {**base, "state": "trial", "message": f"Trial: {left} day(s) left, ends {nice}.",
                "banner": f"Trial licence: {left} day(s) left (ends {nice}). To buy, {CONTACT}."}

    if release > until + timedelta(days=GRACE_DAYS):
        msg = (f"This version ({__version__}, released {_nice(release)}) is newer than your "
               f"licence covers (updates until {nice}). Renew to use it, or reinstall a version released "
               f"before {nice}. Your data is untouched. {CONTACT}.")
        return _evaluation("not_covered", msg, lic)

    if today > until:
        grace_end = until + timedelta(days=GRACE_DAYS)
        msg = (f"Support and updates ended on {nice}. This version keeps working. Renew to get new versions and support"
               + (f" (renew by {_nice(grace_end)} to keep updates without a gap)" if today <= grace_end else "")
               + f": {CONTACT}.")
        return {**base, "state": "updates_ended", "message": msg, "banner": msg}
    if (until - today).days <= REMIND_DAYS:
        msg = f"Support and updates end on {nice}. Renew to keep them: {CONTACT}."
        return {**base, "state": "renew_soon", "message": msg, "banner": msg}
    return {**base, "state": "licensed", "message": f"Licensed to {lic['customer']}. Support and updates until {nice}.",
            "banner": ""}


def load(cfg: dict, **kw) -> dict:
    p = default_path(cfg)
    return status(p.read_text() if p.exists() else None, **kw)
