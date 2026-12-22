# Building the installers

The app is frozen with PyInstaller into a self-contained folder (Python, PyTorch, the models and
the dashboard), then wrapped in each platform's usual installer. Build each platform on that
platform; PyInstaller can't build for one system on another.

| Platform | Output | Built with |
|---|---|---|
| macOS (Apple Silicon) | `SceneSift-<version>-mac-arm64.dmg` | `make_dmg.sh` |
| Windows | `SceneSift-<version>-windows-setup.exe` | Inno Setup (`windows.iss`) |
| Linux | `.tar.gz` of the app folder (AppImage/.deb later) | `tar` |

## What the installed app does

- Starts from `vsa/launcher.py`: runs the dashboard on 127.0.0.1 only, opens the browser and
  adds a menu-bar / tray icon (Open dashboard, Licence, Show data folder, Quit).
- Keeps everything in the user's own folder, which upgrades and reinstalls never touch:
  - macOS `~/Library/Application Support/SceneSift`
  - Windows `%LOCALAPPDATA%\SceneSift`
  - Linux `~/.local/share/scenesift`
- Copies the bundled models there on first run, so it never needs to download anything.
- Scene descriptions still need Ollama installed separately (the dashboard says so if it's missing).

## Before every release

1. Set `__version__` and `RELEASE_DATE` in `vsa/__init__.py` (licences use the release date).
2. Make sure the models are in `data/models` (`python packaging/fetch_models.py` downloads them).
3. Never ship `tools/`, `licences/`, `data/` (other than the models), or the signing key.

## macOS

Needs Xcode Command Line Tools (`xcode-select --install`).

```bash
.venv/bin/pyinstaller --noconfirm --distpath build/dist --workpath build/work packaging/scenesift.spec
packaging/make_dmg.sh
```

Without signing, the app is ad-hoc signed: it runs on the Mac that built it, but other Macs block
it until the user right-clicks it and chooses Open. To sell it, join the Apple Developer Program,
then:

```bash
xcrun notarytool store-credentials flugelsoft-notary   # once: Apple ID + app-specific password
SIGN_ID="Developer ID Application: Flugelsoft Labs (TEAMID)" NOTARY_PROFILE=flugelsoft-notary packaging/make_dmg.sh
```

## Windows and Linux

Built by the GitHub Actions workflow (`.github/workflows/release.yml`) on GitHub's Windows and
Linux machines when a version tag such as `v1.0.0` is pushed. It attaches the installers to a
draft GitHub release. Windows signing needs a code-signing certificate or Microsoft Trusted
Signing; until then Windows SmartScreen warns on first run.

The Windows and Linux builds use the CPU version of PyTorch. An NVIDIA (CUDA) build is a separate,
much larger download and is not set up yet.
