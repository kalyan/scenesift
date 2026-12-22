# SceneSift: workflow in screenshots

Real screens from the app, running on public sample clips (OpenCV and Intel sample videos). The incident shown is a pipeline test on footage with no real violence, so its flags are false alarms. That's why a person reviews every flag before anything is exported.

The one-minute video of the same steps is `scenesift-demo.mp4`.

---

### 1. Add footage
![Sources](shots/01-sources.png)
Scan a folder, upload video files, or connect a live RTSP camera. Each recording is analysed on this computer, and the table shows its length and how many people, vehicles, plates and events were found.

### 2. Every video becomes a timeline
![Timeline](shots/02-timeline.png)
Each recording opens with its player, colour-coded lanes for motion, people and vehicles, and a list of events with thumbnails. Each person or vehicle is tracked across frames and counted once.

### 3. Click any event to jump to it
![Event seek](shots/03-event-seek.png)
Clicking an event or a bar on the timeline moves the player to that exact second, so nobody has to scrub through hours of video.

### 4. Plain-English descriptions
![Descriptions](shots/04-descriptions.png)
A vision model running locally (through Ollama) writes a short description of each motion event, such as "a man wearing glasses and a blue shirt is walking down a hallway". Descriptions can be wrong, so treat them as pointers to check against the video.

### 5. Search across every camera
![Search](shots/05-search.png)
Search by words in descriptions, object type, or part of a licence plate, filtered by camera and date. Results export to CSV or JSON.

### 6. See the busy hours
![Summary](shots/06-summary.png)
People and vehicles per hour, plus totals for each recording.

### 7. Incident review
![Incidents](shots/07-incidents.png)
For a fight or disorder filmed by several cameras or phones: name the incident, tick the recordings, and create it. Recordings are lined up on one incident clock by marking a shared moment in each.

### 8. Persons of interest, ranked for review
![Incident](shots/08-incident.png)
Pose analysis flags possible strikes, kicks and people on the ground. Everyone gets an anonymous label (Person A, B, C…) and is linked across cameras by appearance, not by face. The score shows *why* someone was flagged. A high score means "check this person's footage first", not "this person is guilty".

### 9. A person decides
![Person review](shots/09-person-review.png)
The reviewer watches each flagged moment, then confirms or dismisses the person, adds notes, and merges labels if one person was split in two.

### 10. Export an evidence pack
![Evidence report](shots/10-evidence-report.png)
![Evidence timeline](shots/11-evidence-timeline.png)
Only confirmed persons are exported. The pack holds a printable report, annotated key frames, short H.264 clips, SHA-256 hashes of the original recordings (re-checked at export), and a manifest of every file.

---

*Sample footage: Intel IoT DevKit [sample-videos](https://github.com/intel-iot-devkit/sample-videos), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), shown with overlays and crops; and OpenCV sample data (vtest.avi).*

*Everything runs locally: no footage, frames or results leave the computer.*
*© 2026 Flugelsoft Labs. All rights reserved.*
