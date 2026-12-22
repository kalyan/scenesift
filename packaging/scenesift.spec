# PyInstaller build for SceneSift (macOS .app, Windows folder, Linux folder).
#   .venv/bin/pyinstaller --noconfirm --clean packaging/scenesift.spec
# Needs the models in data/models first (run the app once from source, or packaging/fetch_models.py).
# Never add tools/, licences/, data/ (other than the models) or the signing key to this build.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent

# macOS builds need working Xcode Command Line Tools (lipo, install_name_tool, codesign).
sys.path.insert(0, str(ROOT))
from vsa import __version__  # noqa: E402

MODELS = ROOT / "data" / "models"
model_files = ["yolo11n.pt", "yolo11n-pose.pt", "face_detection_yunet_2023mar.onnx",
               "face_recognition_sface_2021dec.onnx", "person_reid_youtu_2021nov.onnx",
               "easyocr/craft_mlt_25k.pth", "easyocr/english_g2.pth"]
missing = [m for m in model_files if not (MODELS / m).exists()]
if missing:
    raise SystemExit(f"Missing models in data/models: {missing}")

datas = [
    (str(ROOT / "vsa" / "templates"), "vsa/templates"),
    (str(ROOT / "vsa" / "static"), "vsa/static"),
    (str(ROOT / "vsa" / "trackers"), "vsa/trackers"),
    (str(ROOT / "config.yaml"), "."),
    (str(ROOT / "README.md"), "."),
]
datas += [(str(MODELS / m), str(Path("models") / Path(m).parent)) for m in model_files]
datas += collect_data_files("ultralytics") + collect_data_files("easyocr")
# Ultralytics checks lap's installed version before tracking; without its metadata it logs
# "requirement not found" and tries a pip install (blocked offline).
datas += copy_metadata("lap")

# torchvision's compiled ops (nms, used by OCR and YOLO) are named _C*.so, which the hooks skip.
import importlib.util  # noqa: E402

_tv = Path(importlib.util.find_spec("torchvision").origin).parent
tv_ops = collect_dynamic_libs("torchvision") + [(str(p), "torchvision") for p in _tv.glob("_C*.so")]
tv_ops += [(str(p), "torchvision") for p in _tv.glob("_C*.pyd")]

hidden = collect_submodules("uvicorn") + collect_submodules("vsa") + ["pystray", "lap"]
if sys.platform == "darwin":
    hidden += ["pystray._darwin"]
elif sys.platform == "win32":
    hidden += ["pystray._win32"]
else:
    hidden += ["pystray._appindicator", "pystray._xorg", "pystray._gtk"]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    binaries=tv_ops,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "IPython", "jupyter", "notebook", "tools"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = str(ROOT / "packaging" / ("icon.icns" if sys.platform == "darwin" else "icon.ico"))
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="SceneSift",
    console=False,
    icon=icon if Path(icon).exists() else str(ROOT / "packaging" / "icon.png"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="SceneSift")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="SceneSift.app",
        icon=str(ROOT / "packaging" / "icon.png"),
        bundle_identifier="com.flugelsoft.scenesift",
        version=__version__,
        info_plist={
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSUIElement": True,  # menu-bar app: no Dock icon
            "LSMinimumSystemVersion": "13.0",
            "NSHumanReadableCopyright": "© 2026 Flugelsoft Labs. All rights reserved.",
        },
    )
