let ws = null, timerInterval = null, callSeconds = 0, saveTimer = null, currentFilename = "";
const streamBody = document.getElementById("streamBody");
const interimBox = document.getElementById("interimBox");
const notepad = document.getElementById("notepad");
const fileFooter = document.getElementById("fileFooter");
const callStateEl = document.getElementById("callState");
const callTimerEl = document.getElementById("callTimer");
const callerInput = document.getElementById("callerInput");

function startTimer() {
  stopTimer();
  callSeconds = 0;
  callTimerEl.textContent = "00:00";
  timerInterval = setInterval(() => {
    callSeconds++;
    callTimerEl.textContent = `${String(Math.floor(callSeconds/60)).padStart(2,"0")}:${String(callSeconds%60).padStart(2,"0")}`;
  }, 1000);
}

function stopTimer() {
  if (timerInterval) {
    clearInterval(timerInterval);
    timerInterval = null;
  }
}

function sendCmd(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

function copyAll() {
  navigator.clipboard.writeText(notepad.value);
  fileFooter.textContent = "Copied full transcript to clipboard";
}

function clearStream() {
  streamBody.innerHTML = "";
  streamBody.appendChild(interimBox);
  interimBox.style.display = "none";
  interimBox.textContent = "";
}

function updateIncidentUI(inc) {
  if (!inc) return;
  document.getElementById("incidentLabel").textContent = inc.label;
  document.getElementById("dispatchLabel").textContent = inc.dispatch;
  const tag = document.getElementById("priorityTag");
  tag.textContent = inc.priority;
  tag.className = "priority-tag " + inc.priority;
}

notepad.addEventListener("input", () => {
  updateIrsDescription(notepad.value);
  fileFooter.textContent = "Saving edits...";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    sendCmd({ action: "save_note", content: notepad.value });
    fileFooter.textContent = currentFilename ? `File: ${currentFilename} (Saved)` : "Saved";
  }, 400);
});

document.getElementById("callStart").addEventListener("click", () => {
  sendCmd({ action: "call_start", caller_id: callerInput.value });
});
document.getElementById("callEnd").addEventListener("click", () => sendCmd({ action: "call_end" }));
document.getElementById("openTxt").addEventListener("click", () => sendCmd({ action: "open_txt" }));
document.getElementById("copyTranscript").addEventListener("click", copyAll);
document.getElementById("clearStream").addEventListener("click", clearStream);
document.getElementById("langSelect").addEventListener("change", (event) => {
  sendCmd({ action: "set_lang", lang: event.target.value });
});
document.getElementById("incidentOverride").addEventListener("change", (event) => {
  if (event.target.value) sendCmd({ action: "set_incident", code: event.target.value });
});

function connectWS() {
  const wsBanner = document.getElementById("wsBanner");
  const wsStatus = document.getElementById("wsStatus");
  ws = new WebSocket("ws://127.0.0.1:8766");

  ws.onopen = () => {
    wsBanner.classList.add("connected");
    wsStatus.textContent = "WS: Connected 127.0.0.1:8766";
    sendCmd({ action: "set_lang", lang: document.getElementById("langSelect").value });
  };

  ws.onclose = () => {
    wsBanner.classList.remove("connected");
    wsStatus.textContent = "WS: Disconnected 127.0.0.1:8766 (Reconnecting...)";
    setTimeout(connectWS, 1500);
  };

  ws.onmessage = (ev) => {
    const d = JSON.parse(ev.data);
    if (d.type === "microsip_status") {
      document.getElementById("softphoneStatus").textContent =
        `${d.client || "Softphone"}: ${d.running ? "Running" : "Standby"}`;
    } else if (d.type === "call_state") {
      if (d.caller_id) callerInput.value = d.caller_id;
      if (d.filename) { currentFilename = d.filename; fileFooter.textContent = `File: ${currentFilename}`; }
      if (d.state === "RINGING") {
        callStateEl.textContent = "RINGING";
        callStateEl.className = "call-state ringing";
      } else if (d.state === "IN_CALL") {
        callStateEl.textContent = "IN CALL (Transcribing)";
        callStateEl.className = "call-state incall";
        clearStream();
        startTimer();
      } else if (d.state === "ENDED") {
        callStateEl.textContent = "ENDED (Saved)";
        callStateEl.className = "call-state ended";
        interimBox.style.display = "none";
        stopTimer();
      }
    } else if (d.type === "interim") {
      interimBox.style.display = "block";
      interimBox.textContent = `[${d.speaker || "CALLER"}]: ${d.text}`;
      streamBody.scrollTop = streamBody.scrollHeight;
    } else if (d.type === "final") {
      interimBox.style.display = "none";
      const row = document.createElement("div");
      row.className = "utt" + (d.speaker === "OPERATOR" ? " op" : "");
      row.innerHTML = `<div class="utt-meta">[${d.time}] ${d.speaker || "CALLER"} (${(d.lang || "ne").toUpperCase()})</div><div class="utt-text"></div>`;
      row.querySelector(".utt-text").textContent = d.text;
      streamBody.insertBefore(row, interimBox);
      streamBody.scrollTop = streamBody.scrollHeight;
      if (d.incident) updateIncidentUI(d.incident);
    } else if (d.type === "file_sync") {
      if (d.filename) currentFilename = d.filename;
      if (typeof d.content === "string") {
        notepad.value = d.content;
        notepad.scrollTop = notepad.scrollHeight;
        updateIrsDescription(d.content);
      }
      if (d.incident) updateIncidentUI(d.incident);
      fileFooter.textContent = currentFilename ? `File: ${currentFilename} (Auto-saved)` : "Saved";
    }
  };
}

