#!/bin/bash
# Make the macOS disk image from the built app:  packaging/make_dmg.sh
# Signing: set SIGN_ID to your "Developer ID Application: …" identity to sign properly, and
# NOTARY_PROFILE to a notarytool keychain profile to notarise. Without them the app is ad-hoc
# signed, which runs on this Mac but other Macs will block it (right-click > Open to bypass).
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(.venv/bin/python -c "import sys;sys.path.insert(0,'.');import vsa;print(vsa.__version__)" 2>/dev/null || python -c "import vsa;print(vsa.__version__)")
APP="build/dist/SceneSift.app"
OUT="build/SceneSift-${VERSION}-mac-arm64.dmg"
[ -d "$APP" ] || { echo "Build the app first (pyinstaller packaging/scenesift.spec)"; exit 1; }

if [ -n "${SIGN_ID:-}" ]; then
  codesign --force --deep --options runtime --timestamp --sign "$SIGN_ID" "$APP"
else
  codesign --force --deep --sign - "$APP"
fi

STAGE=$(mktemp -d)
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$OUT"
hdiutil create -volname "SceneSift $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$OUT" >/dev/null
rm -rf "$STAGE"

if [ -n "${SIGN_ID:-}" ]; then codesign --sign "$SIGN_ID" --timestamp "$OUT"; fi
if [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "$OUT" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$OUT"
fi
ls -lh "$OUT"
