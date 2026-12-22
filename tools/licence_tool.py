"""Flugelsoft Labs licence tool: create the signing key, issue licence files, check them.

For Flugelsoft Labs only. Never ship this file's private key, or give it to customers or resellers.

  # once: create the signing key (kept outside the project, readable only by you)
  .venv/bin/python tools/licence_tool.py keygen

  # issue a licence (writes <licence_id>.lic in licences/ unless --out is given)
  .venv/bin/python tools/licence_tool.py issue --customer "Acme Security Ltd" --edition professional \
      --years 1 [--cameras 20] [--addon faces] [--reseller "Partner name"]

  # trial for 30 days
  .venv/bin/python tools/licence_tool.py issue --customer "Wildlife Trust" --edition trial --days 30

  # check a licence file, and what this version of the app would allow
  .venv/bin/python tools/licence_tool.py show path/to/file.lic

The key path can be changed with FLUGELSOFT_LICENCE_KEY. Back the key up somewhere safe and
offline: without it no new licences can be issued for copies of the app already sold.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vsa import licensing  # noqa: E402

KEY = Path(os.environ.get("FLUGELSOFT_LICENCE_KEY", Path.home() / ".flugelsoft" / "licence-signing-key.pem"))


def _load_key():
    from cryptography.hazmat.primitives import serialization

    if not KEY.exists():
        sys.exit(f"No signing key at {KEY}. Run: licence_tool.py keygen")
    return serialization.load_pem_private_key(KEY.read_bytes(), password=None)


def _public_b64(priv) -> str:
    from cryptography.hazmat.primitives import serialization

    raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def keygen(args):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if KEY.exists() and not args.force:
        sys.exit(f"A signing key already exists at {KEY}. Replacing it would stop every licence issued "
                 "so far from working with new builds. Use --force only if you mean that.")
    KEY.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(KEY.parent, 0o700)
    priv = Ed25519PrivateKey.generate()
    KEY.write_bytes(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    os.chmod(KEY, 0o600)
    pub = _public_b64(priv)
    if args.embed:
        src = ROOT / "vsa" / "licensing.py"
        text = src.read_text()
        start = text.index('PUBLIC_KEY = "') + len('PUBLIC_KEY = "')
        end = text.index('"', start)
        src.write_text(text[:start] + pub + text[end:])
        print(f"Public key written into {src.relative_to(ROOT)}")
    print(f"Private key: {KEY} (back it up offline; never share it)")
    print(f"Public key:  {pub}")


def issue(args):
    priv = _load_key()
    if _public_b64(priv) != licensing.PUBLIC_KEY:
        sys.exit("This signing key does not match the public key built into vsa/licensing.py")
    ed = licensing.EDITIONS[args.edition]
    issued = date.fromisoformat(args.start) if args.start else date.today()
    if args.edition == "trial":
        until = issued + timedelta(days=args.days or 30)
    elif args.days:
        until = issued + timedelta(days=args.days)
    else:
        until = issued.replace(year=issued.year + args.years) - timedelta(days=1)
    lic = {
        "licence_id": args.id or f"FSL-{issued:%Y%m}-{secrets.token_hex(3).upper()}",
        "customer": args.customer,
        "edition": args.edition,
        "live_cameras": args.cameras or ed["live_cameras"],
        "installations": args.installations or ed["installations"],
        "addons": sorted(set(args.addon or [])),
        "issued": issued.isoformat(),
        "updates_until": until.isoformat(),
        "support": ed["support"],
    }
    if args.reseller:
        lic["reseller"] = args.reseller
    sig = priv.sign(licensing.canonical(lic))
    doc = {"format": 1, "licence": lic, "signature": base64.b64encode(sig).decode()}
    out = Path(args.out) if args.out else ROOT / "licences" / f"{lic['licence_id']}.lic"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {out}")
    _print(licensing.status(out.read_text()))


def show(args):
    _print(licensing.status(Path(args.file).read_text()))


def _print(st: dict):
    lic = st.get("licence") or {}
    for k in licensing.FIELDS:
        if k in lic:
            print(f"  {k:14} {lic[k]}")
    print(f"  {'status':14} {st['state']}: {st['message']}")
    print(f"  {'allows':14} {st['live_cameras']} live camera(s); incident review "
          f"{'yes' if st['incident_review'] else 'no'}; face recognition {'yes' if st['faces'] else 'no'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    k = sub.add_parser("keygen", help="create the signing key")
    k.add_argument("--embed", action="store_true", help="write the public key into vsa/licensing.py")
    k.add_argument("--force", action="store_true")
    k.set_defaults(fn=keygen)
    i = sub.add_parser("issue", help="issue a licence file")
    i.add_argument("--customer", required=True)
    i.add_argument("--edition", required=True, choices=sorted(licensing.EDITIONS))
    i.add_argument("--years", type=int, default=1, help="subscription length (default 1)")
    i.add_argument("--days", type=int, help="length in days instead (trials default to 30)")
    i.add_argument("--start", help="first day, YYYY-MM-DD (default today; use the old expiry for back-dated renewals)")
    i.add_argument("--cameras", type=int, help="live cameras including extra camera packs")
    i.add_argument("--installations", type=int)
    i.add_argument("--addon", action="append", choices=sorted(licensing.ADDONS))
    i.add_argument("--reseller")
    i.add_argument("--id", help="licence ID (default FSL-YYYYMM-XXXXXX)")
    i.add_argument("--out")
    i.set_defaults(fn=issue)
    s = sub.add_parser("show", help="check a licence file")
    s.add_argument("file")
    s.set_defaults(fn=show)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
