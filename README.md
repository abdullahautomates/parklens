# ParkLens

**Where can I park, with my permit, to get to this class?** ParkLens counts open spaces from camera footage, answers with one lot, and opens directions. You can tap through it or talk to it.

Built by Abdullah Mustafa, Eshal Nadeem and Anushuya Poudel at the University of Southern Mississippi's Hatchathon, November 2026.

<p align="center"><img src="docs/student-app.png" width="640" alt="Two phone screens. The first asks if you're heading to a 10 AM class. The second recommends the Thad Cochran Lot, with 4 of 7 mapped spaces open and a Google Maps button."></p>

**Contents:** [Architecture](#architecture) · [Vision](#1-vision-from-pixels-to-open-spaces) · [Recommendation](#2-recommendation-one-lot-not-a-list) · [Voice](#3-voice-an-agent-with-one-tool) · [Setup](#setup) · [Tests](#tests) · [Scope](#scope)

## Architecture

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#eef1ec","primaryTextColor":"#1c2320","primaryBorderColor":"#9aa59f","secondaryColor":"#e3e8e1","tertiaryColor":"#e3e8e1","lineColor":"#7f8b85","textColor":"#75817a","nodeTextColor":"#1c2320","mainBkg":"#eef1ec","nodeBorder":"#9aa59f","clusterBkg":"#7f8b851f","clusterBorder":"#7f8b8566","titleColor":"#75817a","edgeLabelBackground":"#e3e8e1","actorBkg":"#eef1ec","actorBorder":"#9aa59f","actorTextColor":"#1c2320","actorLineColor":"#7f8b85","signalColor":"#7f8b85","signalTextColor":"#75817a","labelBoxBkgColor":"#eef1ec","labelBoxBorderColor":"#9aa59f","labelTextColor":"#1c2320","loopTextColor":"#75817a","noteBkgColor":"#fbe3d9","noteBorderColor":"#cf4a1d","noteTextColor":"#1c2320","sequenceNumberColor":"#ffffff","transitionColor":"#7f8b85","transitionLabelColor":"#1c2320","stateLabelColor":"#1c2320","stateBkg":"#eef1ec"}}}%%
flowchart TB
    subgraph Vision["Vision, runs on your own machine"]
        U["Upload footage"] --> F["ffmpeg<br/>normalize to H.264"]
        F --> M["Mark each space<br/>4 corners, once"]
        M --> Y["YOLO26n<br/>every frame, 1280 px"]
        Y --> O["Match vehicles<br/>to spaces"]
        O --> C[("Open or taken,<br/>per space, per frame")]
    end
    subgraph Student["Student app"]
        CL["Next class"] --> R
        PE["Permit"] --> R{"Recommendation"}
        R --> L["One lot"]
    end
    subgraph Voice["Voice, ElevenLabs"]
        T["Speech"] --> AG["Live agent"]
        AG --> TO["One typed tool"]
    end
    C --> R
    TO -->|"checked again<br/>on the server"| R
    L --> G["Google Maps"]
    classDef key fill:#1f6b4f,stroke:#1f6b4f,color:#ffffff
    class C,R,L key
```

## 1. Vision: from pixels to open spaces

![Vision dashboard with one open space, six occupied and seven marked](docs/vision-dashboard.png)

Someone outlines each parking space once by clicking its four corners. From then on, YOLO26n finds cars, motorcycles, buses and trucks in every frame, and each vehicle is assigned to a space.

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#eef1ec","primaryTextColor":"#1c2320","primaryBorderColor":"#9aa59f","secondaryColor":"#e3e8e1","tertiaryColor":"#e3e8e1","lineColor":"#7f8b85","textColor":"#75817a","nodeTextColor":"#1c2320","mainBkg":"#eef1ec","nodeBorder":"#9aa59f","clusterBkg":"#7f8b851f","clusterBorder":"#7f8b8566","titleColor":"#75817a","edgeLabelBackground":"#e3e8e1","actorBkg":"#eef1ec","actorBorder":"#9aa59f","actorTextColor":"#1c2320","actorLineColor":"#7f8b85","signalColor":"#7f8b85","signalTextColor":"#75817a","labelBoxBkgColor":"#eef1ec","labelBoxBorderColor":"#9aa59f","labelTextColor":"#1c2320","loopTextColor":"#75817a","noteBkgColor":"#fbe3d9","noteBorderColor":"#cf4a1d","noteTextColor":"#1c2320","sequenceNumberColor":"#ffffff","transitionColor":"#7f8b85","transitionLabelColor":"#1c2320","stateLabelColor":"#1c2320","stateBkg":"#eef1ec"}}}%%
flowchart TD
    A["Frame"] --> B["YOLO26n<br/>confidence 0.25 or higher"]
    B --> C["For each vehicle box"]
    C --> D["Overlap with every marked space<br/>shared area ÷ the smaller of the two"]
    D --> E{"Best overlap<br/>above 0.24?"}
    E -->|yes| F["That one space is taken"]
    E -->|no| G["Ignored: driving past<br/>or outside the marked spaces"]
    F --> H["Save the state of all spaces<br/>and draw the annotated frame"]
    G --> H
    classDef key fill:#1f6b4f,stroke:#1f6b4f,color:#ffffff
    class E,F key
```

Two choices matter here:

- **One vehicle can take only one space.** The camera looks across the lot at an angle, so one car's box often covers parts of two spaces. Only the best match counts.
- **Overlap is divided by the smaller shape.** A truck much bigger than its space still counts as parked in it, and so does a small car in a wide space.

This is the real output for the lot in front of the Thad Cochran Center:

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/parklens-timeline-dark.svg"><img src="docs/parklens-timeline.svg" width="100%" alt="Timeline of seven parking spaces over 34 seconds. P01 opens at 7 seconds and the count goes from 1 to 2."></picture>

The chart also shows the main weakness. Near the end, three spaces flip to open within 0.17 seconds, which is too fast for three cars to leave. Each frame is judged alone, so the next step is smoothing: a space should change only after several frames agree.

## 2. Recommendation: one lot, not a list

An open space only helps if your permit works there and it's near your class.

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#eef1ec","primaryTextColor":"#1c2320","primaryBorderColor":"#9aa59f","secondaryColor":"#e3e8e1","tertiaryColor":"#e3e8e1","lineColor":"#7f8b85","textColor":"#75817a","nodeTextColor":"#1c2320","mainBkg":"#eef1ec","nodeBorder":"#9aa59f","clusterBkg":"#7f8b851f","clusterBorder":"#7f8b8566","titleColor":"#75817a","edgeLabelBackground":"#e3e8e1","actorBkg":"#eef1ec","actorBorder":"#9aa59f","actorTextColor":"#1c2320","actorLineColor":"#7f8b85","signalColor":"#7f8b85","signalTextColor":"#75817a","labelBoxBkgColor":"#eef1ec","labelBoxBorderColor":"#9aa59f","labelTextColor":"#1c2320","loopTextColor":"#75817a","noteBkgColor":"#fbe3d9","noteBorderColor":"#cf4a1d","noteTextColor":"#1c2320","sequenceNumberColor":"#ffffff","transitionColor":"#7f8b85","transitionLabelColor":"#1c2320","stateLabelColor":"#1c2320","stateBkg":"#eef1ec"}}}%%
flowchart LR
    A["13 campus lots"] --> B{"Does the permit<br/>allow this zone?"}
    B -->|no| X["Removed"]
    B -->|yes| C{"Any open<br/>spaces?"}
    C -->|no| Y["Ranked last"]
    C -->|yes| D["Sort by distance<br/>to the building"]
    D --> E["Top lot + directions"]
    classDef key fill:#1f6b4f,stroke:#1f6b4f,color:#ffffff
    class E key
```

For the Thad Cochran Center, the recorded lot goes first whenever the permit allows it and it has space. If the recording is missing, the app shows 0 of 0 for that lot and recommends another one.

## 3. Voice: an agent with one tool

The live agent handles the conversation, but it has one tool with a fixed list of actions, and the server checks every call again.

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#eef1ec","primaryTextColor":"#1c2320","primaryBorderColor":"#9aa59f","secondaryColor":"#e3e8e1","tertiaryColor":"#e3e8e1","lineColor":"#7f8b85","textColor":"#75817a","nodeTextColor":"#1c2320","mainBkg":"#eef1ec","nodeBorder":"#9aa59f","clusterBkg":"#7f8b851f","clusterBorder":"#7f8b8566","titleColor":"#75817a","edgeLabelBackground":"#e3e8e1","actorBkg":"#eef1ec","actorBorder":"#9aa59f","actorTextColor":"#1c2320","actorLineColor":"#7f8b85","signalColor":"#7f8b85","signalTextColor":"#75817a","labelBoxBkgColor":"#eef1ec","labelBoxBorderColor":"#9aa59f","labelTextColor":"#1c2320","loopTextColor":"#75817a","noteBkgColor":"#fbe3d9","noteBorderColor":"#cf4a1d","noteTextColor":"#1c2320","sequenceNumberColor":"#ffffff","transitionColor":"#7f8b85","transitionLabelColor":"#1c2320","stateLabelColor":"#1c2320","stateBkg":"#eef1ec"}}}%%
sequenceDiagram
    participant S as Student
    participant B as Browser
    participant F as Flask server
    participant E as ElevenLabs agent
    B->>F: Start a conversation
    F->>E: Ask for a session, using the secret key
    E-->>F: Short-lived signed link
    F-->>B: Signed link only
    S->>E: "Yes, I'm heading to class"
    E->>B: parking_action: go to class
    B->>F: Check class, permit and lot
    F-->>B: Recommended lot
    B-->>E: The facts it may say
    E-->>S: "Thad Cochran Lot. Open Google Maps?"
```

- The API key stays on the server and lives outside the project folder.
- The model can't send its own links, change a permit, or start a video job.
- If the live agent is unavailable, a tap-to-record mode takes over, capped at 12 seconds and 4 MB per recording. Every step also works with buttons.

## Setup

Tested with Python 3.11.

```bash
git clone https://github.com/abdullahautomates/parklens.git
cd parklens
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
curl -L -o yolo26n.pt https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt
.venv/bin/python app.py
```

- Student app: http://127.0.0.1:5001/student
- Vision dashboard: http://127.0.0.1:5001/

**Voice is optional.** Set `ELEVENLABS_API_KEY`, or put the key in `~/.config/parklens/elevenlabs.key`. For the live agent, also run `.venv/bin/python scripts/setup_elevenlabs_agent.py` once.

**Not included:** the campus footage, the model weights, and the university's two campus map images. The recorded counts for the demo lot are included, so the student app works right away. The in-app map preview shows its markers on a blank background unless you add your own copies of the maps to `static/` as `usm-hattiesburg-parking-zones-2024-25.jpg` and `usm-hattiesburg-visitor-parking.jpg`.

## Tests

```bash
PARKLENS_DISABLE_VOICE=1 .venv/bin/python -m unittest discover -s tests
```

21 tests cover permit rules, recorded counts, voice commands, session signing and input limits. One needs the original footage and is skipped here. `tests/run_browser_qa.py` and `tests/run_headless_qa.py` drive the full app in Chrome, and their video playback checks need the footage too.

## Where things live

| File | What it does |
| :--- | :--- |
| `detector.py` | Runs YOLO, matches vehicles to spaces, writes the annotated video |
| `app.py` | Uploads, space marking, permit rules and recommendations |
| `agent.py`, `agent_config.py` | Live agent sessions and its one typed tool |
| `voice.py`, `voice_intents.py` | Tap-to-record mode and matching speech to campus places |
| `static/`, `templates/` | The student app and the vision dashboard |

## Scope

This is a hackathon prototype. The Thad Cochran counts come from one recording, not a live camera, and cover seven marked spaces rather than the whole lot. Counts for the other lots are simulated, and the class schedule is a demo. Distances are measured on the campus map, not walked, and directions open for the two lots with a known map pin. Live cameras and a real class schedule are the next steps.

## Third-party licenses

Detection uses [Ultralytics YOLO](https://github.com/ultralytics/ultralytics), which is AGPL-3.0. The ElevenLabs browser SDK in `static/vendor/` is MIT, with its license included.
