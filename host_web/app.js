(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const scroller = $("#scroller"), chat = $("#chat"), empty = $("#empty"), input = $("#input");
  const sendBtn = $("#send"), voiceBtn = $("#voice"), fileInput = $("#file"), chips = $("#chips"), composer = $("#composer");
  const voiceStatus = $("#voiceStatus");
  const slash = $("#slash"), toBottom = $("#toBottom"), sidebar = $("#sidebar"), scrim = $("#scrim");

  const COMMANDS = [
    ["/help", "Show all commands"],
    ["/tokens", "Print token usage"],
    ["/memory", "View active model memory"],
    ["/tools", "Show the active tool set"],
    ["/general_tools", "Switch back to general tools"],
    ["/clear", "Truncate (summarize) the conversation"],
    ["/clear_imgs", "Remove all images from history"],
    ["/update", "Reload configuration"],
    ["/del", "Erase the current context"],
    ["/save_workflow ", "Save the finished task as a workflow"],
  ];

  let busy = false, generating = false, files = [];
  let mediaRecorder = null, mediaStream = null, audioChunks = [];
  let recording = false, startingRecording = false, transcribing = false;
  let cur = null, raw = "", renderQueued = false, stick = true;
  let t0 = 0, phase = "", timer = null, statusEl = null;

  // ------------------------------------------------------------ utils
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };

  function md(text) {
    if (window.marked && window.DOMPurify) {
      try { return DOMPurify.sanitize(marked.parse(text, { gfm: true, breaks: true })); } catch (e) { /* fall through */ }
    }
    return '<p style="white-space:pre-wrap">' + esc(text) + "</p>";
  }

  function decorate(root) {
    root.querySelectorAll("a").forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
    root.querySelectorAll("pre").forEach((pre) => {
      const code = pre.querySelector("code");
      if (!code) return;
      const lang = ((code.className.match(/language-([\w+-]+)/) || [])[1]) || "";
      if (window.hljs) { try { hljs.highlightElement(code); } catch (e) {} }
      const wrap = el("div", "codeblock");
      const head = el("div", "codehead", `<span>${esc(lang || "code")}</span><button type="button"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/></svg><span>Copy</span></button>`);
      const btn = head.querySelector("button");
      btn.addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(code.innerText); } catch (e) {
          const ta = document.createElement("textarea"); ta.value = code.innerText; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
        }
        btn.lastElementChild.textContent = "Copied!";
        setTimeout(() => (btn.lastElementChild.textContent = "Copy"), 1500);
      });
      pre.replaceWith(wrap);
      wrap.append(head, pre);
    });
  }

  function renderContent(root, text) {
    const canRenderMath = window.katex && window.renderMathInElement;
    const mathBlocks = [];
    const source = canRenderMath ? text.replace(/\\begin\{([a-zA-Z*]+)\}[\s\S]*?\\end\{\1\}/g, (latex) => {
      let token = `INFINITYLATEXBLOCK${mathBlocks.length}END`;
      while (text.includes(token)) token += "X";
      mathBlocks.push({ token, latex });
      return token;
    }) : text;

    root.innerHTML = md(source);
    decorate(root);
    if (canRenderMath) {
      renderMathBlocks(root, mathBlocks);
      window.renderMathInElement(root, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "\\[", right: "\\]", display: true },
          { left: "\\(", right: "\\)", display: false },
          { left: "$", right: "$", display: false },
        ],
        throwOnError: false,
        ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code", "option"],
      });
    }
  }

  function renderMathBlocks(root, blocks) {
    if (!blocks.length) return;
    const tokenPattern = new RegExp(blocks.map((block) => block.token).join("|"), "g");
    const nodes = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) nodes.push(walker.currentNode);

    nodes.forEach((node) => {
      const text = node.nodeValue;
      const tokens = text.match(tokenPattern);
      if (!tokens) return;
      const parts = text.split(tokenPattern);
      const fragment = document.createDocumentFragment();
      const inCode = node.parentElement.closest("code, pre");
      parts.forEach((part, index) => {
        if (part) fragment.appendChild(document.createTextNode(part));
        if (index >= tokens.length) return;
        const block = blocks.find((item) => item.token === tokens[index]);
        if (inCode) {
          fragment.appendChild(document.createTextNode(block.latex));
        } else {
          const template = document.createElement("template");
          template.innerHTML = DOMPurify.sanitize(window.katex.renderToString(block.latex, {
            displayMode: true,
            throwOnError: false,
          }));
          fragment.appendChild(template.content);
        }
      });
      node.replaceWith(fragment);
    });
  }

  // ------------------------------------------------------------ scrolling
  const nearBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
  const scrollDown = (force) => { if (force || stick) scroller.scrollTop = scroller.scrollHeight; };
  scroller.addEventListener("scroll", () => { stick = nearBottom(); toBottom.classList.toggle("show", !stick); });
  toBottom.addEventListener("click", () => { stick = true; scrollDown(true); });

  function syncEmpty() { empty.classList.toggle("hidden", chat.children.length > 0); }

  // ------------------------------------------------------------ message builders
  function addUser(text, images) {
    const m = el("div", "msg user");
    if (images && images.length) {
      const box = el("div", "imgs");
      images.forEach((src) => { const i = el("img"); i.src = src; i.alt = "attached image"; box.appendChild(i); });
      m.appendChild(box);
    }
    if (text) { const b = el("div", "bubble"); b.textContent = text; m.appendChild(b); }
    chat.appendChild(m); syncEmpty(); return m;
  }

  function newRound() {
    const m = el("div", "msg assistant");
    m.append(el("div", "content"), el("div", "tools"), el("div", "status"));
    chat.appendChild(m); syncEmpty(); return m;
  }
  const roundIsEmpty = (m) => !m.querySelector(".content").textContent.trim() && !m.querySelector(".tool");

  function addTool(round, name, args, done) {
    const t = el("div", "tool" + (done ? " done" : ""));
    t.title = `${name}(${args})`;
    t.innerHTML = `<span class="ti">${done ? checkIcon() : '<span class="spin"></span>'}</span><span class="tn">${esc(name)}</span><span class="ta">${esc(args)}</span>`;
    round.querySelector(".tools").appendChild(t);
    return t;
  }
  const checkIcon = () => '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  function markDone(t) { t.classList.add("done"); t.querySelector(".ti").innerHTML = checkIcon(); }

  function addError(message) {
    const m = el("div", "msg error"); const b = el("div", "errbox"); b.textContent = message; m.appendChild(b);
    chat.appendChild(m); syncEmpty(); scrollDown();
  }

  function addFeedback(text) {
    const m = newRound();
    renderContent(m.querySelector(".content"), String(text));
    scrollDown();
  }

  function renderItems(items) {
    chat.innerHTML = ""; cur = null;
    let last = null;
    for (const it of items) {
      if (it.role === "user") { addUser(it.text, it.images); last = null; }
      else if (it.role === "assistant") {
        last = newRound(); renderContent(last.querySelector(".content"), it.text);
      } else if (it.role === "tool") {
        if (!last || chat.lastElementChild !== last) last = newRound();
        addTool(last, it.name, it.args, true);
      }
    }
    syncEmpty(); stick = true; scrollDown(true);
  }

  // ------------------------------------------------------------ streaming state
  function setStatus(label, shimmer) {
    if (!cur) return;
    phase = label;
    statusEl = cur.querySelector(".status");
    statusEl.dataset.shimmer = shimmer ? "1" : "";
    paintStatus();
  }
  function paintStatus() {
    if (!statusEl) return;
    const s = ((performance.now() - t0) / 1000).toFixed(1);
    statusEl.innerHTML = `<span class="dot"></span><span class="${statusEl.dataset.shimmer ? "shimmer" : ""}">${esc(phase)}… ${s}s</span>`;
  }
  function clearStatus() { if (statusEl) statusEl.innerHTML = ""; statusEl = null; }

  function queueRender() {
    if (renderQueued) return; renderQueued = true;
    requestAnimationFrame(() => {
      renderQueued = false;
      if (!cur) return;
      const c = cur.querySelector(".content"); renderContent(c, raw); scrollDown();
    });
  }

  function handle(ev, silentCommand) {
    switch (ev.type) {
      case "reply_start":
        if (cur && roundIsEmpty(cur)) cur.remove();
        cur = newRound(); raw = ""; generating = true; refreshButtons(); setStatus("Processing", false); scrollDown(); break;
      case "phase": cur = cur || newRound(); setStatus(ev.label, false); break;
      case "thinking": setStatus("Thinking", true); break;
      case "tool_call": setStatus("Calling tool", false); break;
      case "stream": clearStatus(); raw = ev.text; queueRender(); break;
      case "generation_done": generating = false; clearStatus(); refreshButtons(); break;
      case "tools_start":
        cur = cur || newRound();
        cur._lines = ev.calls.map((c) => addTool(cur, c.name, c.args, false)); scrollDown(); break;
      case "permission_required": {
        const serializedArgs = JSON.stringify(ev.arguments, null, 2);
        const args = serializedArgs.length > 2400
          ? serializedArgs.slice(0, 2397) + "..."
          : serializedArgs;
        const approved = window.confirm(`Allow ${ev.name}?\n\n${args}`);
        fetch("/api/permission", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ request_id: ev.request_id, approved })
        }).then((response) => {
          if (!response.ok) throw new Error(`Permission response failed (${response.status})`);
        }).catch((err) => {
          addError(String(err.message || err));
          stop();
        });
        break;
      }
      case "tools_done": (cur && cur._lines || []).forEach(markDone); break;
      case "error": clearStatus(); addError(ev.message); break;
      case "redraw": cur = null; renderItems(ev.items); break;
      case "command_feedback":
        if (!silentCommand) {
          addUser(ev.prompt);
          addFeedback(ev.text);
        }
        break;
      case "done": finish(); break;
    }
  }

  function finish() {
    clearStatus(); clearInterval(timer);
    if (cur && roundIsEmpty(cur)) cur.remove();
    cur = null; busy = false; generating = false; syncEmpty(); refreshButtons(); input.focus();
  }

  // ------------------------------------------------------------ sending
  async function send(text, options) {
    text = text.trim();
    if (!text || busy || recording || startingRecording || transcribing) return;
    const silentCommand = !!(options && options.silentCommand);
    busy = true; generating = false; stick = true;
    const cmd = text.startsWith("/");
    const mine = files.slice();
    input.value = ""; autosize(); hideSlash(); files = []; renderChips(); refreshButtons();
    if (cmd) { if (!silentCommand) addUser(text); }
    else addUser(text, mine.map((f) => f._url));
    scrollDown(true);
    t0 = performance.now(); clearInterval(timer); timer = setInterval(paintStatus, 100);

    try {
      if (!cmd) {
        await fetch("/api/attachments/clear", { method: "POST" });
        if (mine.length) {
          const fd = new FormData(); mine.forEach((f) => fd.append("files", f));
          const up = await fetch("/api/upload", { method: "POST", body: fd });
          if (!up.ok) throw new Error((await up.json().catch(() => ({}))).error || "Upload failed");
        }
      }
      const res = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt: text }) });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Server error ${res.status}`);
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const line = block.split("\n").find((l) => l.startsWith("data: "));
          if (line) { try { handle(JSON.parse(line.slice(6)), silentCommand); } catch (e) { console.error(e); } }
        }
      }
    } catch (err) {
      addError(String(err.message || err));
    } finally {
      finish();
    }
  }

  async function stop() { try { await fetch("/api/stop", { method: "POST" }); } catch (e) {} }

  function refreshButtons() {
    sendBtn.classList.toggle("stop", busy && generating);
    sendBtn.title = busy && generating ? "Stop generating" : "Send message";
    if (busy) sendBtn.disabled = !generating;
    else sendBtn.disabled = !input.value.trim() || recording || startingRecording || transcribing;
    voiceBtn.disabled = busy || startingRecording || transcribing;
    voiceBtn.classList.toggle("recording", recording);
    voiceBtn.title = recording ? "Stop recording" : "Start voice input";
    voiceBtn.setAttribute("aria-label", voiceBtn.title);
    voiceBtn.setAttribute("aria-pressed", String(recording));
    document.querySelectorAll("[data-cmd], #newChat, #attach").forEach((b) => (b.disabled = busy || transcribing));
  }

  // ------------------------------------------------------------ composer
  function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 220) + "px"; }

  async function startRecording() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      addError("This browser does not support microphone recording. Open Infinity on localhost or in a secure context.");
      return;
    }

    startingRecording = true;
    voiceStatus.textContent = " Requesting microphone access...";
    refreshButtons();
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const options = {};
      if (MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) options.mimeType = "audio/webm;codecs=opus";
      else if (MediaRecorder.isTypeSupported("audio/webm")) options.mimeType = "audio/webm";
      const stream = mediaStream;
      const recorder = new MediaRecorder(stream, options);
      let recordingFailed = false;
      mediaRecorder = recorder;
      audioChunks = [];
      recorder.addEventListener("dataavailable", (event) => {
        if (event.data.size) audioChunks.push(event.data);
      });
      recorder.addEventListener("stop", () => {
        if (recordingFailed) return;
        const blob = new Blob(audioChunks, { type: recorder.mimeType || "audio/webm" });
        audioChunks = [];
        stream.getTracks().forEach((track) => track.stop());
        if (mediaStream === stream) mediaStream = null;
        if (mediaRecorder === recorder) mediaRecorder = null;
        recording = false;
        voiceStatus.textContent = blob.size ? " Transcribing locally..." : "";
        refreshButtons();
        transcribeRecording(blob);
      });
      recorder.addEventListener("error", (event) => {
        recordingFailed = true;
        stream.getTracks().forEach((track) => track.stop());
        if (mediaStream === stream) mediaStream = null;
        if (mediaRecorder === recorder) mediaRecorder = null;
        recording = false;
        audioChunks = [];
        voiceStatus.textContent = "";
        refreshButtons();
        addError("Microphone recording failed: " + (event.error?.message || event.message || "unknown recording error"));
      });
      recorder.start();
      recording = true;
      voiceStatus.textContent = " Recording — click the microphone to stop.";
    } catch (err) {
      if (mediaStream) mediaStream.getTracks().forEach((track) => track.stop());
      mediaStream = null;
      mediaRecorder = null;
      recording = false;
      voiceStatus.textContent = "";
      addError("Could not start microphone recording: " + String(err.message || err));
    } finally {
      startingRecording = false;
      refreshButtons();
    }
  }

  async function transcribeRecording(blob) {
    if (!blob.size) {
      voiceStatus.textContent = "";
      addError("No audio was recorded.");
      return;
    }

    transcribing = true;
    voiceStatus.textContent = " Transcribing locally with Whisper medium.en...";
    refreshButtons();
    try {
      const extension = blob.type.includes("ogg") ? "ogg" : blob.type.includes("mp4") ? "mp4" : "webm";
      const form = new FormData();
      form.append("audio", blob, "recording." + extension);
      const response = await fetch("/api/transcribe", { method: "POST", body: form });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || `Server error ${response.status}`);
      const text = String(result.text || "").trim();
      if (!text) {
        voiceStatus.textContent = " No speech was recognized.";
        return;
      }
      const existing = input.value.trimEnd();
      input.value = existing ? existing + "\n" + text : text;
      autosize();
      updateSlash();
      input.focus();
    } catch (err) {
      addError("Voice transcription failed: " + String(err.message || err));
    } finally {
      transcribing = false;
      if (voiceStatus.textContent.includes("Transcribing")) voiceStatus.textContent = "";
      refreshButtons();
    }
  }

  voiceBtn.addEventListener("click", () => {
    if (recording) mediaRecorder.stop();
    else if (!startingRecording && !transcribing && !busy) startRecording();
  });
  input.addEventListener("input", () => { autosize(); refreshButtons(); updateSlash(); });
  input.addEventListener("keydown", (e) => {
    if (!slash.hidden) {
      const items = [...slash.children];
      let i = items.findIndex((x) => x.classList.contains("active"));
      if (e.key === "ArrowDown") { e.preventDefault(); setActive(items, (i + 1) % items.length); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setActive(items, (i - 1 + items.length) % items.length); return; }
      if (e.key === "Escape") { hideSlash(); return; }
      if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey && items[i] && items[i].dataset.cmd !== input.value)) {
        e.preventDefault(); pick(items[i].dataset.cmd); return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!busy) send(input.value); }
  });
  sendBtn.addEventListener("click", () => { if (busy && generating) stop(); else send(input.value); });

  function updateSlash() {
    const v = input.value;
    if (!v.startsWith("/") || v.includes("\n") || (v.includes(" ") && !v.startsWith("/save_workflow"))) return hideSlash();
    const list = COMMANDS.filter(([c]) => c.startsWith(v.toLowerCase()) && c !== v);
    if (!list.length) return hideSlash();
    slash.innerHTML = "";
    list.forEach(([c, d], i) => {
      const it = el("div", "slash-item" + (i === 0 ? " active" : ""), `<b>${esc(c.trim())}</b><span>${esc(d)}</span>`);
      it.dataset.cmd = c;
      it.addEventListener("mousedown", (e) => { e.preventDefault(); pick(c); });
      slash.appendChild(it);
    });
    slash.hidden = false;
  }
  function setActive(items, n) { items.forEach((x, i) => x.classList.toggle("active", i === n)); items[n].scrollIntoView({ block: "nearest" }); }
  function hideSlash() { slash.hidden = true; }
  function pick(c) { input.value = c; hideSlash(); autosize(); refreshButtons(); input.focus(); }

  // ------------------------------------------------------------ attachments
  function addFiles(list) {
    for (const f of list) {
      if (!f.type.startsWith("image/")) continue;
      f._url = URL.createObjectURL(f); files.push(f);
    }
    renderChips();
  }
  function renderChips() {
    chips.innerHTML = ""; chips.hidden = !files.length;
    files.forEach((f, i) => {
      const c = el("div", "chip"); const im = el("img"); im.src = f._url;
      const x = el("button", null, "×"); x.type = "button"; x.title = "Remove";
      x.addEventListener("click", () => { files.splice(i, 1); renderChips(); });
      c.append(im, x); chips.appendChild(c);
    });
  }
  $("#attach").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => { addFiles(fileInput.files); fileInput.value = ""; });
  input.addEventListener("paste", (e) => {
    const imgs = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (imgs.length) { e.preventDefault(); addFiles(imgs); }
  });
  ["dragenter", "dragover"].forEach((n) => document.addEventListener(n, (e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); composer.classList.add("drag"); } }));
  ["dragleave", "drop"].forEach((n) => document.addEventListener(n, (e) => { if (n === "drop" || e.target === document.documentElement) composer.classList.remove("drag"); }));
  document.addEventListener("drop", (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); addFiles(e.dataTransfer.files); } });

  // ------------------------------------------------------------ sidebar / theme
  const mobile = () => matchMedia("(max-width: 800px)").matches;
  function openSidebar(on) {
    if (mobile()) { sidebar.classList.toggle("open", on); scrim.classList.toggle("show", on); }
    else sidebar.classList.toggle("collapsed", !on);
  }
  $("#sbOpen").addEventListener("click", () => openSidebar(mobile() ? true : sidebar.classList.contains("collapsed")));
  $("#sbClose").addEventListener("click", () => openSidebar(false));
  scrim.addEventListener("click", () => openSidebar(false));
  document.querySelectorAll("[data-cmd]").forEach((b) => b.addEventListener("click", () => { if (!busy) { send(b.dataset.cmd); if (mobile()) openSidebar(false); } }));
  $("#newChat").addEventListener("click", () => {
    if (busy) return;
    if (confirm("Start a separate chat? Your current conversation will remain saved.")) send("/new_session New chat", { silentCommand: true });
    if (mobile()) openSidebar(false);
  });

  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("theme", t); } catch (e) {}
    $("#themeIc").textContent = t === "dark" ? "☾" : "☀";
    $("#themeTxt").textContent = t === "dark" ? "Dark mode" : "Light mode";
  }
  $("#themeBtn").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
  applyTheme(document.documentElement.dataset.theme);

  // ------------------------------------------------------------ init
  (async function init() {
    try {
      const r = await fetch("/api/history"); const d = await r.json();
      renderItems(d.items || []);
      if (d.busy) addError("The backend is still busy with a previous request. Wait a moment, then refresh.");
    } catch (e) { addError("Could not load history: " + e.message); }
    refreshButtons(); input.focus();
  })();
})();
