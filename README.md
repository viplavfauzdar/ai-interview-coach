# AI Interview Coach (Local, DIY)

A minimal FastAPI + WebSocket app that:
- Listens to your laptop microphone (or a virtual audio device capturing Zoom/Teams audio),
- Transcribes speech with **faster-whisper**,
- Generates concise suggested answers using the **OpenAI API** (Chat Completions),
- Pushes the transcript + suggestion to a **mobile-friendly web page** you can open on your phone on the same Wi‑Fi.

> ⚠️ This is for **personal coaching**. Always follow local recording/consent laws and your interview's policies.

## Features
- Low-latency chunked transcription (0.8–2s sliding window)
- Configurable prompt style: bullet, STAR (Situation–Task–Action–Result), or short pitch
- One-tap copy on mobile
- LAN access: open phone to `http://<your-laptop-LAN-ip>:8000`

## Quick Start

### 1) Prereqs
- Python 3.10+
- macOS: install a virtual audio device to capture system audio (e.g., **BlackHole**).  
  Windows: **VB-CABLE**. Linux: PulseAudio monitor. (Use your Zoom mic or system mix per your setup.)
- An OpenAI API key

### 2) Install
```bash
python -m venv .venv && source .venv/bin/activate  # (Windows: .venv\Scripts\activate)
pip install -r requirements.txt
cp .env.example .env
# edit .env: add your OPENAI_API_KEY and optional model names
```

### 3) Run
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
On your **laptop**, open: http://localhost:8000  
On your **phone** (same Wi‑Fi), open: `http://<laptop LAN IP>:8000`

### 4) Select your input device
The app defaults to the system default input. To capture Zoom audio, route it into a virtual device and set that as your system input or select the device via the `AUDIO_DEVICE_NAME` in `.env`.

### Latency Tuning
- `CHUNK_SECONDS`: shorter → lower latency but more context fragmentation (try 1.2)  
- `WHISPER_BEAM_SIZE`: 1 for fastest; increase for quality  
- `MODEL_SIZE`: `base`, `small`, `medium` (bigger is slower, more accurate)

### Safety & Consent
- If you’re recording/transcribing others, announce it and/or get consent where required.
- Use suggestions as **prompts**, not scripts—keep eye contact and natural delivery.

## Folder Layout
```
ai-interview-coach/
  app/
    main.py              # FastAPI server + audio worker + GPT
    templates/
      index.html         # Mobile-friendly UI
    static/
      client.js          # WebSocket client + UI handlers
  requirements.txt
  .env.example
  README.md
```

## Known Limitations
- This is not true “live whispering” into your ear; it displays **suggested responses** you speak yourself.
- Real-time diarization and perfect punctuation in <1s is hard; expect occasional errors.
- If your GPU is available, faster-whisper can use it (see docs); otherwise CPU is fine for `base/small`.

## Ideas to Extend
- Add hotkeys: toggle coaching mode, “follow-up questions,” or “examples”
- Add retrieval for your resume/company JD to ground answers
- Multi-device: show condensed bullet points on watch or second phone
