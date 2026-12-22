import base64
import json
from datetime import date

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vsa import licensing

KEY = Ed25519PrivateKey.generate()
PUB = base64.b64encode(KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
TODAY = date(2027, 3, 1)
RELEASE = "2027-01-15"


def make(edition="professional", until="2027-12-31", **extra) -> str:
    lic = {"licence_id": "FSL-TEST", "customer": "Acme", "edition": edition, "issued": "2027-01-01",
           "updates_until": until, **extra}
    sig = base64.b64encode(KEY.sign(licensing.canonical(lic))).decode()
    return json.dumps({"format": 1, "licence": lic, "signature": sig})


def st(text, today=TODAY, release=RELEASE):
    return licensing.status(text, today=today, release_date=release, public_key=PUB)


def test_no_licence_is_evaluation():
    s = st(None)
    assert s["state"] == "unlicensed" and not s["licensed"]
    assert s["live_cameras"] == 1 and not s["incident_review"] and not s["faces"]


def test_valid_professional():
    s = st(make(live_cameras=20, addons=["faces"]))
    assert s["state"] == "licensed" and s["licensed"] and s["banner"] == ""
    assert s["live_cameras"] == 20 and s["incident_review"] and s["faces"]


def test_starter_has_no_incident_review_or_faces():
    s = st(make("starter"))
    assert s["live_cameras"] == 4 and not s["incident_review"] and not s["faces"]


def test_tampered_licence_is_rejected():
    doc = json.loads(make())
    doc["licence"]["live_cameras"] = 999
    s = st(json.dumps(doc))
    assert s["state"] == "invalid" and s["live_cameras"] == 1


def test_licence_from_another_key_is_rejected():
    assert st(make(), ).get("licensed")
    assert licensing.status(make(), today=TODAY, release_date=RELEASE)["state"] == "invalid"  # built-in key


def test_garbage_file():
    assert st("not json")["state"] == "invalid"


def test_renewal_reminder_and_fallback_after_expiry():
    assert st(make(until="2027-03-20"))["state"] == "renew_soon"
    ended = st(make(until="2027-02-01"))
    assert ended["state"] == "updates_ended" and ended["licensed"] and ended["incident_review"]  # keeps working
    assert "keeps working" in ended["banner"]


def test_newer_version_not_covered():
    s = st(make(until="2027-01-01"), release="2027-03-01")  # released 59 days after updates ended
    assert s["state"] == "not_covered" and s["live_cameras"] == 1 and not s["incident_review"]
    # within the 30-day grace period it is still covered
    assert st(make(until="2027-01-01"), release="2027-01-20")["licensed"]


def test_trial_ends():
    assert st(make("trial", until="2027-03-10"))["state"] == "trial"
    assert st(make("trial", until="2027-03-10"))["faces"]
    s = st(make("trial", until="2027-02-10"))
    assert s["state"] == "trial_ended" and not s["licensed"]


def test_manager_enforces_camera_limit(cfg, db, monkeypatch):
    from vsa import manager as mgr

    class FakeWorker:
        def __init__(self, *a):
            pass

        def start(self):
            pass

        def stop(self, wait=5.0):
            pass

    monkeypatch.setattr(mgr, "CameraWorker", FakeWorker)
    m = mgr.Manager(cfg, db)
    m.licence = st(make("starter", live_cameras=2))
    a = m.add_camera("A", "rtsp://a")
    m.add_camera("B", "rtsp://b")
    with pytest.raises(ValueError, match="allows 2 live cameras"):
        m.add_camera("C", "rtsp://c")
    assert m.add_camera("A again", "rtsp://a") == a  # an already-running camera is fine
    m.stop_camera(a)
    assert m.add_camera("C", "rtsp://c")
    assert m.start_camera(a) is False and "allows 2" in db.get_source(a)["error"]
