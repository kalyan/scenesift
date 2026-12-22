"""Build the 60-second captioned workflow demo from the screenshots in shots/."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "shots"
OUT = HERE / "scenesift-demo.mp4"
W, H, FPS, FADE = 1920, 1080, 30, 0.4
NAVY, TEAL, WHITE, MUTED, YELLOW = (11, 20, 51), (79, 193, 198), (255, 255, 255), (167, 177, 209), (247, 228, 99)
FONT = "/System/Library/Fonts/HelveticaNeue.ttc"


def font(size, bold=False):
    return ImageFont.truetype(FONT, size, index=1 if bold else 0)


# (screenshot, seconds, step label, title, line, zoom focus as a fraction of the screenshot)
SCENES = [
    ("01-sources", 5.5, "STEP 1", "Add footage",
     "Scan a folder, upload files or connect live RTSP cameras. Everything is analysed on this computer.", (0.3, 0.35)),
    ("02-timeline", 6, "STEP 2", "Every video becomes a timeline",
     "Motion, people and vehicles are detected and tracked, and each is counted once.", (0.45, 0.6)),
    ("03-event-seek", 5, "STEP 3", "Click any event to jump to it",
     "The player goes straight to that moment, with no scrubbing through hours of video.", (0.7, 0.5)),
    ("04-descriptions", 5.5, "STEP 4", "Plain-English descriptions",
     "A local vision model describes each motion event, so footage is searchable by words.", (0.65, 0.4)),
    ("05-search", 5.5, "STEP 5", "Search across every camera",
     "Find \"hallway\", \"red van\" or part of a plate, then export to CSV or JSON.", (0.45, 0.45)),
    ("06-summary", 4, "STEP 6", "See the busy hours",
     "Hourly counts per camera, and totals for every recording.", (0.5, 0.4)),
    ("07-incidents", 4.5, "STEP 7", "Incident review",
     "For a fight or disorder filmed on several cameras: pick the recordings and analyse.", (0.3, 0.4)),
    ("08-incident", 6, "STEP 8", "Persons of interest, ranked for review",
     "Anonymous labels and a score breakdown. Flags for a person to check, not verdicts.", (0.45, 0.5)),
    ("09-person-review", 5, "STEP 9", "A person decides",
     "Watch each flagged moment, then confirm or dismiss and add notes.", (0.75, 0.55)),
    ("10-evidence-report", 4, "STEP 10", "Export an evidence pack",
     "Report, clips and key frames, with SHA-256 hashes of the original files.", (0.3, 0.4)),
]
TITLE_S, END_S = 4.0, 5.0

SX, SY, SW, SH = 192, 28, 1536, 864  # screenshot area; caption band below it


def card(lines):
    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    for text, size, bold, colour, y in lines:
        f = font(size, bold)
        d.text(((W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=colour)
    d.rectangle([0, 0, W, 10], fill=TEAL)
    return np.array(img)[:, :, ::-1].copy()


def caption(step, title, line):
    img = Image.new("RGBA", (W, H - SY - SH), NAVY + (255,))
    d = ImageDraw.Draw(img)
    d.text((SX, 26), step, font=font(24, True), fill=TEAL)
    d.text((SX + d.textlength(step, font=font(24, True)) + 22, 18), title, font=font(42, True), fill=WHITE)
    d.text((SX, 86), line, font=font(30), fill=MUTED)
    return np.array(img.convert("RGB"))[:, :, ::-1].copy()


def scene_frames(name, secs, step, title, line, focus):
    shot = cv2.imread(str(SHOTS / f"{name}.png"))
    shot = cv2.resize(shot, (SW, SH), interpolation=cv2.INTER_AREA)
    cap = caption(step, title, line)
    base = np.zeros((H, W, 3), np.uint8); base[:] = NAVY[::-1]
    n = int((secs + FADE) * FPS)
    fx, fy = focus[0] * SW, focus[1] * SH
    for i in range(n):
        t = i / max(n - 1, 1)
        z = 1.0 + 0.10 * (t * t * (3 - 2 * t))  # eased slow zoom toward the focus point
        m = np.float32([[z, 0, fx - z * fx], [0, z, fy - z * fy]])
        frame = base.copy()
        frame[SY:SY + SH, SX:SX + SW] = cv2.warpAffine(shot, m, (SW, SH), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        a = min(1.0, i / (0.35 * FPS))  # caption fades in
        band = frame[SY + SH:]
        frame[SY + SH:] = (band * (1 - a) + cap * a).astype(np.uint8)
        cv2.rectangle(frame, (SX - 2, SY - 2), (SX + SW + 1, SY + SH + 1), (99, 50, 35), 2)
        yield frame


def hold(img, secs):
    for _ in range(int((secs + FADE) * FPS)):
        yield img


def main(lengths=None, out=OUT):
    """lengths: optional seconds for [title, each scene..., end], e.g. timed to a voiceover."""
    lengths = lengths or [TITLE_S] + [sc[1] for sc in SCENES] + [END_S]
    title = card([
        ("Flugelsoft Labs", 34, True, TEAL, 330),
        ("SceneSift", 96, True, WHITE, 400),
        ("From hours of footage to a searchable timeline, in one minute", 38, False, MUTED, 540),
        ("Real screens from the app, running on public sample clips", 28, False, YELLOW, 640),
    ])
    end = card([
        ("Runs entirely on your own computer.", 60, True, WHITE, 220),
        ("No footage, frames or results leave the building.", 36, False, MUTED, 310),
        ("Business and reseller enquiries · Single-user and multi-user licensing", 36, True, WHITE, 470),
        ("WhatsApp  +91-9864011106", 72, True, YELLOW, 535),
        ("Incident flags shown come from test footage with no real violence.", 26, False, MUTED, 740),
        ("Sample footage: Intel IoT DevKit sample-videos (CC BY 4.0, github.com/intel-iot-devkit/sample-videos),", 22, False, MUTED, 800),
        ("shown with overlays and crops; and OpenCV sample data (vtest.avi).", 22, False, MUTED, 832),
        ("© 2026 Flugelsoft Labs. All rights reserved.", 28, False, TEAL, 900),
    ])
    parts = ([hold(title, lengths[0])]
             + [scene_frames(sc[0], L, *sc[2:]) for sc, L in zip(SCENES, lengths[1:-1])]
             + [hold(end, lengths[-1])])

    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"avc1"), FPS, (W, H))
    if not vw.isOpened():
        vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    fade = int(FADE * FPS)
    total = 0
    tail = []  # last `fade` frames of the previous part, held back for the cross-fade
    for gen in parts:
        for j, f in enumerate(gen):
            if j < len(tail):  # blend the held-back frames into this part's opening frames
                a = (j + 1) / (len(tail) + 1)
                f = cv2.addWeighted(tail[j], 1 - a, f, a, 0)
                if j == len(tail) - 1:
                    tail = []
                vw.write(f); total += 1
                continue
            tail.append(f)
            if len(tail) > fade:
                vw.write(tail.pop(0)); total += 1
    for f in tail:
        vw.write(f); total += 1
    vw.release()
    print(f"{Path(out).name}: {total} frames, {total / FPS:.1f} s")


if __name__ == "__main__":
    main()