connectWS();

const irsDescription = document.getElementById("irsDescription");
const fillIrsDescription = document.getElementById("fillIrsDescription");
const irsAssistStatus = document.getElementById("irsAssistStatus");
const irsFieldChoice = document.getElementById("irsFieldChoice");
const irsNumberFieldChoice = document.getElementById("irsNumberFieldChoice");

function updateIrsDescription(transcript) {
  const draft = makeDescription(transcript);
  irsDescription.value = draft;
  fillIrsDescription.disabled = !draft;
  irsAssistStatus.textContent = draft
    ? "Local draft; caller number is read from the Linphone caller ID above."
    : "Waiting for caller speech in the transcript.";
}

document.getElementById("notepad").addEventListener("input", (event) => {
  updateIrsDescription(event.target.value);
});

fillIrsDescription.addEventListener("click", async () => {
  const text = irsDescription.value.trim();
  if (!text) {
    irsAssistStatus.textContent = "Enter or wait for a description before filling.";
    return;
  }

  fillIrsDescription.disabled = true;
  irsAssistStatus.textContent = "Looking for a description field...";

  try {
    const response = await chrome.runtime.sendMessage({
      type: "fill-irs-description",
      text,
      callerNumber: callerInput.value.trim(),
      selectedDescriptionIndex: irsFieldChoice.hidden ? null : Number(irsFieldChoice.value),
      selectedNumberIndex: irsNumberFieldChoice.hidden ? null : Number(irsNumberFieldChoice.value),
    });

    if (response?.descriptionChoices || response?.numberChoices) {
      irsFieldChoice.replaceChildren();
      irsNumberFieldChoice.replaceChildren();
      (response.descriptionChoices || []).forEach((choice, index) => {
        const option = document.createElement("option");
        option.value = String(index);
        option.textContent = choice;
        irsFieldChoice.append(option);
      });
      (response.numberChoices || []).forEach((choice, index) => {
        const option = document.createElement("option");
        option.value = String(index);
        option.textContent = choice;
        irsNumberFieldChoice.append(option);
      });
      irsFieldChoice.hidden = !response.descriptionChoices;
      irsNumberFieldChoice.hidden = !response.numberChoices;
      irsAssistStatus.textContent = "Choose the intended field(s), then click Fill IRS form again.";
    } else if (response?.ok) {
      irsFieldChoice.hidden = true;
      irsNumberFieldChoice.hidden = true;
      irsAssistStatus.textContent = response.warning
        ? `Description filled; ${response.warning}`
        : "Description and caller number filled. Review the IRS form before submitting.";
    } else {
      irsAssistStatus.textContent = response?.error || "No description field was found.";
    }
  } catch (error) {
    irsAssistStatus.textContent = `Could not fill the form: ${error.message}`;
  } finally {
    fillIrsDescription.disabled = false;
  }
});
