const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");

const transcriptEl = document.getElementById("transcript");
const questionEl = document.getElementById("question");
const suggestionEl = document.getElementById("suggestion");
const copyBtn = document.getElementById("copyBtn");
const shortenBtn = document.getElementById("shortenBtn");
const bulletsBtn = document.getElementById("bulletsBtn");
const starBtn = document.getElementById("starBtn");
const statusEl = document.getElementById("status");

let lastTranscript = "";
let lastQuestion   = "";
let lastSuggestion = "";

ws.onopen = () => {
  statusEl.textContent = "Connected";
  setTimeout(()=> statusEl.textContent = "", 1500);
};

ws.onmessage = (evt) => {
  try {
    const data = JSON.parse(evt.data);
    if (data.buffer_tail && data.buffer_tail !== lastTranscript) {
      lastTranscript = data.buffer_tail;
      transcriptEl.textContent = lastTranscript;
    }
    if (data.question && data.question !== lastQuestion) {
      lastQuestion = data.question;
      questionEl.textContent = lastQuestion;
    }
    if (data.suggestion && data.suggestion !== lastSuggestion) {
      lastSuggestion = data.suggestion;
      suggestionEl.textContent = lastSuggestion;
    }
  } catch (e) {
    console.error("Bad message", e);
  }
};

ws.onclose = () => {
  statusEl.textContent = "Disconnected";
};

copyBtn.onclick = async () => {
  const text = suggestionEl.textContent.trim();
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    statusEl.textContent = "Copied!";
    setTimeout(()=> statusEl.textContent = "", 1200);
  } catch (e) {
    statusEl.textContent = "Copy failed";
  }
};

async function askVariant(style){
  const question = questionEl.textContent.trim();
  const context = transcriptEl.textContent.trim();
  if(!question){ statusEl.textContent = "No question detected yet"; return; }
  statusEl.textContent = "Rewriting";
  statusEl.classList.add("loading");
  try {
    const resp = await fetch("/static/variant", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({style, question, context})
    });
    const j = await resp.json();
    suggestionEl.textContent = j.suggestion || "(no response)";
  } catch(e){
    suggestionEl.textContent = "(error)";
  } finally {
    statusEl.textContent = "";
    statusEl.classList.remove("loading");
  }
}

shortenBtn.onclick = () => askVariant("PITCH");
bulletsBtn.onclick = () => askVariant("BULLETS");
starBtn.onclick = () => askVariant("STAR");
