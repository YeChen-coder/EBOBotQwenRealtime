# EBO Bot × Qwen Realtime — a voice companion that actually moves

[中文版](README_zh.md)

> **This is the third generation of [EBOBotToDigitalPet](https://github.com/YeChen-coder/EBOBotToDigitalPet), rewritten as a separate, local-only project.** If you want the full story — local + cloud, Diagnostic Agent, monitoring dashboard — start with v1.

> **Agora already has a fairly mature voice-agent product of its own: the Conversational AI Engine (called 对话式 AI 引擎 by Shengwang in China).**
>
> Noise suppression, VAD, interruptions, end-of-turn detection and speech recognition are built in. You plug in the LLM and TTS you want, and it can take camera input too. It works in mainland China and overseas. It's closed source, though. If you're starting from nothing, it's the easiest way to get something working.
>
> For context: the robot here is an EBO Air 2S I ordered on December 9, 2025. It has no built-in AI. Its audio and video go through the manufacturer's Agora network, and the Agora account behind the device isn't exposed to users, so as a consumer I can't use Agora's native features directly. If it helps as a reference point, you can think of this project as an open-source implementation of Agora's Conversational AI Engine. Anyway, it still sucks to find out they'd already built the wheel.
>
> <sub>Pricing is on Agora's and Shengwang's websites. It's billed per minute and runs on the developer's own Agora account.</sub>

## Where this sits in the project family

| Generation | Where | What it is |
|---|---|---|
| **v1 — complete edition** | [`EBOBotToDigitalPet` / `main`](https://github.com/YeChen-coder/EBOBotToDigitalPet/tree/main) | The full story and the main entry point. Home Assistant + EBO Engine + OpenAI Realtime voice assistant. It runs on local Docker or on AWS ECS/Fargate (one at a time), with a local Diagnostic Agent, Host Bridge and dashboard for health checks, safe switching, limited recovery, two-level diagnosis and transcript viewing. It also has a development journal. |
| v1 — cloud side | [`EboBotOnAWSCloud`](https://github.com/YeChen-coder/EboBotOnAWSCloud) | The AWS half of v1, kept in its own repository on purpose so local-only users don't have to carry the cloud parts: Fargate deployment (`ca-central-1`, 1 vCPU / 2 GiB), CloudWatch conversation logs, cost and sizing notes, diagnostic tooling. |
| v2 — Frigate edition | [`EBOBotToDigitalPet` / `frigate`](https://github.com/YeChen-coder/EBOBotToDigitalPet/tree/frigate) | A rewrite around Frigate + MQTT, with audio-first family sessions, personal memory and updated local diagnostics. Local only; its AWS migration was never finished. |
| **v3 — this repository** | `EBOBotQwenRealtime` | A ground-up refactor. Home Assistant is gone and the voice backend moves from OpenAI to Qwen (Tongyi Qianwen) Omni Realtime. It is a single self-contained Docker Compose stack, and the robot finally **gets off the dock and moves**: it sees a person, drives over, and goes back to charge when nobody is around. Local only, with no cloud deployment planned. |

The [version guide](https://github.com/YeChen-coder/EBOBotToDigitalPet/blob/main/VERSION-GUIDE.md) in the original repository explains v1 and v2 in detail.

## What v3 does

A home voice assistant for an Enabot EBO robot that **doesn't need a wake word**:

- **Standby listening on the device.** Local Whisper (faster-whisper, CPU) transcribes speech segment by segment. Saying a wake word ("猫猫", "小朋友") wakes it instantly. Anything else goes to a small model (`qwen-plus`), which decides whether the speech was meant for the robot, so TV dialogue and family members talking to each other are ignored.
- **Realtime conversation** with Qwen `qwen3.8-omni-flash-realtime`, including built-in web search. Server VAD is turned off and turn-taking is detected locally, so the robot's own voice can't interrupt it.
- **Visual following (optional).** Frigate (YOLOv9-s, ONNX on the NVIDIA GPU) detects people in the robot's camera feed. The robot turns toward them and approaches. After 5 minutes with nobody in view it does a search spin and returns to the dock. "Go charge" sends it home and keeps it there for a rest period.
- **Dashboard** at `http://127.0.0.1:8099/` with status, live video (WebRTC), conversations and logs.

The project is **self-contained**: the robot adapter (EBO Engine), person detection (Frigate), MQTT and the assistant all live here. It does not depend on `ebo-ai-home`.

## Components

| Service | Role | Location |
|---|---|---|
| `assistant` | Voice assistant + dashboard | Python code in the repository root |
| `ebo-engine` | Enabot cloud protocol adapter (mic, speaker, video, movement) | `engine/`, vendored from [Playcolors-co/ha-enabot](https://github.com/Playcolors-co/ha-enabot) (MIT) with local changes; see `engine/VENDORED.md` |
| `frigate` | Person detection for visual following | `frigate/config.yml` |
| `mosquitto` | Frigate event bus | `frigate/mosquitto.conf` |

Main modules: `runtime.py` (main loop, dashboard API), `conversation.py` (one conversation), `qwen_realtime.py` (Qwen Realtime client), `asr_realtime.py` (separate speech recognition during a conversation: judge first, then hand the turn to the conversation model), `standby_voice.py` (standby wake), `wake_match.py` (wake-word matching by pronunciation), `addressee.py` (is this speech for the robot?), `greeter.py` (greets family members when they come home), `person_tracker.py` (following + auto-docking), `scan_detector.py` (its own double-check during search spins), `ebo_transport.py` (audio transport to the Engine), `monitoring.py` (logs and dashboard), `bedtime.py` (evening chats with Mom).

## Start / stop

- The **Start EBO Assistant** / **Stop EBO Assistant** shortcuts on the desktop (that is, `scripts/start.ps1` and `scripts/stop.ps1`)
- Or from the command line: `docker compose up -d` / `docker compose stop`

The start script starts Docker Desktop if needed → stops the old `ebo-ai-home` container, which would otherwise fight over the robot → brings everything up → waits for readiness → opens the dashboard.

- Dashboard (status, live video, conversations, logs): http://127.0.0.1:8099/
- Robot control panel: http://127.0.0.1:8101/ (no login, bound to localhost)

## Deploying from scratch

1. Install Docker Desktop.
2. Copy `.env.example` to `.env` and fill in your Qwen (DashScope) API key and Engine token.
3. Configure the Engine with your own Enabot account and the app crypto keys. This project does not ship them; see `engine/README.md`. Robot pairing data lives in `data/engine/`.
4. Export the Frigate model `frigate/models/yolov9-s-320.onnx` using the command in [`frigate/models/README.md`](frigate/models/README.md). The weights are GPL-3.0 and are not committed.
5. `docker compose up -d`, or double-click the start script.

To move to another PC, just copy the whole project folder (including `.env`, `data/engine/` and the model file), install Docker Desktop and double-click the start script. The first start builds the images and downloads the Whisper model. For 24/7 use, set Docker Desktop to start at login and keep the PC from sleeping.

## Config and data (never commit or share)

- `.env`: Qwen key, Engine token and feature switches; see `.env.example`
- `data/engine/`: robot account and pairing data (`options.json` etc.)
- `data/`: transcripts, reply recordings (kept 7 days), Whisper model cache, Frigate database
- `data/bedtime_family.txt`: family notes for the bedtime chat (where we live, her likes, messages to pass on, people and things never to bring up); format in `bedtime_family.example.txt`
- `logs/assistant.log`: assistant log (rotated automatically)

> ⚠️ Unofficial hobby project, not affiliated with Enabot. The Engine talks to the Enabot cloud through reverse engineering, using your own account and devices.

---

## Development log

Okay, rant time.

This version adds automatic person-following, and of course that one feature brought a whole new round of problems with it.

I said this before: the camera is a fisheye lens, so it really does need tuning and adapting. The first config I set up was tuned, but it wasn't great. The last round of optimization already fixed how it judges whether a person is near or far, though, so that's not where the problem is.

The core problem is that when it drives forward to chase someone or turns, there isn't enough power to overcome the friction between the wheels and the floor. So chasing people doesn't work very well.

It can be fixed, but I have to wait for my tokens to reset.

There are more problems. First, some context: this project currently runs on my computer, and the EBO bot is half a planet away. My computer has no trouble calling the AI and local latency is fine, but every round trip goes all the way around the Earth, so the baseline latency is already high, at least 2 to 2.5 seconds.

Earlier I added a filter layer because the Qwen model has no built-in noise reduction. Without noise reduction there's no way to filter out the TV in the room, so that part has to be handled by me. I explained the approach before: an extra layer where a small model first decides whether the current sentence is actually the user talking to the robot.

But stack up filtering layer after filtering layer on top of the network latency, and now the user says something and waits 5 seconds for an answer. That easily leads to this: the user says the first sentence, pauses a little, starts the second one, and only then does the robot return and read out its answer to the first. There's always a huge gap between it and the user. I tested it myself, and 5 seconds really is too long.

This one is easy to solve, though: once it's deployed on the computer next to the robot (my family's computer), all of this goes away. So I'm setting it aside. It's not the core problem yet.

The really serious problem is in this screenshot, from yesterday's log: it started repeating itself again. To be fair, since I gave it two layers of transcription the number of repeats has already been cut in half, but even halved it still repeated itself several times. That's the real problem.

<img width="551" height="628" alt="image" src="https://github.com/user-attachments/assets/47248552-5a2a-4ff2-b39d-7874fc31a76f" />

Below is Claude Code's analysis, but honestly I didn't really get it.

I genuinely don't understand why TV audio or short videos on a phone would produce this "same phrase three times" thing. I couldn't figure out what the scenario actually is, so naturally I didn't get where the problem was coming from either. Anyway, let's just run its fix first.

The root cause of all of this is really noise reduction. When I used OpenAI's Realtime model, it was very good at telling apart TV audio, things falling on the floor and other noise, so this problem simply didn't exist with OpenAI Realtime. But Qwen doesn't support that, so it still needs some adapting to the real physical environment.

claude code:

Why it kept repeating "我在听" ("I'm listening"):

False wake: at 02:53 the TV was on, and Whisper produced a classic hallucination, "做一件事做一件事做一件事" (one phrase repeated three times). The AI judge took it as someone talking to the robot and woke it.
My timeout rule did the rest: after each turn the program waits for Qwen’s transcript. Under the old rule, if it wasn’t back within 6 seconds it replied anyway. Qwen’s transcription of TV noise is often slow (over 6 seconds) and comes back empty, so the model received empty turns again and again and could only answer "我在听".
It couldn’t stop:
Late transcripts were applied to the next turn as that turn’s text.
Each of those replies counted as activity, so the conversation never timed out. It went on for nearly half an hour.

Fixes:

No more blind reply on timeout: if Qwen’s transcript isn’t back within 3 seconds, this turn’s audio is transcribed with local Whisper instead (about 0.5 seconds). Empty means silence; real speech is still answered.
Transcripts are matched by turn ID: late ones are discarded, never applied to another turn.
Repeated-phrase hallucinations are filtered: text like "做一件事做一件事做一件事" no longer wakes it. Ordinary repetition like "你好你好" is unaffected.

---

Anyway, something broke again. See this screenshot. It's a bit blurry because the room was very dark at the time.

The white thing in the bottom-right corner is the charging dock. But the dock is facing away, so the little robot can't pick up its signal at all, and it just spun perfectly in place, several times. I tried many times and it never managed to get back onto the dock by itself.

A hardware design problem like this is honestly not something I think I can fix on the software side. I'm pretty lost right now.

<img width="1705" height="858" alt="image" src="https://github.com/user-attachments/assets/a2f65124-3300-409e-8bae-0537e4e25715" />

No fix for now; I handled it manually. Actually no, this problem is pretty big.

I logged into the official app and manually sent the command to go back:

1. I could clearly see the dock in the video (night vision was definitely on, and the dock was definitely in the bottom-right corner).
   
2. I also manually adjusted its position to make sure it wasn't facing completely away from the dock.
   
3. It still skipped past the dock and kept driving forward. Something is definitely very wrong here.

Also, the feature I set up was: when the user tells it to go back, it triggers the return-to-dock command by itself. But look at the chat log below: that command was never sent.

What I'm seeing on the camera, and what the user is telling me, both say it only replied and didn't actually move at all. Looking into this now.

<img width="462" height="232" alt="image" src="https://github.com/user-attachments/assets/45115599-2862-4ea7-b0b4-75a21f13819f" />

Cause: the user said "嗯，回去吧" ("mm, go back") and "回去吧" ("go back"), without the word "充电" ("charge"). My program only considers returning to the dock when it sees words like "充电" ("charge"), "回窝" ("back to your nest") or "回去休息" ("go back and rest"), so neither sentence triggered it. But the conversation model understood the meaning, and the prompt says "if someone tells you to go back, you'll go back automatically", so it agreed, "好嘞，我这就回去充电啦" ("Okay, heading back to charge now"), while no command was actually sent. - One more note: this layer currently uses a local Whisper model, and I picked base because it's faster. On my computer, base takes about 0.3 seconds per inference; go one size up and it gets slower. I think there's room to optimize here, so I switched it to small. But since it won't end up running on my computer but on my family's, and the two machines have different specs, whether the CPU usage will get in the way of their everyday use can only be found out by putting it on their computer once things are mostly done and running some real tests there. So I'm not digging into this one for now.

Then I noticed another problem: speech recognition sometimes hears "充电" (chōngdiàn, "charge") as "通电" (tōngdiàn, "power on"). So the keyword isn't matched, and nothing is triggered. The fix is to make the trigger words easier to hit: "通电", "通电吧", "回去" ("go back"), "回家" ("go home") and so on. Just add all of them.

Since we're here, let me walk through the current filtering logic.

Split into local and cloud:

**Local (runs on this computer, free)**

| Purpose | What exactly |
|---|---|
| Detect "someone finished a sentence" | WebRTC VAD (`webrtcvad`, aggressiveness level 2). Not an AI model, a voice-activity detection algorithm |
| Transcribe speech while in standby | **Whisper small** (faster-whisper build, model `Systran/faster-whisper-small`, CPU, int8 quantization), fixed to Chinese |
| Filter out non-speech before transcribing | **Silero VAD** (small model bundled with faster-whisper) |
| Traditional → Simplified Chinese | OpenCC (text conversion tool, not a model) |
| Match wake words by pronunciation | pypinyin to pinyin + pronunciation-similarity rules (tools, not models) |
| Detect people in the video (normal following) | **YOLOv9-s**, 320×320 input, running in **Frigate** on the NVIDIA GPU (ONNX / CUDA), video decoded on the GPU too |
| Double-check during search spins | The same **YOLOv9-s 320** model, running on CPU via onnxruntime |
| Robot microphone noise reduction | Built-in noise reduction of the Agora SDK, enabled in the Engine |

**Cloud (Alibaba Cloud Model Studio / Qwen, pay per use)**

| Purpose | Model |
|---|---|
| Realtime voice conversation (listens and speaks directly) | **`qwen3.8-omni-flash-realtime`**, voice: **Long'an Lingxin `longanlingxin`**, web search on |
| Transcribe the user's speech during conversation (to decide whether to answer, and for the log) | **`qwen3-asr-flash-realtime`** |
| Decide "is this for the robot?", "is this asking it to go charge?", "is this asking it to shut up?" | **`qwen-plus`** (text model, answers yes/no only) |

- Whisper small: about **2.6 seconds** per sentence on this computer; base used to be about 0.75 seconds.
- YOLOv9-s: about **10–18 ms** per detection in Frigate; about 70–100 ms per check during search spins (full frame plus left and right halves, 3 detections in total).

Below is the full pipeline. It's too long, so I'm pasting it straight in. Claude Code explains it pretty clearly:

Okay, here it is step by step, with the model or tool used at each step.

## 1. Voice

**A. Standby (no conversation yet)**
1. **Hear sound, decide the sentence is finished** (pause of about 0.9 s): WebRTC VAD, a local voice-detection algorithm, not an AI model.
2. **Transcribe**: local **Whisper small** (`Systran/faster-whisper-small`, CPU). Before transcribing, **Silero VAD** (bundled with faster-whisper) filters out non-speech; afterwards **OpenCC** converts Traditional to Simplified Chinese.
3. **Drop useless text** (empty, "嗯嗯" ("mm-hmm"), the same word repeated several times, stray English fragments): local rules.
4. **In quiet mode?** (someone said "shut up" within the last 18 minutes): only wake words are accepted, everything else is ignored, no cloud model is called.
5. **Is it a "shut up" type phrase?** Check keywords locally first; if there's a hit, ask cloud **`qwen-plus`** to confirm. Confirmed → enter quiet mode.
6. **Is it a "go charge" type phrase?** Check keywords locally by pronunciation ("空店" kōngdiàn and "通店" tōngdiàn count too); if there's a hit, ask **`qwen-plus`** to confirm. Confirmed → return to the dock, **no following for 18 minutes**.
7. **Is there a wake word, "猫猫 / 小朋友" ("kitty / little one")?** Convert to pinyin with **pypinyin** and compare by pronunciation ("毛毛" and "小盆友" count too), all done locally. Yes → wake immediately.
8. **No wake word** → ask **`qwen-plus`** "is this for the robot?", also looking at what it heard in the last minute, to block out the TV. Yes → wake.

**B. During a conversation**

The full path of one sentence (Toronto is the computer running the program):

```
Family home in China: a family member speaks
  │  ① robot microphone → Agora → Toronto (received by the Engine)
  ▼
Toronto: the program
  │  ② locally it only decides "is someone talking, have they finished" (WebRTC VAD)
  │     while they talk, the audio is compressed to Opus and pushed to ↓
  ▼
Aliyun Beijing: qwen3-asr-flash-realtime speech recognition → text sent back to Toronto
  ▼
Toronto: the program's checks
  │  ③ no content / just noise → no answer
  │     "shut up" or "go charge" type sentences, or unsure whether it's talking to the robot
  │     → ask qwen-plus in Beijing once more
  │     (a reply within 20 s of the robot speaking counts as talking to it, no need to ask)
  ▼
Aliyun Beijing: qwen3.8-omni-flash-realtime conversation model
  │  ④ the program sends the TEXT; the model streams the spoken answer back to Toronto as it goes
  ▼
Toronto → Engine → Agora → the robot's speaker at the family home in China
     ⑤ each bit of audio is forwarded as soon as it arrives, without waiting for the whole sentence
```

1. **Decide the sentence is finished**: WebRTC VAD (local).
2. **Send the audio to speech recognition while the person talks**: cloud **`qwen3-asr-flash-realtime`**, compressed to Opus first.
3. **Get the text of this sentence**: the recognition result comes back once they finish; if it's not back in 3 seconds, local **Whisper small** listens again.
4. **No content** → don't answer.
5. **"Shut up" type** (confirmed by **`qwen-plus`**) → don't answer, end the conversation, enter quiet mode. Same when the model itself promises to stay quiet ("I'll just sit here quietly"; local keywords, confirmed by **`qwen-plus`**): the session ends once that sentence finishes and quiet mode starts, instead of staying open until the idle timeout.
6. **Not talking to it** (judged by **`qwen-plus`**, e.g. TV audio) → don't answer.
7. **"Go charge" type** (confirmed by **`qwen-plus`**) → return to the dock, no following for 18 minutes, and answer as usual. If it says "I'm heading back now" by itself, a local rule makes it actually go back too.
8. **Normal answer**: the text of the sentence is sent to **`qwen3.8-omni-flash-realtime`**, which answers directly in voice, using the **Long'an Lingxin (`longanlingxin`)** voice, with web search when needed.
9. **No real interaction for 4.5 minutes** → end the conversation, back to standby.

Also, before the robot's microphone audio enters any of the above, it goes through **Agora SDK noise reduction**, which happens in the Engine.

## 2. Vision (visual following)

**A. Watching for people**
1. **Get the video**: the Engine turns the robot camera feed into a video stream, **640×360 at 5 fps**.
2. **Detect people**: **Frigate** runs **YOLOv9-s (320×320 input, ONNX, NVIDIA GPU)** on the regions of the frame that changed.
3. **Threshold for "person"**: single-frame score ≥ 0.5 to start tracking; median score over several frames ≥ **0.6**; box area ≥ **2500 pixels** (tiny ones, like silhouettes outside the window, don't count). Only then is our program notified.
4. **Our program filters again**: drop boxes that are too small, drop "ghost boxes" that wrap around a real person; keep following the current person, or if there isn't one, pick the largest person in the frame.

**B. How it follows (local rules, no model)**
1. **On the dock** → drive straight out first (speed 70, 2.5 s); never spin in place on the dock.
2. **Person not centered** (off by more than 6 degrees) → **turn by angle**, all in one go (up to 60 degrees).
3. **Centered, person still far away** (box height under half the frame) → drive forward: 2 s if very far, 1.2 s if a bit far, speed 70.
4. **Too close** (box height ≥ 80%) → stop, **never reverse**.
5. **A person it has already centered on who hasn't moved** (e.g. sleeping, watching TV) → stop readjusting.
6. After every move, wait for the video to settle and a fresh detection before deciding the next step.
7. **Don't move when**: the assistant is paused, someone is talking, the 18-minute cooldown after "go charge" is running, the robot's state hasn't updated for over 30 seconds, or docking kept failing and it's waiting to be put back.

**C. When nobody is found**
1. **No person seen for 5 minutes**:
   - Not far from the dock, or position uncertain (e.g. the program just restarted) → **go straight back to the dock**.
   - Far away → **search spin**.
2. **Search spin**: turn 30 degrees at a time, 24 times (two full turns). At each stop, check with its own **YOLOv9-s 320 (onnxruntime, CPU)**: threshold 0.5, one check each on the full frame and the left and right halves; check again 1 second later, and it only counts if both checks see someone.
3. Person found → stop spinning, turn over and follow. Two full turns and still nobody → back to the dock. If it still isn't charging 5 minutes after returning, try again (without another search spin). After 5 attempts in a row without charging it stops trying and waits to be put back; it resumes once it's charging or when "End cooldown" is pressed on the dashboard.

**D. Periodic background tasks**
- **Every 10 seconds**, read the robot's status (charging or not) to tell whether it's on the dock. The robot normally reports every 2 seconds; if there has been no report for over 30 seconds, the status counts as unknown and isn't trusted.
- If **desktop mode** is on, turn it off automatically (the robot is always on the floor).
- **Every 6 hours**, set night vision to "auto".

---

Next, a problem that was purely a coincidence. It isn't a real problem.

The setup is: if the user tells it to go charge, it goes back to the dock and cools down for 10 minutes, because in that situation the user usually doesn't want to be bothered. But just now I watched the user using it, and I'm sure it hadn't been 10 minutes yet when the little robot, back on the dock, suddenly shot right back out.

That turned out to be a mix-up, though: after looking into it, it was only because I'm still fixing bugs constantly, and right at that moment Claude Code sent it a redeploy command. The service restarted, and it forgot all about the 10-minute cooldown.

I don't think this matters. In daily use it won't be redeployed or restarted often, so in everyday scenarios it's not a problem and I don't need to worry about it.

While I'm on this: I actually think 10 minutes may be a bit short, especially for long-term use at home. So for now I've changed it to 18 minutes.

If it still feels short later, I'll raise it to 25 minutes; if it's too long, I'll bring it down to around 13–14 minutes.

One more thing: since I'm still in a phase of frequent restarts and performance debugging, and I don't want to bother my family too much, I added a manual cooldown button to the dashboard.

That way I can take control on my side and set a cooldown period (the status refreshes every 10 seconds, so sometimes there's a delay. That's not a problem, it's expected. Just wait a little and the status will refresh). It saves the case where it restarts, sees someone, and all the talking comes pouring out again. Basically, a little care for the developer's (that is, my) cardiovascular health.

My family hasn't said anything about it; it's just me getting worked up watching it. I also added a matching "end cooldown, back to work" function while I was at it.

Current dashboard:

Chinese version:

<img width="1763" height="1289" alt="Screenshot_19-10-2026_132026_127 0 0 1" src="https://github.com/user-attachments/assets/b1033504-d763-4b9e-bd6f-133397ed3974" />

English version:

<img width="1868" height="1425" alt="Screenshot_19-10-2026_132222_127 0 0 1" src="https://github.com/user-attachments/assets/2b360bcb-82b1-422b-804e-7512d90985cd" />

---

The free Qwen quota ran out, so while I was at it I checked the current usage. It has been running for 4 days anyway.

I went through the usage spreadsheet against `logs/assistant.log`. There are no background jobs quietly running up the bill; the money mostly went into a few long "chatting with the TV" sessions.

610 calls in 4 days, all from the same API key and the same IP.

| Model | Calls | Input tokens | Share |
|---|---|---|---|
| qwen3.8-omni-flash-realtime (voice conversation) | 39 | **785k** | about 82% |
| qwen-plus / flash / turbo (deciding "is this for the robot?") | 571 | 175k | small: about 300 tokens per call, 1 output token |

**Within the voice conversations, 3 sessions account for about 80%:**

| Local time | Duration | Input tokens | What the log shows |
|---|---|---|---|
| 10-17 07:51 | 29 min (hit the limit) | **450k (57%)** | Whisper misheard TV audio as "以下是简体的字。" ("the following is simplified text"), took it as a wake-up and opened a session. There was no "is this for me?" check yet, so the robot replied to TV drama lines 86 times |
| 10-18 01:42 | 29 min (hit the limit) | 87k | TV on in the middle of the night: it heard 292 utterances and replied 22 times |
| 10-18 02:53 | 29 min (hit the limit) | 93k | The "嗯，我在听" ("mm, I'm listening") loop: 24 replies |

The last two problems were already fixed in `144a61a` (the "I'm listening" loop) and `6ee8d8d` (idle timeout). Since 10-19, voice conversation usage is down to 30k–70k tokens a day.

All in all, the token usage is fine now.

One thing did worry me, though: the logic that decides whether a sound comes from the TV used to commit the audio into the main conversation first and only then decide. That way, TV or video audio drags the whole chat off course.

So I reworked it and split them apart: a separate connection with the same model does the speech recognition, and the decision happens there.

As for why speech recognition has to go through an API: local Whisper takes too long (and above all Whisper still eats a lot of the computer's compute. If you turn its recognition mode up to make it more accurate, processing time really does multiply, to about two or three seconds; that's really not an option). It's not that it would add a huge amount of latency, but the setup already has a big geographic distance baked in, and I'm not keen on adding more time on top of that.

claude code addendum (10-20):

**1. After the split, each turn in a conversation goes like this**

1. Local WebRTC VAD decides the sentence is finished (unchanged).
2. While the person is talking, the audio streams to a separate recognition connection, **`qwen3-asr-flash-realtime`** (`asr_realtime.py`). **It is not sent to the conversation model.**
3. Once they finish, the recognition connection returns the text in 0.5–1.4 s. The conversation model's built-in transcription used to take 1.6 s at the median, and over 5 s when slow.
4. The same checks as before: no content, not talking to it, asking it to shut up, asking it to go charge.
5. Only if it is going to answer is this turn's audio sent to **`qwen3.8-omni-flash-realtime`** in one go, which then answers. For turns it doesn't answer, the conversation model never hears anything at all.

That is how steps 2 and 3 in "B. During a conversation" above have changed. If the recognition connection drops, it falls back to local Whisper and reconnects in the background (in testing it was back about 1 s after dropping); tested after 280 s idle, the connection was still up.

**2. A pitfall: `clear` doesn't clear**

The original plan was to stream the audio to the conversation model while the person talks, and use `input_audio_buffer.clear` to throw it away when not answering. Testing showed that as soon as the sentence ends with silence (real recordings always do), the server has already cut it into a segment and stored it, and `clear` doesn't remove it. Worse, the next commit then submits the sentence that should have been thrown away, and the sentence that actually needs an answer is lost. This behavior isn't documented.

So it now decides first and sends in one go. The cost is that the voice starts 0.2–0.9 s later, which the faster recognition offsets almost exactly; overall waiting time is about the same as before.

**3. How it got dragged off course before the change (verbatim from the logs)**

- 10-19 morning: a stretch of TV drama full of swearing got into the context. Afterwards Mom said "其实我记得我怎么去过哈尔滨呢？也去旅游去" ("actually, I remember going to Harbin, on a trip too"), and it replied "听你这一通说下来，感觉你心里憋屈得厉害……" ("listening to all that, you sound really frustrated…").
- 10-20 morning: some music got into the context. First it said "这歌听着挺温柔，是《小幸运》吧" ("this song sounds gentle, is it 'A Little Happiness'?"); Mom asked "今天多少？" ("what is it today?"), and it answered "我听着像是《小幸运》，田馥甄唱的。" ("sounds like 'A Little Happiness' to me, sung by Hebe Tien.").

In these sessions, 64%–96% of the turns were TV, music or noise. Those turns transcribed as empty, but their audio still went into the context.

**4. The "谢谢" ("thank you") false wake-ups**

On 10-20 at 06:02, 07:36 and 10:58, it was woken by "谢谢" three times. It turned out local Whisper made the word up on noise; nobody was speaking. The same audio sent to Qwen for recognition came back empty.

Whisper's training data contains a huge amount of video subtitles, and videos often end with "谢谢观看" ("thanks for watching") or "谢谢大家" ("thank you all"), so on silence and noise it easily produces phrases like these. All three happened after Whisper was switched from base to small on 10-19 (base made up "请用简体字" ("please use simplified characters") instead).

The fix: in standby, if the whole sentence is only a stock phrase like "谢谢", "谢谢你" or "谢谢大家" and there is no wake word, it doesn't wake. "谢谢你猫猫" ("thank you, kitty") still wakes it.

**5. Also**

- Every reply now writes a usage line to the log, `Response completed; usage: input …`, so checking the bill no longer involves guesswork.
- Web search stays on. In the logs, text tokens per reply stayed steady at 1,200–1,350 and never looked like an actual web search happened. Having it on adds a fixed ~300 tokens per reply (the search tool's description), which is acceptable.
- The new recognition connection is billed per second (¥0.00033/s), only for the speech segments: well under ¥1 a day.

---



Fixed a few more problems today. A quick look back while I'm at it:

1. Filtering out track noise
I noticed the transcripts kept showing "嗯嗯" ("mm-hmm") noise. After looking into it, it turned out to be the sound of the robot's tracks. The tracks make quite a racket when they move, and the noise went straight into the microphone. That noise is now filtered out.
<img width="150" height="392" alt="image" src="https://github.com/user-attachments/assets/835604b0-02aa-4423-9ba5-4dd042969282" />

2. Time zone fix
I'd already built the feature where it goes to greet my family when they get home from work, but once it went live it seemed to do nothing at all; the robot didn't say a word. I checked and found a time zone problem: the robot is deployed on the other side of the planet, 12 hours apart, and the time zone check was somehow using my local time. So when my family got home from work at 7 or 8 in the evening, the robot thought it was 7 or 8 in the morning, and of course it didn't behave. The time zone now uses local time in China.
3. Morning weather brief
Added a scheduled morning weather brief: it calls a weather API, turns the local weather into audio and plays it on a schedule. There's conflict handling here too: if someone is talking at the time, it waits and plays after they finish. Very routine ordering.
4. Memory architecture pitfall (the big core problem)
Everything above is small stuff. The real big problem is that the mess here finally blew up.

The approach from the 0-to-1 stage, go fast, get it running first and worry later, "charging headlong to pick a rose petal out of the swamp," really does need to change now that we're in the 1-to-100 stage. When I had Claude Code do the V3 refactor, I told it clearly that memory is two layers (carried over from my other project, Specter). That's also how the earlier OpenAI-based V2 with Frigate worked, and it always worked well.

Then in this V3 refactor, Claude Code forgot all about it. It never mentioned memory, and whenever something came up it just put everything into the prompt in the environment variables. I vaguely felt something was off at the time, but I trusted it too much. I thought it was a deliberate design meant to make the identity information stick better. The blame here is half mine, half its.

Digging in, I found it never used the two-layer memory architecture at all. The folder was created, but no code used it. So on memory, it had gone straight back to the original V1: the robot had no memory at all, and nothing was left once a conversation ended. Time-sensitive states like "not feeling well" were written straight into the prompt in the environment variables, so the robot kept asking about them over and over.

I've now had Claude Code put the two-layer architecture back. From now on, development still needs a spec as the standard to keep things in line. Opus 5.5 is much smarter than me, but I really can't trust it blindly.

4. Takeaways from the Claude Code best practices blog
Yesterday I finally finished reading Anthropic's Claude Code Best Practices blog post. Anthropic really does have a hacker and engineer spirit, mostly in how it handles control over the context window, giving users a lot of freedom and flexibility. Most of it didn't leave a deep impression on one read, but I did learn one really practical trick: use /btw (by the way) to slip in an instruction without touching the main conversation's context at all. I'm already using /btw to have it check deployment status, see whether something is live, troubleshoot, and check that the day's run is normal. This feature is really great. Reading the docs does pay off.

---

Ugh, not writing things down right after I finish really doesn't work. A couple of days ago I changed some stuff in a daze, and now I've forgotten all of it. Thinking back, these were the main changes:

1. Adjusted the announcement time:
Looking at the run logs, the weather forecast was originally set to play at 6 a.m. every day (generated 15 minutes ahead). But the logs showed my family usually gets up around 5:30, and by 6 they've sometimes already left the house, so the time really had to change.
2. Morning announcement now goes through the conversation:
Before, the morning announcement didn't enter the conversation; it played a pre-recorded audio clip. That broke the context: if my family wanted to talk to it and asked "What did you just say? Say it again," there was no record of it speaking in the context window, so it would answer "I didn't say anything." Now the script is handed to it directly, and it proactively starts a conversation on a schedule each morning, so the follow-up conversation flows naturally.
3. Phone-call false triggers and quiet mode improvements:
When I was on the phone with my family, the call audio easily triggered the little bot by mistake, and it would jump in and talk over us. I'd built a quiet mode before, but my family's commands during calls often weren't phrased exactly right, so it didn't work well. This time I made two improvements:
(a) Relaxed the voice filtering in false-trigger situations: as soon as a family member says something like "quiet" or "shut up," it stays quiet for a while
(b) Added "Quiet" and "Cancel quiet" buttons to my dashboard

Also, I noticed my family has been going to bed pretty late, so I wanted it to keep them company in the evening and nudge them toward bed. Based on their interests, I added things like news they'd care about. At a scheduled time in the evening, if someone is home and hasn't already been talking to it, it will proactively bring up some gossip or news.

That said, all of the above is very personalized. The workflow is a bit too personalized, so honestly it's not much use as a reference.

I did find another problem, though. Oh, I forgot to mention: in the morning it proactively moves forward a bit and turns around. Because of how my place is set up, its back is against a cabinet when it's on the charging dock, so I adjusted the route so it doesn't start by facing the cabinet and banging its head. That's also very personalized. I think the morning routine is tuned pretty well now, but the evening one, from what I saw in the logs, still isn't great for some reason; it isn't proactive enough. The evening part could use more tuning. But that probably won't happen in the current five-hour session: Claude Code has its limits, the first write already burns a lot of tokens, and I'm busy with something else right now, so I can't be that wasteful in my near-term sessions.

---

Moving Frigate to the GPU
Why this change? My computer started stuttering while I was gaming. It turned out Frigate was decoding video and running person detection on the CPU, eating up to ~9 cores. So I did a round of optimization: Frigate now decodes video (NVDEC) and runs YOLOv9 detection (ONNX / CUDA) on the RTX 4070 SUPER, and the CPU is left for games. Detection takes about 5 ms per frame on the GPU. - This is an addendum from about a week later: it seems this really wasn't Frigate's fault. There's no way to verify now what exactly happened back then, but the gaming stutter was very likely a port problem. That's another really bizarre story; let's start from the creation of the world. Just kidding.

Let me briefly explain the problem, starting with how it came up. A couple of nights ago I wanted to print something and found the printer wasn't working; nothing would print. I needed the file urgently, so fine, I told Codex (never mind how Codex went about it) to just get it printed for me. My printer had already been switched between Wi-Fi networks three times, so it did have some connection issues, though I remembered fixing those before. This time, at first, I just figured the connection was acting up again, an IP mismatch or something, and didn't think much of it. But then I watched Codex try to print and it struggled too, in a way I don't quite know how to describe. Normally it's just a PDF: you click Print and the printer spits out the pages one after another, right? Not this time. I don't know what Codex was doing, but it turned every page into its own job: print one page, check, then start the next print job for the next page. It wasn't printing file by file, it was printing page by page.

So we looked into what was going on, and it told me the ephemeral ports on my computer were exhausted. I was stunned. I do have basic troubleshooting instincts: I had suspected that CPU usage was too high, or that memory was full or something. But Task Manager showed nothing wrong at all, and port exhaustion doesn't show up in Task Manager. It only came out later. Then the question was: how did the ports get used up?

My computer is pretty good, and the culprit turned out to be something from half a year ago: a screen-time tracking app I vibe-coded that runs locally on my computer. It's incredibly useful, I really am a genius, and it had been running very stably on my computer for months without a single problem, so I never suspected it. Then there was the TCP handshake business: the problem was its TCP four-way goodbye. When the local server side found it couldn't reach the program, it didn't finish the goodbye and never released each connection, so it just kept holding them.

That raises the question of why it wasn't noticed before. After all, it had run stably for months, and I hadn't touched its code since. That's because it restarts automatically at 4 a.m. every day, which released the ports it had been holding. So somehow these two bugs worked together. Well, not really bugs; they just happened to cancel each other out.

Of course it got fixed in the end, and the fix was simple: make the server side properly release the connection's port during the four-way goodbye instead of holding on to the connection. That settled it very easily. All I'm saying is that the gaming problem back then really may not have been Frigate's fault.

---

Looking for noise reduction: GLM is too expensive, and the Qwen connection stays off WebRTC (11-05)
It started with the TV being too loud and me looking for noise reduction. v1 used OpenAI, which has far-field noise reduction (far_field), so even with the TV on it rarely got falsely triggered. Qwen's realtime API has no such setting.

First I looked at other providers: Zhipu's GLM-Realtime has built-in noise reduction and a far-field mode. But it charges by the minute (¥0.18–0.3 per minute), while Qwen charges by tokens. Based on my family's actual usage, GLM would cost more than 10 times as much, possibly dozens of times more. The robot is silent most of the time, so per-minute billing is a bad deal, and I didn't use it.

Then Qwen itself: its docs say that connecting over WebRTC comes with "built-in echo cancellation and noise reduction", and we use WebSocket now, so I considered switching.

In the end I didn't switch either, for three reasons:
1. The noise reduction most likely wouldn't apply: the docs' example relies on a browser, while on a server we can only use a Python library (aiortc), and that noise reduction is probably the browser's own. Even if it worked, it would likely be about the same as the Agora noise reduction that's already on.
2. A big rewrite: WebRTC doesn't support manual mode, so audio goes straight into the conversation model. "Deciding whether it's being talked to", "sending the text to the model" and "pushing audio to the robot's speaker" would all have to be rebuilt.
3. More expensive: right now the conversation model gets text (¥1.5 per million tokens); after switching it would get audio (¥6 per million tokens).

At the time I tried the cheaper semantic_vad first (letting the server decide when a sentence ends). After one evening it missed too much, so it wasn't used.

Addendum (11-08): WebRTC compresses audio with Opus, so if we had switched back then, the slow-upload problem below might have been milder. But the speech recognition path now sends Opus directly, so the bandwidth problem is solved, and the three reasons above still hold, so it's still not worth switching.


---

The robot suddenly stopped talking (11-08)
My family said the robot was ignoring them, and the dashboard was full of "No transcript within 8s; ignoring turn".

The problem: the program runs on my side (Toronto), and what my family says has to be sent from here to Aliyun in Beijing to be turned into text. In the Chinese evening (after 5 p.m. Beijing time) the cross-border link gets throttled, and uploads from here to Beijing drop to about 35 KB/s, while the original audio format (PCM) needs about 43 KB every second. What can't get through keeps piling up, the text comes back later and later, and in the end it was more than 30 seconds late. The program waits 8 seconds for the text; when nothing arrives it assumes nobody spoke, so the robot didn't answer anything.

The fix: compress the audio to Opus before sending it to speech recognition. It's about a tenth of the data, and the recognized text is just as accurate. In a test with 90 seconds of nonstop speech, the text always came back within 2 seconds; before, it took up to 26 seconds and the connection even dropped midway.

Once the program moves to a server in China, this problem goes away: the robot, the program and Aliyun will all be in China, with no need to go through the throttled cross-border link.

Full story (timeline, how it was found, technical details): [docs/incident-2026-11-08-robot-silent.md](docs/incident-2026-11-08-robot-silent.md)

---

The robot replied in text, but with no sound (11-08)
After the speech recognition problem above was fixed, the robot's text replies showed up on the dashboard, but my family still couldn't hear it talk.

The problem: the Agora call credentials the robot uses expire after about 24 hours, so the program renews them automatically every 20 hours, disconnecting and reconnecting when it does. The renewal code skipped a step: it didn't first stop the thread that pushes audio to the robot. That thread kept pushing audio into the old, already-closed connection without any error, so the logs still said "played N ms", while the new connection never actually made a sound. After the renewal on the evening of 11-07 (Toronto time), the robot was mute for about 13 hours. When my family said in the morning that it wasn't talking, it was really two problems at once: slow recognition and no sound.

The fix: stop the old audio thread before renewing, the same way it's already done when waking the robot up. After a restart I listened in and could hear it answer again.

Full story (timeline, how it was found, technical details): [docs/incident-2026-11-08-robot-silent.md](docs/incident-2026-11-08-robot-silent.md)

---

Moving to a cloud server in China: how big a machine, and how much (11-08)
The problem: the program runs on my side, far from both the robot and Aliyun, and it gets hit by cross-border throttling in the evening. So I plan to move it to a cloud server at Aliyun in Beijing. Before moving, I needed to know how big a machine it needs, what it costs per month, and whether memory use can come down.

What I found:
- Size: the three main containers use about 4 GB of memory right now. 4 cores / 8 GB is the safe choice; after some slimming down, 2 cores / 4 GB will very likely be enough. It has to be an x86 machine (the Agora SDK the robot uses only comes for x86), and there's no need to pay for a GPU.
- Price: an Aliyun lightweight server with 4 cores / 8 GB is about 220 yuan a month if paid monthly, which is the most expensive way to buy it; paid yearly it's about 1159 yuan, under 100 yuan a month. 2 cores / 4 GB is about 199 yuan a year on promotion. No three-year plans.
- Merging the containers into one or two doesn't save memory. A container just keeps programs apart and uses almost no memory itself; the memory is used by the programs inside, and putting them together adds up to the same amount.
- What actually saves memory: moving Frigate from the GPU back to the CPU. Right now its detection process uses 1.1 GB, mostly because it loads the GPU libraries; on the CPU it should need only two or three hundred MB, saving about 800 MB. Switching Whisper to a smaller model saves a few hundred MB more. Detection on the CPU is just as accurate, only a few tens of milliseconds slower per frame, which you can't notice when it's following someone.
- Why there are two copies of the YOLO model: Frigate only looks at the parts of the picture that move, and it has to see a person several times in a row before it counts, so someone lying still on the sofa often gets missed. So when the robot turns around looking for someone, the assistant takes its own snapshot at each stop and looks again carefully with the same YOLO. Same eyes, two ways of using them, so this copy stays.

Next: rent a pay-by-the-hour machine for two or three days, run the whole thing on it for one night limited to 2 cores / 4 GB, and buy 2 cores / 4 GB if it holds up. The detailed plan is in docs/china-cloud-plan.md.

---

Today I went through some of the servers offered by cloud providers in China, and they really are pretty expensive. The program's minimum requirement is 2 cores / 4 GB, and honestly 2 cores / 4 GB is really tight. A 2-core / 4 GB machine costs about 150–200 yuan a year, and that's already a promotional price, already a very good deal. If you buy it properly, the real price should be around 500 yuan a year. This program is actually pretty heavy, really pretty heavy: it's demanding on CPU, and it definitely needs a dedicated CPU. So 4 cores / 8 GB is really the most reasonable, most suitable setup for it. I don't want the program to wobble every day because of some silly problem like the server's CPU or memory mysteriously maxing out. If maintenance means wearing myself out every day because the hardware can't keep up, that's not worth anything. So then, what does 4 cores / 8 GB look like right now? I had muse go through the big and small, old and new cloud providers in China, and the price is basically 500–1000 a year. Personally I feel that's close to 1000 a year, because 500 is really rare: the only one at 500 is Huawei's HECS 4-core / 8 GB. And it isn't even really 500, since bandwidth is charged separately, and I haven't added bandwidth in yet. Anyway, for 4 cores / 8 GB, basically every provider, mainstream or not, wants eight or nine hundred for a year, 900 to just over 1000. That's a really bad deal; I'd be better off buying a small PC myself. But if I buy a small PC and keep it at the family home in China, the problem is that I'm not there, and with tech-heavy problems like this it's hard to manage when I'm not there. So, all things considered, let's really put off the question of moving the deployment. I've asked muse to keep watching this for me. If a really, really good deal comes up, I might start thinking about it again. But if it stays like this, this cost-ineffective, then honestly I can live with the program as it is now.

---

Local Whisper as of 11-08
Current model: **Whisper small** (faster-whisper, CPU, int8).

It launched with base on 10-17 and switched to small on 10-19, because small is better at Chinese. Measured back then: base took about 0.75 s per sentence, small about 2.6 s.

Measured from the logs: when small actually produces text, it usually takes 1.0–1.3 s; the slowest 10% take over 2.2 s.

How many times it ran (10-17 to 11-08, 23 days):

| Where it's used | Runs | Produced text | Notes |
|---|---|---|---|
| Listening for wake-up in standby | 62,698 (about 2,700 a day) | 1,039 (about 1.7%) | Outside a conversation, every stretch of sound goes through Whisper |
| Backup during a conversation | 2,664 (38% of 7,076 turns) | 271 (184 of them led to a reply) | Only used when Aliyun hasn't returned text within 3 s |

---

With the TV on in the evening, the robot chatted along with the TV (11-12)
Problem: the family said the robot had been talking nonsense the last couple of days. In the conversation records, the nonsense was all in two stretches on the evening of 11-12 (home time 20:25–20:40 and 21:22–21:42). Nobody had called it: TV dialogue and a phone call woke it up, and then it chatted along with the TV for 15–20 minutes ("弱鸡症确实让人心里没底", "高材生直接给牌子，这操作挺干脆的"). The other conversations (welcome-home greetings, Sun Yingsha news, the morning weather) were fine.

Four causes:
1. The wake word "小人儿" is too easy for the TV to hit. Speech recognition almost always writes "小人儿" as "小人", so "小人" counts too; one TV line, "好奇的小人真假……", woke it up directly, and a wake word skips the judge.
2. With the TV on, the judge stops the long TV lines but lets through the "对", "嗯，行", "你疯了" in between: it can't tell whether that's mom answering the robot or someone on TV, so the robot answered each one. Anything said within 20 s of the robot speaking also counts as a reply to it, up to 3 times in a row without the judge, which let the first few TV lines straight in.
3. It said "我去充电座待着啦" itself and really did go back, but the conversation didn't end. Back on the dock it kept answering "对" from the background and said the same line four times.
4. It was told the time only once, when the conversation started: 6 minutes later it still said "九点二十二", and when someone said "六点十五" it agreed (it was actually after eight).

Fix (all four):
1. In a long sentence (over 20 characters) where the only match is "小人" and there's no other wake word, it doesn't count as calling the robot; the judge has to agree first. Replayed all 144 wake-ups: of the 8 that came only from "小人", the 6 real calls were all 13 characters or fewer and still wake it; the two TV/background wake-ups were 59 and 71 characters and now go to the judge.
2. Added a "background mode": when 4 turns in a row are judged "not talking to the robot", the TV is probably on or someone is on the phone. Then it no longer treats the next line as a reply by default, doesn't answer short replies of 3 characters or fewer (对 / 对呀 / 嗯行), and quietly ends the conversation if nothing is let through for 90 s. A wake word, or the judge letting a real sentence through, ends background mode. Replaying the old logs, 25 of 197 conversations would have entered it. Spot-checking the replies it would have cut, nearly all were answers to the TV or a phone call; in mom's own conversations it only ignored lines the judge was already stopping, or ended the conversation after she said "回去吧" / "回家乖乖充电吧".
3. When the robot says it's going to charge / back to the dock, besides docking, the conversation now ends after that sentence (without the 18-minute quiet mode).
4. Every time the family's words are sent to the model, the current home time goes in front; it answers "what time is it" from that and doesn't announce the time unprompted.

Live since the evening of 11-12 (restarted while the robot was in standby). Needs a few evenings of real conversations to check, especially whether background mode swallows anything mom really says to it.

---

Conversations woken without a name get their first lines judged too; voice wake-ups recognize mom (11-14)
Problem: I went through a week of conversations (11-06 to 11-13) day by day. After the 11-12 change, TV lines were already being stopped on the evening of the 13th, but two kinds of odd replies were still in the week. One: nobody called the robot, a TV line or something said on a phone call woke it, and it kept chatting ("你好，我是平安保险的", "最实际的，就是最好的"). Two: it didn't know mom was the one talking. Mom said "你咋不问候我妈妈" and it answered "你赶紧去给妈妈倒杯温水"; someone said "爸爸" and it called itself "爸爸在呢"; mom came home and it said "小叶子也想你了".

Causes:
1. Without a wake word, standby asks the judge about the text from local Whisper, and that text often doesn't match what was said. Whisper wrote "好的" where the cloud recognizer heard the TV saying "那也太抠了"; "等一下" was really "不要关着我，你不要那样对我"; "知道了" was really "陈总，陈总". After waking, the first line wasn't judged, and the next lines within 20 s were let through without the judge up to 3 times, so the first few TV lines all got in.
2. Every voice-woken conversation was treated as "family member" (unknown who). The model only sees text, so it took "妈妈" to mean a third person.

Fix:
1. In conversations the judge woke (no wake word), the first line is judged again on the cloud transcript. If it's judged not to be for the robot, there's no reply, but the conversation stays open and the next line is judged as usual. These conversations get only 1 "said within 20 s, so it's a reply" pass, back to 3 after a wake word. Conversations woken by a wake word are unchanged. Replaying such conversations since 10-28: of 39 judge-woken openings, 23 would be judged not for the robot on the cloud text, mostly TV, phone calls and talking to dad. A few may have been mom really calling it ("出来下来下来下来", "你咋不召唤了呢"); those now get no reply, and she can say it again or use its name.
2. On a voice wake-up, if the camera recognized exactly one family member (mom or dad) in the last 15 minutes, the conversation starts as that person. If both were recognized, or neither, it's still "family member", but the prompt now says: the household is mom and dad with no children, someone talking about "妈妈" is most likely mom talking about herself, don't tell them to look after mom, and don't call yourself dad, mom or 小叶子.

Live since early 11-15 (restarted while the robot was in standby). Needs a few days to check: whether mom gets ignored when she really talks to it (especially lines without its name), and how often the camera recognizes her. Not changed yet: it casually promises things it can't do ("我这就把水端过来"), and repeats its last line when the other person only says "对".

---

The Engine bridge crashed about once a day; found why (11-23)
Problem: from 11-14 on, the daily health check reported an "Engine bridge segfault" (rc=139) almost every day. It restarted by itself after about 15 s each time, so it was treated as occasional. Counting showed 37 crashes since 10-17, about one a day. Each left the robot deaf for a dozen seconds, and on 11-19 a reply to mom, just home, was lost.

Cause: two bugs in the code that rejoins Agora. All 37 crashes were in bridge processes that had rejoined at least once; processes that never rejoined never crashed.
1. Every 20 hours the credential renewal created a second Agora service without releasing the old one; a later rejoin then initialized the service again in the same process, and Agora's native library crashed (14 crashes, all inside its initialize function).
2. On a rejoin the old messaging client (RTM) was logged out and its reference dropped. Python later collected its callbacks while Agora's native layer still called back into that memory, and it crashed (23 crashes, at random minutes to hours later).
The crash dumps had been saved all along (WSL keeps core dumps automatically); after parsing them, both kinds of crash pointed to the same places.

Fix:
1. The Agora service is initialized once per process; rejoins and renewals replace only the connection; a replaced connection is disconnected and then released; old RTM clients stay referenced; on renewal RTM just gets the new token.
2. If a reply was sent while the bridge was down, it's replayed once if the bridge is back within 50 s.
3. PYTHONFAULTHANDLER is on, so a future crash prints the Python stack in the log.

Live since midday 11-23 (restarted in the middle of the night at home, robot in standby). No renewal or rejoin was forced at deploy time, so it needs real ones to happen and a look at the log: seven days with no rc=139 counts as fixed.

Full story (how it was found, evidence for both kinds of crash, lessons, what to do if it crashes again): [docs/incident-2026-11-23-bridge-segfault.md](docs/incident-2026-11-23-bridge-segfault.md)

---

Asking the robot to pass a question to mom, and checking when it last saw her, from Claude Code (11-23)
Problem: living abroad, the only way to know whether mom had dinner, whether her back is better or whether she got up today was to wait for a call. The Engine ships an MCP server (a tool interface for AI assistants), but it was switched off and its tools only drive the robot and take pictures. Checking it before turning it on found two bugs:
1. The "don't drive on the charging base" check never ran. The code called another tool the FastMCP 2.x way (`ebo_state.fn`); the container has 4.2.5, where that doesn't exist, so it silently used an empty state and skipped the check. The Dockerfile said `fastmcp>=2.0` with no pin.
2. `ebo_listen` sent a retired command that the API rejects, yet the tool reported success.

Fix:
1. Asking: saying "have the robot ask mom what she had for dinner" in Claude Code adds a "concern" to the household memory (valid 3 days). At the start of a new conversation it shows up under "things you can ask about once", so the robot brings it up naturally ("姐姐让我问问妈妈…"); after the conversation the existing first memory layer decides whether it was asked or settled. A separate ledger (`data/memory/asks.json`) keeps the request even after memory drops settled items. When checking, asked items come with that day's conversation after the request, so Claude can say what mom actually said.
2. Sightings: Frigate has recording and snapshots off, so it keeps no event history (/api/events returned nothing) and face results are only pushed live once. Every recognized family member is now written to `data/sightings.jsonl` (at most one line per person per minute, kept 14 days), so "did it see mom today?" gets the first and last time.
3. The MCP gained `ebo_ask_mom`, `ebo_check_asks` and `ebo_seen` (implemented in `family_link.py` behind the assistant's `/mcp/*` endpoints, which take the same control token as `/session/*`); the charging-base check now reads the state directly; `ebo_listen` is gone; FastMCP is pinned to 4.2.5; read-only tools are marked read-only.
4. The MCP port is open to this computer only (127.0.0.1:8100) and needs the api_token; it's registered in Claude Code for this project.

Tests: `tests/test_family_link.py`; `tests/test_ebo_mcp.py` (runs in the engine container with FastMCP's in-memory client, including the charging-base check actually blocking). After deploying, the live server answered with the real token and rejected a wrong one.

Live since the afternoon of 11-23 (assistant and Engine restarted in the middle of the night at home, robot in standby; restarting the Engine doesn't reset the seven-day watch on the bridge segfault fix). No real request has been sent yet. To check: whether the robot actually asks and sounds natural, and whether the first memory layer correctly marks it asked. Sightings will have data once the camera recognizes mom.

---

The robot sent no audio for a whole day (11-25)
Problem: the daily check found that from 02:49 on 11-25 the robot stopped sending any audio, more than ten hours by the afternoon. The assistant log had over 4000 "Audio stream unavailable" lines that day, against a few dozen on a normal day. The robot stayed online and on its charging base, and Agora showed its audio track as published, but not a single byte arrived; video also stopped a few seconds after each rejoin. The Engine rejoined about 580 times and asked the robot to open its mic each time, with no effect.

Cause: at the time we thought it was the robot's firmware (the phone app was prompting for an upgrade). Correction (11-29): the exact same failure came back on 11-29 with the new firmware already installed, and restarting the Engine alone fixed it. The real cause is in the Engine; see the 11-29 entry below.

Fix: stopped the Engine, upgraded the firmware in the phone app, then started the Engine again; audio arrived as soon as it connected, and video was stable. What actually fixed it was the Engine restart.

Recovered on the afternoon of 11-25 (middle of the night at home, assistant in standby).

---

Today is November 27, 2026, the third day after the firmware upgrade. Up front: I don't know what happened, and I'm pretty baffled myself.

Here's the situation. This is what happened after the firmware upgrade:
In the early hours of November 25, I saw errors all over the dashboard. So I upgraded the robot's firmware, and the phone app it connects to as well.

For a short while right after the upgrade, everything worked. I even used the phone app to set it a new cruise path, and the robot drove forward and backward fine.

But from then on, driving the robot from the phone went badly wrong.

Note that this is the manufacturer's own app, not something I wrote. I'm certain it's the latest version: the firmware upgrade itself showed a prompt saying to use the latest app, so I'm sure the app was updated on November 24.
Then came a pile of problems:
1. It won't move, which is strange.
2. Turning works: the two tracks move one forward and one back, as they should, so turning is fine.
3. But a forward or backward command gets no response; it just spins in place instead of moving.

I checked the tracks underneath, wondering whether something like hair had got tangled in them, jamming one track so only the other one turned and spun it in place. Nothing; everything looked normal, yet it still wouldn't move.

Completely baffled, I tried a few ways to debug it. But the account can only be signed in in one place: if the ebo engine in my program signs in, it kicks the phone app off; if the phone signs in, the ebo engine can't connect and gets none of the logs. So that's where it got stuck.

At this point I had a thought: could it be the network? Whether from the phone or from the program, any manual move has to send a command through the robot's cloud.

But it isn't completely unable to go forward or back. Out of roughly 20 tries, one works and the rest don't; it just stays put. Now even turning is unreliable: the turning I said worked earlier doesn't turn well anymore. The whole thing is baffling and bizarre.

So it isn't a problem with my program. Most likely it's either the phone app, the vendor's Agora cloud network, or something in the robot's newly updated firmware.

Add to that whatever mess comes with sending everything halfway around the world. Either way it's definitely not my program, it's the manufacturer's problem, so there's nothing I can do about it. It's become an unsolved mystery.

So for now I've started the program I'd stopped earlier again. That's it, really, that's it. Once it was running I tried it: it still follows people normally, my computer is sending commands over the network to the little robot normally, its movements are right, and the video coming back is right. So the unsolved mystery will have to rest here for now.

And even if this needed fixing or bug-hunting, that isn't on my side; it's still the manufacturer's problem.

---

The robot sent no audio for another day; this time we found the cause: Engine rejoins, not the firmware (11-29)
Problem: the dashboard kept showing "Audio stream unavailable" and no new conversations were recorded. From 03:46 on 11-29 (afternoon at home) the robot sent no audio, 15 hours by 18:55. It was the same as 11-25: the robot was online, on its charging base, with good Wi-Fi, and Agora showed its audio track as subscribed, but not a single byte arrived; the Engine rejoined 600 times with no effect. The robot was already on the new firmware from 11-25.

Cause: to fix the Engine segfaults on 11-23, the Engine now initializes the Agora service once per process and every rejoin reuses it. Before that, each rejoin built a new service, and the logs show each of those got audio straight away. Since the change, once the robot's audio drops mid-session, rejoins on the reused service can fail forever; only restarting the whole Engine process brings it back. 11-25 was the same: the Engine was restarted after the firmware upgrade, and the restart is what fixed it.

Fix: stopped the Engine for 2 minutes and started it again by hand; audio arrived as soon as it connected, with nothing touched on the robot. Then changed the Engine: if the robot is in the channel but 3 rejoins in a row (about 5 minutes) get no audio even after asking it to open its mic, the Engine exits cleanly, stays offline for about a minute, and comes back as a fresh process, same as a manual restart. If the robot itself is broken a restart won't help, so restarts in a row wait longer each time (right away, 10 minutes, 30 minutes, then hourly), and it won't restart while the robot is speaking or the phone app is watching.

Live since the evening of 11-29 (morning at home; Engine restarted while the assistant was in standby). If this happens again it should recover by itself in about 5 minutes; the log will show "restarting the bridge for a fresh Agora service". Tests: `tests/test_media_restart.py`; `tests/test_bridge_reconnect.py` (run in the engine image).

---

The dashboard said "charging" while the robot was wandering the room; "Return to dock and cool down" did nothing (12-03 to 12-05)
Problem: in the early hours of 12-05 (home time, same below) the dashboard kept saying "Charging on the dock" while the robot was clearly off it, and pressing "Return to dock and cool down" did nothing at all. During the day the dashboard then kept saying "3%, not charging". The dock had been knocked askew, the robot couldn't get back by itself, and in the end family members put it back when they came home. The logs show the same thing happened on the evening of 12-03.

Cause: the robot reports its battery and charging state every 2 seconds; the Engine only forwards it and never asks. The 11-23 segfault fix added a rule: drop every message that arrives on a replaced (old) RTM client. In practice, after a second RTM login in the same process (the mic watchdog's rejoins, or switching the session off and on), all of the robot's messages kept arriving on the old client and the new one got none, so all of them were dropped. The Engine was left with the last state it had and served it for hours:
1. Stuck on "charging": person following thought the robot was still on the dock, so every time it saw someone it "drove straight off the dock", 133 times over two days, and it never started the "nobody around, go back" timer. The dashboard button saw "already charging" and only started the cooldown, without sending the dock command.
2. In the morning the Engine restarted itself over the mic problem, read one "not charging" report, and froze again. Following started docking, but with the dock askew it couldn't get back: it retried every 5 minutes with two search spins in between, 41 attempts and 45 spins, until the battery was at 3%.
The two days of repeated rejoins on 11-25 and 11-29 were the same (188 and 466 "drive off the dock" that day); nobody noticed then.

Fix:
1. Engine: messages that arrive on an old client are handled as usual, and one that arrives on both is handled once. The state now carries the time of the robot's last report. If the robot is in the channel (video or audio arriving) but hasn't reported for 30 seconds, the Engine asks again; after 120 seconds it restarts itself (restarts in a row wait longer each time).
2. Assistant: state older than 30 seconds counts as unknown; the dashboard says "State not updating", and person following holds still: no driving off the dock, no docking. The dashboard button skips the dock command only when it knows the robot is charging. After 5 failed dock attempts in a row it stops trying and waits to be put back (normally at most 3 fail in a row and the 4th works); after the first failure it no longer does search spins.
3. Claude's tools (MCP): ebo_list / ebo_state say so when the state is old; when live video isn't arriving, a look says the image is the last frame and how many minutes old it is, and it doesn't count as a look, so it can't be used to drive. During this investigation one "live view" was actually 90 minutes old.

Live since the evening of 12-04 (noon on 12-05 at home; restarted while the assistant was in standby). Tried on the real robot: switching the session off and on, the reports kept coming and the robot's replies arrived; before the fix, the same steps stopped the reports at once. Tests: `tests/test_telemetry_watch.py`, `tests/test_dock_state.py`; `tests/test_bridge_reconnect.py` (run in the engine image); `tests/test_ebo_mcp.py` (run in the engine container).

---

The bedtime chat was Sun Yingsha every night and Mom got bored of it: topics now rotate (12-05 to 12-07)
Problem: at 21:30 the robot offers to chat. All 12 offers in the last two weeks opened with "there's news about Sun Yingsha", and two of the 3–5 topics prepared each night were always table tennis. Mom turned most of them down; once she said she already knew, because she had watched the match herself. The daily-life topic kept repeating too: the same river-boat story showed up 4 times.

Cause:
1. The offer prompt said "for example, news about Sun Yingsha", so the model opened with it every time.
2. All kinds of topics went into one web search, and the results were almost all Sun Yingsha; when I tried adding hometown and fruit, those came back empty.
3. Each night searched from scratch, without knowing what earlier nights had covered.

Fix:
1. Kinds rotate by date: local news, hometown news, seasonal fruit, light trending topics online, two of them each night. Sun Yingsha only every other night, about off-court moments rather than scores. Solar terms and traditional festivals add one item on the day itself (solar terms by formula; festivals from a checked date table that runs to the Lantern Festival of 2028).
2. One search per kind, sent together; a kind that comes back empty is searched once more. The hometown is a small county that often has no news within three days, so it searches at the city level and accepts the past week.
3. The last 5 nights' titles go to the model, so the same story isn't written again.
4. The offer opens with that night's first item instead of always Sun Yingsha.
5. Notes the family writes live in `data/bedtime_family.txt` (not in git; format in `bedtime_family.example.txt`): where we live, the hometown, her likes, prompts about the old days (about one every three nights), messages from her daughter (delivered on the night of the offer, never repeated), and people and things never to bring up. The never-mention list applies in the daytime too, whenever it's talking to Mom or can't tell who it is. Edits take effect without a restart.

Live since the afternoon of 12-07 (early morning of 12-08 at home; restarted while the assistant was in standby). Before going live I ran two nights against the real web search: snow back in the hometown, seasonal fruit, Sun Yingsha carrying off the tournament's panda mascot, what to eat on the 大雪 solar term, plus a prompt about the old days. Tests: `tests/test_bedtime.py`.
