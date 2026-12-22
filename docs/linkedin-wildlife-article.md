# When the elephants come at night: video AI for wildlife protection and human–animal conflict

*By Flugelsoft Labs*

Most conversations about video analytics are about shops, car parks and city streets. But some of the hardest video problems are at the edge of a forest, at a waterhole, or on a fence line between a farm and a reserve.

Rangers, forest departments, conservation NGOs and farming communities are collecting more footage than ever. Camera traps, solar-powered IP cameras and phone videos pile up by the terabyte. Very little of it is ever watched. A camera trap can record thousands of clips in a season, and most of them show grass moving in the wind.

We built **SceneSift** to turn hours of footage into a short, searchable list of what actually happened. It runs entirely on a local computer, so no footage ever leaves the site. Here is how we think it can help with wildlife protection and human–animal conflict, and where its limits are today.

---

## Why this problem suits automated video review

Human–animal conflict is about time and place. An elephant herd raids a crop field at 2 a.m. A leopard takes a goat from a pen. Wild boar cross a highway at dusk. The people affected need to know three things: what came, when it came, and where it came from.

Those are exactly the questions video analysis answers well:

- **Motion detection** throws away empty footage before anything expensive runs.
- **Object detection and tracking** find each animal, person and vehicle, follow it across the frame, and count it once.
- **A timeline** links every detection to the exact second of video, so a reviewer watches 20 seconds instead of 8 hours.
- **Scene descriptions** from a local vision model write one or two plain sentences per event, such as "two elephants walk along the fence toward the field". They make footage searchable by words.

---

## Use-cases

### 1. Camera-trap triage
**Problem:** Camera traps record huge amounts of empty or false-trigger footage, and researchers spend weeks sorting it by hand.
**How it helps:** Point the app at a folder of downloads. It skips clips with no real movement, flags the clips that contain animals, and gives each one a thumbnail, a time and a species label where the model knows the species. Researchers start from a sorted list instead of a raw card dump.

### 2. Early warning at the forest edge
**Problem:** Crop raids by elephants and other large animals often happen at night, and communities find out in the morning.
**How it helps:** Live cameras (RTSP) at known crossing points are analysed continuously, and new detections appear on the dashboard as they happen. Today a person needs to watch the dashboard. Sending SMS or siren alerts is the natural next step, and it is on our roadmap rather than in the product yet.

### 3. Anti-poaching patrol support
**Problem:** People and vehicles entering protected areas at night or off-road are a key sign of poaching.
**How it helps:** The app already detects and tracks people, cars, motorbikes and trucks, and reads licence plates at gates and checkpoints. Rangers can search for "motorbike" or a partial plate across every camera and date, and see each event on a timeline.

### 4. Evidence for compensation claims
**Problem:** Many governments compensate farmers for livestock or crops lost to wildlife, but claims stall without proof of what happened and when.
**How it helps:** Each event comes with a timestamp, a thumbnail and the exact video moment, and everything exports to CSV or JSON. A farmer or field officer can show *when* an animal entered a pen and *which* animal it was, rather than relying on a description given days later.

### 5. Road and railway crossings
**Problem:** Collisions on roads and railways cutting through wildlife corridors kill animals and endanger people.
**How it helps:** Cameras at crossing hotspots record when and how often animals use them. The hourly summary shows the risky hours, which helps planners argue for speed limits, warning signs, underpasses or train speed restrictions.

### 6. Waterhole and corridor activity surveys
**Problem:** Understanding when animals use a waterhole, salt lick or corridor usually means months of manual observation.
**How it helps:** The summary page counts detections per hour and per camera. Over weeks, that builds a picture of which species visit, at what times, and how that changes with season or disturbance.

### 7. Mapping conflict hotspots
**Problem:** Conflict mitigation budgets are limited, and fences, guards and deterrents need to go where conflict actually happens.
**How it helps:** When several cameras feed one system, comparing counts and times across sites shows where incursions are frequent and where they are rare. That is evidence for siting a fence, a watchtower or a community guard.

### 8. Checking whether mitigation works
**Problem:** Beehive fences, chilli fences, lights and noise deterrents are widely used, but their effect is often unmeasured.
**How it helps:** Footage from before and after a deterrent goes up can be counted the same way. Did animal visits drop, shift to another hour, or move to the next field? The data answers that without anyone having to stay up all night.

### 9. Protecting sensitive location data
**Problem:** Video of rare species is itself sensitive. Footage uploaded to a cloud service can reveal where a rhino or a nesting site is.
**How it helps:** SceneSift runs fully offline on a local computer. Nothing is uploaded, which matters both for remote sites with poor connectivity and for keeping animal locations away from poachers. It also respects the privacy of people living near the cameras.

---

## What it can and can't do today

We would rather be clear than oversell.

- **Species out of the box:** the built-in detection model already recognises elephants, bears, cattle, sheep, horses, dogs, birds, zebras and giraffes. Switching them on is a one-line settings change.
- **Species that need custom training:** leopards, tigers, lions, wild boar, deer, monkeys and many others aren't in the base model. They need a model fine-tuned on labelled local footage. The app is built so a custom model can be dropped in, but someone has to label the training images first.
- **Night and infrared:** most conflict happens after dark. Infrared and thermal footage behaves differently from daylight video, and accuracy needs to be tested on each site's cameras before anyone relies on it.
- **Alerts:** live detections show on the dashboard today. Phone or siren alerts are not built yet.
- **Hardware:** it runs on an ordinary laptop or mini PC. Live analysis of several cameras needs a reasonably modern machine, and scene descriptions are slow without a capable GPU.

---

## Where we'd like to go next

We are interested in working with forest departments, conservation organisations and researchers who have footage and a real problem to solve. The most valuable next steps would be:

1. Fine-tuning detection on regional species, starting with the animals behind the most conflict locally.
2. Alerts by SMS, WhatsApp or a local siren when a target species is detected at a crossing point.
3. Field testing on infrared camera-trap footage, with accuracy measured and published honestly.

If you work in wildlife protection or human–animal conflict and spend too much time watching footage, we'd like to hear what would help you most.

*SceneSift is developed by Flugelsoft Labs. © 2026 Flugelsoft Labs. All rights reserved.*

#Conservation #WildlifeProtection #HumanWildlifeConflict #ComputerVision #AI #CameraTraps #AntiPoaching #EdgeAI #Privacy
