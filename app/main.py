import asyncio
import os
import queue
import threading
import time
import re
from typing import Optional, List

import numpy as np
import sounddevice as sd
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from openai import OpenAI
from faster_whisper import WhisperModel

TECH_NORMALIZATION = [
    (re.compile(r"\bbachi\s+spar[kc]\b", re.IGNORECASE), "Apache Spark"),
    (re.compile(r"\bapache\s+spar[kc]\b", re.IGNORECASE), "Apache Spark"),
    (re.compile(r"\bspring\s+boots\b", re.IGNORECASE), "Spring Boot"),
    (re.compile(r"\bjee\b", re.IGNORECASE), "J2EE"),
    (re.compile(r"\bkv\s*store\b", re.IGNORECASE), "key-value store"),
    (re.compile(r"\bkafka\b", re.IGNORECASE), "Apache Kafka"),
    (re.compile(r"\b(gcp|google\s+cloud)\b", re.IGNORECASE), "Google Cloud Platform"),
    (re.compile(r"\baws\b", re.IGNORECASE), "Amazon Web Services"),
    (re.compile(r"\bazure\b", re.IGNORECASE), "Microsoft Azure"),
]

def normalize_terms(text: str) -> str:
    if not text:
        return text
    out = text
    for pat, rep in TECH_NORMALIZATION:
        out = pat.sub(rep, out)
    return out


load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
SUGGESTION_STYLE = os.getenv("SUGGESTION_STYLE", "STAR")  # STAR | BULLETS | PITCH

MODEL_SIZE = os.getenv("MODEL_SIZE", "small")
CHUNK_SECONDS = float(os.getenv("CHUNK_SECONDS", "1.5"))
WHISPER_BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "1"))
AUDIO_DEVICE_NAME = os.getenv("AUDIO_DEVICE_NAME", "").strip()
LANGUAGE = os.getenv("LANGUAGE", "en")
WHISPER_COMPUTE = os.getenv("WHISPER_COMPUTE", "auto").strip().lower()

client = None
if not OPENAI_API_KEY:
    print("[WARN] OPENAI_API_KEY missing; suggestions will be disabled.")
else:
    try:
        client = OpenAI(api_key=OPENAI_API_KEY)
    except Exception as e:
        print(f"[WARN] OpenAI client init failed: {e}; suggestions disabled.")
        client = None

app = FastAPI()
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

# WebSocket clients
class Hub:
    def __init__(self):
        self.clients: List[WebSocket] = []
        self.lock = asyncio.Lock()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        async with self.lock:
            self.clients.append(ws)

    async def disconnect(self, ws: WebSocket):
        async with self.lock:
            if ws in self.clients:
                self.clients.remove(ws)

    async def broadcast(self, message: dict):
        to_remove = []
        async with self.lock:
            for ws in self.clients:
                try:
                    await ws.send_json(message)
                except Exception:
                    to_remove.append(ws)
            for ws in to_remove:
                self.clients.remove(ws)

hub = Hub()

# Audio capture worker
audio_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=50)
sample_rate = 16000
block_size = int(sample_rate * CHUNK_SECONDS)

def pick_input_device(name_substr: str = "") -> Optional[int]:
    try:
        devices = sd.query_devices()
        if name_substr:
            for i, d in enumerate(devices):
                if name_substr.lower() in str(d["name"]).lower() and d["max_input_channels"] > 0:
                    return i
        # default input
        return sd.default.device[0]
    except Exception as e:
        print("Audio device pick error:", e)
        return None

def audio_callback(indata, frames, time_info, status):
    if status:
        pass
    mono = indata[:, 0] if indata.ndim > 1 else indata
    try:
        audio_q.put_nowait(mono.copy())
    except queue.Full:
        # Drop frame if the consumer is busy (e.g., while model loads)
        return

def start_audio_stream():
    device_index = pick_input_device(AUDIO_DEVICE_NAME)
    print(f"[Audio] Using device index: {device_index} (filter='{AUDIO_DEVICE_NAME}')")
    stream = sd.InputStream(
        samplerate=sample_rate,
        channels=1,
        dtype="float32",
        blocksize=block_size,
        callback=audio_callback,
        device=device_index
    )
    stream.start()
    return stream

# STT + GPT pipeline worker
def system_prompt(style: str) -> str:
    if style.upper() == "STAR":
        return ("You are a concise interview coach. Given the latest interviewer question, "
                "draft a 3-5 sentence answer using STAR: Situation, Task, Action, Result. "
                "Be specific, quantify impact, avoid buzzwords, and keep it first-person.")
    if style.upper() == "BULLETS":
        return ("You are a concise interview coach. Return 3-5 short bullet points that the candidate "
                "can speak to. Prioritize clarity, metrics, and relevant tech stack.")
    return ("You are a concise interview coach. Draft a short (2-4 sentences) confident answer "
            "that is practical, specific, and tailored to senior software engineering interviews.")

