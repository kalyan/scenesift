# SceneSift

Goes through CCTV footage for you and turns it into a searchable list of what happened, so nobody
has to watch hours of video. Everything runs **locally on this Mac**. No footage leaves the machine.

What it finds:

| | How |
|---|---|
| **Motion events**: when something moves, start to end | OpenCV background subtraction. Empty footage is skipped quickly |
| **People and vehicles**: counted once each, with times and a thumbnail | YOLO11 object detection and tracking (Apple GPU on macOS 15 and later, otherwise CPU) |
| **Licence plates and text** | EasyOCR on each vehicle (optionally on whole frames) |
| **Scene descriptions**, e.g. "a man in a red jacket walks a dog past the gate" | A local vision model through Ollama |
| **Incident review**: violent moments, persons of interest, police evidence pack | Pose estimation, appearance re-identification, reviewer sign-off. See [Incident review](#incident-review) |
| **Faces** (off by default): matched only against people you enrol | OpenCV YuNet + SFace. See [Face recognition and the law](#face-recognition-and-the-law) |

Works on **recorded files** (MP4, AVI, MKV, MOV, TS…) and **live cameras** (RTSP/HTTP streams).

## Install

```bash
cd Video-Surveillance
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

To try it out, put a few clips in `samples/`, for example OpenCV's `vtest.avi` or Intel's public
`sample-videos` (`face-demographics-walking.mp4`, `person-bicycle-car-detection.mp4`).

The first run downloads the YOLO model (~5 MB) and the EasyOCR models (~100 MB) into `data/`.

For scene descriptions (optional) you need [Ollama](https://ollama.com) and a small vision model.
Homebrew can't build Ollama on macOS 14, so this Mac uses Ollama's official prebuilt binary in
`~/.local/ollama`:

```bash
~/.local/ollama/ollama serve            # leave running in its own terminal
~/.local/ollama/ollama pull qwen2.5vl:3b   # once, about 3 GB
```

If Ollama isn't running, everything else keeps working. The dashboard shows a notice, and
descriptions are filled in once Ollama is available.

## Use

### Dashboard

```bash
.venv/bin/uvicorn vsa.server:app --port 8000
```

Then open <http://127.0.0.1:8000>.

- **Sources**: scan a folder, upload files or add a live camera. Each source shows progress and counts.
- **Source page**: video player with a timeline of colour-coded lanes (motion, people, vehicles,
  plates, faces). Click any event to jump the video to that moment.
- **Search**: free text across labels, plates and descriptions ("red van", "AB12", "carrying a box"),
  with filters for type, source and date/time. Plate fragments match across spaces.
- **Summary**: people and vehicles per hour, and totals per source.
- **People**: enrol known people and name or merge "Unknown" face groups (when face recognition is on).
- **Export**: CSV or JSON of any filtered view.

The server listens on 127.0.0.1 only. It has no login, so don't expose it to a network as it is.

### Command line (batch, no dashboard)

```bash
.venv/bin/python -m vsa.scan /path/to/footage/ --describe
```

Results go into the same database (`data/vsa.db`), so the dashboard shows them too.

## Incident review

For recordings of a violent incident (one camera or several cameras and phones), the
**Incidents** page finds the moments of violence and ranks **persons of interest** for a human
reviewer, then exports an evidence pack for the police.

1. Add the recordings on **Sources**, then create an incident on **Incidents** and tick them.
2. **Line up the recordings.** Pause each video on one shared moment (a flash, someone falling)
   and press *Set sync point*. All times then use one incident timeline.
3. **Analyse.** Expect about 2 minutes of processing per minute of video on this Mac (CPU).
4. **Review.** People are labelled anonymously (Person A, B, C…), ranked by a score you can see
   the parts of: possible strikes and kicks, actions at a person on the ground, being first to
   act, and time spent close to someone on the ground. Click a person to see their flagged
   moments and watch each one. Then **Confirm** only what the video shows, or **Dismiss** it.
   If one person was split into two labels, use *Same person as… → Merge*.
5. **Export evidence pack.** This includes only confirmed people, and produces a zip with:
   - `report.html`, which prints to PDF
   - annotated key frames and ±4-second clips
   - the SHA-256 hash of every original recording, re-checked at export
   - `manifest.json`, with the hash of every file in the pack

How it works, and what it can't do:

- A YOLO11 pose model tracks each person's body. A **possible strike or kick** is a wrist or
  ankle moving fast, relative to the person's own body, towards someone within reach. Kicks also
  need a raised foot, unless the target is on the ground. **On the ground** means the body is
  horizontal for 1 second or more.
- People are linked across cameras by **clothing and build**, not faces. Similar outfits can
  merge two people, and a jacket taken off can split one.
- On the busy, non-violent `vtest.avi` and `face-demographics-walking.mp4` samples (2½ minutes),
  it flagged 2 isolated arm movements and no violent segments. Hugs, horseplay, sport and
  pushing through crowds can still trigger flags. It has not been tested on real violent
  footage here, so **tune `incident.strike_speed` / `kick_speed` on your own recordings.**
- A high score means "review this person first". It is not a finding that they are responsible.
  Someone who was knocked down and fought back also scores; they are marked *was on the ground
  (possible victim)*.
- Small, distant, blurry or heavily occluded people are skipped, because their poses are unreliable.

## Settings (`config.yaml`)

| Setting | Default | Notes |
|---|---|---|
| `sample_fps` | 5 | Frames analysed per second of video. Lower is faster, higher tracks fast cars better |
| `motion.max_event_seconds` | 60 | Long busy periods are split, so each part gets its own description |
| `motion.min_area_ratio` | 0.002 | Raise it if trees, rain or lighting changes trigger too much |
| `detect.classes` | person, bicycle, car, motorcycle, bus, truck | Any COCO class name |
| `detect.conf` | 0.35 | Detection confidence |
| `ocr.enabled` / `ocr.scene_text` | on / off | Plates on vehicles / any text in frames |
| `describe.model` | qwen2.5vl:3b | Any Ollama vision model, e.g. `qwen2.5vl:7b` (better and slower) |
| `faces.enabled` | **off** | See below |
| `incident.sample_fps` | 10 | Frames per second for incident analysis |
| `incident.strike_speed` / `kick_speed` | 3.5 | Limb speed (torso lengths/s) that counts. Raise it if there are too many false flags |
| `incident.reid_threshold` | 0.55 | How alike two tracks must look to be linked as one person |
| `cameras` | none | Cameras can also be added from the dashboard |

Restart the server after changing settings.

## Accuracy notes

- **People and vehicle counts** are tracks, not unique individuals. Someone who leaves the frame
  and comes back, or is hidden behind a pole for a while, can be counted twice. On the busy
  `vtest.avi` sample the tracker gives about 40 tracks.
- **Camera angle matters.** The detector is trained on ordinary photos. Cameras looking straight
  down (overhead car parks) detect vehicles poorly. Typical CCTV angles work well.
- **Speed.** On this Mac (macOS 14.2), PyTorch's Apple-GPU backend needs a newer macOS, so the
  app checks for that and runs on the CPU. That is about 4.5 seconds of processing per 10 seconds
  of video at 5 fps. After a macOS update the GPU is used automatically (the status pill shows
  CPU or MPS).
- **Plates** are read from the vehicle image. They are reliable only when the plate is large and
  sharp in the frame (roughly 100+ pixels wide). Typical wide-angle CCTV often can't resolve plates.
- **Times for recorded files** are estimated from the file's modified date minus its length. Video
  offsets (0:00–end) are always exact.
- **Live cameras** store events and thumbnails, not video. Keep using your recorder for footage.
- Browsers play MP4/H.264 directly. For other formats (AVI, MKV…) a playable MP4 copy is made in
  `data/proxies/` after analysis. The original file is never changed.

## Face recognition and the law

Face recognition is **off** until you set `faces.enabled: true`. When it's on:

- Faces are matched **only** against people you enrol yourself on the People page, plus
  automatic "Unknown #N" groups of faces that match nobody. Nothing is looked up online.
- Face samples (128-number embeddings and small face crops) are stored in `data/`. Deleting a
  person on the People page removes their samples and sightings.

In the UK (and EU), face matching that identifies people is **biometric special category data**
under UK GDPR. Before you use it on real footage you will usually need:

1. A **lawful basis** and an Article 9 condition (for example substantial public interest, or
   explicit consent from the people enrolled).
2. A **Data Protection Impact Assessment (DPIA)**.
3. Clear **CCTV signage** that says facial recognition is used, and an updated privacy notice.
4. A **retention period**, and a process for subject access requests.

The ICO's guidance on CCTV and biometric recognition is the place to start. This is not legal
advice: check with your data protection officer before switching it on.

## Editions and licence files

Each copy reads a signed licence file, `data/licence.lic` (or the path in `licence_file:` in
`config.yaml`). It is checked on this computer with a public key built into the app; nothing
goes online. Install one from the **Licence** page (link in the footer).

| Edition | Live cameras | Incident analysis | Face recognition |
|---|---|---|---|
| No licence (evaluation) | 1 | No | No |
| Starter | 4 | No | Add-on |
| Professional | 16 | Yes | Add-on |
| Site (3 installations) | 16 each | Yes | Add-on |
| Trial (ends on its date) | 16 | Yes | Yes |
| Partner (NFR) | 16 | Yes | Add-on |

The camera count in a licence includes any extra cameras bought. Licences are **fallback
licences**: when support and updates end, versions released before that date (plus 30 days'
grace) keep working; newer versions need a renewal. Recordings, events, incidents and evidence
packs are never locked, whatever the licence. Each release sets `__version__` and
`RELEASE_DATE` in `vsa/__init__.py`.

### Issuing licences (Flugelsoft Labs only)

`tools/licence_tool.py` signs licences with the private key in `~/.flugelsoft/licence-signing-key.pem`.
Keep that key off customer machines, out of the shipped app, and backed up offline: without it
no new licences can be issued for copies already sold. Don't ship `tools/` or `licences/`.

```bash
.venv/bin/python tools/licence_tool.py issue --customer "Acme Security Ltd" --edition professional --years 1
.venv/bin/python tools/licence_tool.py issue --customer "Wildlife Trust" --edition trial --days 30
.venv/bin/python tools/licence_tool.py issue --customer "Acme" --edition starter --cameras 6 --addon faces --reseller "Partner Ltd"
.venv/bin/python tools/licence_tool.py show licences/FSL-202612-ABC123.lic
```

For a late renewal, back-date it with `--start` set to the day after the old `updates_until`.
Licences are not tied to one computer, so the installation count is part of the licence terms.

## Project layout

```
vsa/
  pipeline/decode.py    read files and streams (OpenCV + FFmpeg)
  pipeline/motion.py    motion events
  pipeline/detect.py    people and vehicle detection and tracking
  pipeline/ocr.py       plates and text
  pipeline/faces.py     face detection, embeddings, gallery matching
  pipeline/describe.py  Ollama scene descriptions (background worker)
  pipeline/runner.py    combines the steps for one source
  live.py               camera workers (reconnect, snapshots)
  manager.py            file queue, cameras, describer
  licensing.py          offline licence files and edition limits
  db.py                 SQLite + full-text search
  server.py             FastAPI dashboard and API
  scan.py               command line
  incident/pose.py      strike, kick and on-the-ground cues from body keypoints
  incident/reid.py      appearance re-identification across cameras
  incident/analyze.py   incident analysis, linking, scoring
  incident/evidence.py  evidence pack export
  incident/store.py     incident tables
tests/                  .venv/bin/python -m pytest
```

## Licence

SceneSift is free software, released under the **GNU Affero General Public License v3.0**
([LICENSE](LICENSE)), the same licence as the Ultralytics YOLO models it uses. You may use,
study, change and share it under those terms; if you run a modified version for others over a
network, you must offer them its source.

Official installers, licence files, support and updates come from Flugelsoft Labs. The models
the app downloads or bundles keep their own licences (Ultralytics AGPL-3.0, OpenCV Zoo MIT and
Apache-2.0, EasyOCR Apache-2.0). Check the scene-description model's licence before commercial
use: `qwen2.5vl:3b` is licensed for research only.

Business, licensing and reseller enquiries: WhatsApp +91-9864011106.

© 2026 Flugelsoft Labs.

## Website

The marketing site is plain HTML in [`docs/website`](docs/website), hosted on Cloudflare Pages at https://scenesift.flugelsoft.com:
connected to this repository, no build command, output directory `docs/website`. Every push to
`main` goes live; other branches get preview addresses. `docs/website/_headers` sets caching.

The contact form posts to a Cloudflare Pages Function, [`functions/api/contact.js`](functions/api/contact.js),
which emails `scenesift@flugelsoft.com` through [Resend](https://resend.com). Set `RESEND_API_KEY`
as an encrypted variable in the Pages project's settings (never in the code). Optional:
`CONTACT_TO` and `CONTACT_FROM` (a sender on a domain verified in Resend).
