"""Marketing voiceovers for the demo video, generated locally with macOS voices.

  python add_voiceover.py hindi          # Lekha, Hindi, female   -> scenesift-demo-hindi.mp4
  python add_voiceover.py english-male   # Rishi, Indian English, male -> scenesift-demo-english-male.mp4


The narration sets the pace: every line is spoken at one calm rate, and each scene
of the narrated video lasts as long as its line needs (never shorter than in the
silent 60-second cut). The silent scenesift-demo.mp4 is left as it is.
"""
import re
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg

import build_video
from build_video import SCENES, TITLE_S, END_S, FADE

HERE = Path(__file__).resolve().parent
VOICE_DIR = HERE / "voice"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
PAUSE_MS = 280      # extra pause at each comma
LEAD, TAIL = FADE + 0.25, 0.8   # silence before a line starts / after it ends, per scene

# One line per part: title card, the 10 steps, closing card.
LINES_HI = [
    "पेश है, सीनसिफ़्ट। फ़्लूगलसॉफ़्ट लैब्स की ओर से।",
    "घंटों की रिकॉर्डिंग? बस फ़ोल्डर जोड़िए, या लाइव कैमरा।",
    "हर वीडियो बन जाता है, एक साफ़ टाइमलाइन।",
    "एक क्लिक, और आप सीधे उसी पल पर।",
    "हर घटना का विवरण, आसान भाषा में।",
    "सारे कैमरों में, पल भर में खोजिए।",
    "जानिए, कब सबसे ज़्यादा हलचल होती है।",
    "कई कैमरों में दर्ज कोई घटना? इंसिडेंट रिव्यू।",
    "जाँच के लिए लोगों को क्रम से दिखाता है। पर फ़ैसला, हमेशा इंसान का।",
    "समीक्षक हर पल देखता है, और पुष्टि करता है।",
    "फिर, एक क्लिक में, पूरा एविडेंस पैक।",
    "सब कुछ, आपके अपने कंप्यूटर पर। बिज़नेस और लाइसेंसिंग के लिए, व्हाट्सऐप कीजिए।",
]


LINES_EN = [
    "Introducing SceneSift, from Flugelsoft Labs.",
    "Hours of footage? Just add a folder, or a live camera.",
    "Every video becomes a clear timeline.",
    "One click, and you are right at that moment.",
    "Every event, described in plain English.",
    "Search every camera, in an instant.",
    "See exactly when things get busy.",
    "An incident caught on several cameras? Use incident review.",
    "It ranks people for review. But the decision, is always human.",
    "A reviewer watches each moment, and confirms.",
    "Then export a complete evidence pack, in one click.",
    "Everything stays on your own computer. For business and licensing, contact us on WhatsApp.",
]

# voice, words per minute (calm, below the voices' default of about 175-180), lines, output file
VOICES = {
    "hindi": ("Lekha", 150, LINES_HI, "scenesift-demo-hindi.mp4"),
    "english-male": ("Rishi", 155, LINES_EN, "scenesift-demo-english-male.mp4"),
}


def duration(path: Path) -> float:
    out = subprocess.run(["afinfo", str(path)], capture_output=True, text=True).stdout
    return float(next(l for l in out.splitlines() if "estimated duration" in l).split(":")[1].split()[0])


def speak(text: str, path: Path, voice: str, rate: int) -> float:
    # say's embedded [[slnc ms]] command adds a short, natural pause after commas and sentence ends
    marked = re.sub(r"([,?।.])\s+", lambda m: f"{m.group(1)} [[slnc {PAUSE_MS}]] ", text)
    subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(path), marked], check=True)
    return duration(path)


def main(key: str = "hindi"):
    voice, rate, lines, out_name = VOICES[key]
    vdir = VOICE_DIR / key
    vdir.mkdir(parents=True, exist_ok=True)
    silent, out = vdir / "narrated-picture.mp4", HERE / out_name
    base = [TITLE_S] + [s[1] for s in SCENES] + [END_S]
    assert len(lines) == len(base)

    spoken = [speak(t, vdir / f"line{i:02d}.aiff", voice, rate) for i, t in enumerate(lines)]
    lengths = [round(max(b, LEAD + d + TAIL), 2) for b, d in zip(base, spoken)]

    starts, t = [], 0.0
    for L in lengths:
        starts.append(t)
        t += L
    for i, (d, L, s0) in enumerate(zip(spoken, lengths, starts)):
        print(f"part {i:2d}: {L:4.1f}s scene, line {d:4.2f}s starting at {s0 + LEAD:5.2f}s")
    print(f"total {sum(lengths):.1f}s, {voice} at {rate} wpm")

    build_video.main(lengths, silent)

    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", str(silent)]
    for i in range(len(lines)):
        cmd += ["-i", str(vdir / f"line{i:02d}.aiff")]
    parts = [f"[{k + 1}:a]aresample=48000,adelay={int((s0 + LEAD) * 1000)}:all=1[a{k}]" for k, s0 in enumerate(starts)]
    mix = "".join(f"[a{k}]" for k in range(len(lines)))
    graph = ";".join(parts) + f";{mix}amix=inputs={len(lines)}:normalize=0,apad[aout]"
    cmd += ["-filter_complex", graph, "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    silent.unlink()
    print("wrote", out.name)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "hindi")