def gpt_suggest(question: str, transcript_tail: str) -> str:
    if not client:
        return "(Suggestions disabled; set OPENAI_API_KEY)"
    sys = system_prompt(SUGGESTION_STYLE)
    user = f"Interviewer asked: {question}\n\nRecent transcript context:\n{transcript_tail}\n\nReturn the suggestion only."
    try:
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role":"system","content":sys},
                {"role":"user","content":user}
            ],
            temperature=0.7,
            max_tokens=200
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        return f"(LLM error: {e})"

def stt_loop():
    # Load Whisper model
    if WHISPER_COMPUTE == "auto":
        compute_candidates = ["int8_float16", "int8"]
    else:
        compute_candidates = [WHISPER_COMPUTE]
    model = None
    for compute in compute_candidates:
        try:
            model = WhisperModel(MODEL_SIZE, compute_type=compute)
            print("[Whisper] model loaded:", MODEL_SIZE, "compute_type:", compute)
            break
        except Exception as e:
            print(f"[Whisper] model load failed for compute_type={compute}: {e}")
    if model is None:
        raise RuntimeError("Failed to load Whisper model with any compute_type")

    stream = start_audio_stream()
    try:
        ring: List[np.ndarray] = []
        text_buffer = []
        last_emit = time.time()
        last_q = ""

        def current_window() -> np.ndarray:
            if not ring:
                return np.zeros(block_size, dtype=np.float32)
            return np.concatenate(ring[-3:])  # last ~3 chunks

        while True:
            chunk = audio_q.get()
            ring.append(chunk)
            if len(ring) > 50:
                ring.pop(0)

            now = time.time()
            if now - last_emit < 0.2:
                continue
            last_emit = now

            audio = current_window()
            segments, _ = model.transcribe(audio, beam_size=WHISPER_BEAM_SIZE, language=LANGUAGE, vad_filter=True)
            partial = " ".join(seg.text.strip() for seg in segments if seg.text).strip()

            if partial:
                text_buffer.append(partial)
                text_buffer_str = re.sub(r"\s+", " ", " ".join(text_buffer))[-1000:]
                normalized_tail = normalize_terms(text_buffer_str)

                question = ""
                for m in re.finditer(r"([A-Z0-9][^.?!]{8,}\?)", normalized_tail):
                    question = m.group(1).strip()
                if question == last_q:
                    question = ""
                else:
                    last_q = question

                suggestion = ""
                if question:
                    key = (question, normalized_tail[-300:])
                    if not hasattr(stt_loop, "_last_key") or stt_loop._last_key != key:
                        stt_loop._last_key = key
                        suggestion = gpt_suggest(question, normalized_tail[-600:])

                payload = {
                    "partial": partial,
                    "buffer_tail": text_buffer_str[-300:],
                    "question": question,
                    "suggestion": suggestion
                }
                try:
                    asyncio.run(hub.broadcast(payload))
                except RuntimeError:
                    loop = asyncio.get_event_loop()
                    loop.create_task(hub.broadcast(payload))
    finally:
        stream.stop()
        stream.close()

def worker_thread():
    stt_loop()

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await hub.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await hub.disconnect(websocket)

# Kick off audio + STT worker when server starts
@app.on_event("startup")
async def startup_event():
    t = threading.Thread(target=worker_thread, daemon=True)
    t.start()
    print("[Startup] audio worker thread started")

from fastapi import APIRouter
from fastapi import Body

router = APIRouter()

@router.post("/static/variant")
async def variant(style: str = Body(..., embed=True), question: str = Body("", embed=True), context: str = Body("", embed=True)):
    prompt = system_prompt(style)
    if not client:
        return {"suggestion": "(Suggestions disabled; set OPENAI_API_KEY)"}
    try:
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role":"system","content":prompt},
                {"role":"user","content":f"Rewrite concisely for this question: {question}\n\nContext:\n{context}\n\nReturn only the answer."}
            ],
            temperature=0.6,
            max_tokens=180
        )
        out = resp.choices[0].message.content.strip()
        return {"suggestion": out}
    except Exception as e:
        return {"suggestion": f"(LLM error: {e})"}

app.include_router(router)

@app.get("/static/demo")
def demo():
    payload = {
        "partial": "Demo mode…",
        "buffer_tail": "Can you explain Apache Spark and how you used it to scale ETL?",
        "question": "Can you explain Apache Spark and how you used it to scale ETL?",
        "suggestion": gpt_suggest(
            "Can you explain Apache Spark and how you used it to scale ETL?",
            "Senior engineer; Java/Spring; GCP Dataflow/BigQuery; migrated pipelines."
        ) if client else "(Set OPENAI_API_KEY for suggestions.)"
    }
    try:
        asyncio.get_event_loop().create_task(hub.broadcast(payload))
    except RuntimeError:
        pass
    return payload
