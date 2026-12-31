"""
Infinity AI - web host.

Works like GUI.py, but instead of a PySide6 window it serves a ChatGPT-style
website (default: http://localhost:8067) that talks to the same backend (main.py).

    python host.py                       -> http://127.0.0.1:8067
    python host.py --host 0.0.0.0        -> reachable from other devices on your network
    python host.py --host 0.0.0.0 --password mysecret   (HTTP basic auth, any username)

NOTE: the backend can control your desktop, read/write files and run code, so only
expose it to other machines if you trust the network (and use --password).
"""
import argparse
import json
import os
import queue
import re
import sys
import tempfile
import threading
import uuid

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)                      # main.py uses relative paths (.\functions, .\data ...)
sys.path.insert(0, BASE_DIR)

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

import main as backend
from main import execute_tools, generate, history, run_command, run_lifecycle_hooks, utils

PORT = 8067
WEB_DIR = os.path.join(BASE_DIR, "host_web")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
UPLOAD_DIR = os.path.join(BASE_DIR, "data", "host_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="/static")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024

_password = None
_lock = threading.Lock()
_permission_lock = threading.Lock()
_permission_requests = {}
_state = {"busy": False, "stop": None}


# ======================================================================================
#  HELPERS (history -> JSON items)
# ======================================================================================
def _short(s, n=160):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "\u2026"


def fmt_args(raw):
    """Tool arguments -> one compact line:  query="cats", max_results=5"""
    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(raw) if raw else {}
        except Exception:
            return _short(raw, 300)
    if not isinstance(data, dict):
        return _short(data, 300)
    parts = [f"{k}={json.dumps(v, ensure_ascii=False, default=str)}" for k, v in data.items()]
    return _short(", ".join(parts), 300)


def split_content(content):
    """message content -> (text, [image data-urls])"""
    if content is None:
        return "", []
    if isinstance(content, str):
        return content.strip(), []
    texts, images = [], []
    for item in content:
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, dict):
            if item.get("type") in ("text", "input_text", "output_text"):
                texts.append(item.get("text", ""))
            elif item.get("type") in ("image_url", "input_image"):
                image_url = item.get("image_url") or {}
                images.append(image_url.get("url", "") if isinstance(image_url, dict) else image_url)
    return "\n".join(t for t in texts if t).strip(), [i for i in images if i]


def history_items():
    items = []
    for m in history.history[1:]:
        role = (m.get("role") or "").lower()
        if role == "user":
            text, images = split_content(m.get("content"))
            if text or images:
                items.append({"role": "user", "text": text, "images": images})
        elif role == "assistant":
            text, _ = split_content(m.get("content"))
            if text:
                items.append({"role": "assistant", "text": text})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                items.append({"role": "tool", "name": fn.get("name", "?"), "args": fmt_args(fn.get("arguments", ""))})
        if m.get("type") == "function_call":
            items.append({
                "role": "tool",
                "name": m.get("name", "?"),
                "args": fmt_args(m.get("arguments", "")),
            })
    return items


def pending_images():
    pending = getattr(backend, "msg", "")
    if isinstance(pending, list):
        return sum(1 for x in pending if isinstance(x, dict) and x.get("type") == "input_image")
    return 0


def add_prompt_to_history(prompt):
    pending = getattr(backend, "msg", "")
    # (/clear in main.py can leave a dict in backend.msg - only a list means real attachments)
    if isinstance(pending, list) and pending:
        content = list(pending)
        content.append({"type": "input_text", "text": prompt})
    else:
        content = prompt
    history.history.append({"role": "user", "content": content})
    history.run_tool_turns = 0
    backend.msg = ""


def norm_cmd(s):
    head, sep, rest = s.partition(" ")
    return head.lower() + sep + rest


# ======================================================================================
#  BACKEND LOOP (same flow as GUI.py's _process_prompt)
# ======================================================================================
def process_prompt(prompt, stop_event, emit):
    payload = {"session_id": history.session_id, "prompt": prompt}
    run_lifecycle_hooks("before_run", payload)
    try:
        _process_prompt_inner(prompt, stop_event, emit)
    except Exception:
        try:
            run_lifecycle_hooks("after_run", payload)
        except Exception as hook_error:
            utils.log(f"After-run hook failed: {type(hook_error).__name__}: {hook_error}", level="ERROR")
        raise
    run_lifecycle_hooks("after_run", payload)


def _process_prompt_inner(prompt, stop_event, emit):
    if prompt.startswith("/"):
        emit("phase", label="Running command")
        feedback = run_command(norm_cmd(prompt.strip()))
        if feedback:
            emit("redraw", items=history_items())
            emit("command_feedback", prompt=prompt, text=str(feedback))
            return
        add_prompt_to_history(prompt)
    else:
        add_prompt_to_history(prompt)

    utils.save_history(history.history)

    errors = 0
    while True:
        if stop_event.is_set():
            break
        tool_dict, visible = None, False
        thinking_sent = tool_sent = False
        last = sent = ""
        emit("reply_start")
        stream = generate()
        stream_completed = False
        while True:
            try:
                update = next(stream)
            except StopIteration:
                stream_completed = True
                break
            if update.get("thinking") is True and not visible and not thinking_sent:
                emit("thinking")
                thinking_sent = True
            if update.get("tool_call") and not tool_sent:
                emit("tool_call")
                tool_sent = True
            content = update.get("content") or ""
            if content and content != last:
                last, visible = content, True
                emit("stream", text=content)
                sent = content
            if update.get("tools") is not None:
                tool_dict = update["tools"]
                visible = True
            if stop_event.is_set():
                break
        if stop_event.is_set() and not stream_completed:
            stream.close()
        if last and last != sent:
            emit("stream", text=last)
        emit("generation_done")

        if stop_event.is_set():
            if last and not stream_completed:
                history.history.append({
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": last}],
                })
            history.user_turn = True
            utils.save_history(history.history)
            return

        if not tool_dict:
            break
        if tool_dict.get("error"):
            emit("error", message=tool_dict["error"])
            errors += 1
            if errors >= 3:
                break
            continue
        errors = 0
        calls = [{"name": v.get("name", "?"), "args": fmt_args(v.get("arguments_str", ""))} for v in tool_dict.values()]
        emit("tools_start", calls=calls)
        def request_permission(name, arguments):
            request_id = uuid.uuid4().hex
            request_state = {"event": threading.Event(), "approved": False}
            with _permission_lock:
                _permission_requests[request_id] = request_state
            emit("permission_required", request_id=request_id, name=name, arguments=arguments)
            try:
                while not request_state["event"].wait(0.1):
                    if stop_event.is_set():
                        return False
                return request_state["approved"]
            finally:
                with _permission_lock:
                    _permission_requests.pop(request_id, None)

        execute_tools(tool_dict, permission_callback=request_permission)
        emit("tools_done")

    utils.save_history(history.history)


# ======================================================================================
#  ROUTES
# ======================================================================================
@app.before_request
def _auth():
    if _password is None:
        return None
    auth = request.authorization
    if auth and auth.password == _password:
        return None
    return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Infinity AI"'})


@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/api/history")
def api_history():
    return jsonify(items=history_items(), busy=_state["busy"], images=pending_images())


@app.post("/api/upload")
def api_upload():
    with _lock:
        if _state["busy"]:
            return jsonify(error="Busy - wait for the current reply to finish."), 409
    added = 0
    for f in request.files.getlist("files"):
        ext = os.path.splitext(f.filename or "")[1].lower()
        if ext not in IMAGE_EXTS:
            continue
        path = os.path.join(UPLOAD_DIR, uuid.uuid4().hex + ext)
        f.save(path)
        try:
            url = utils.get_base64_url(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        if not isinstance(backend.msg, list):
            backend.msg = []
        backend.msg.append({"type": "input_image", "image_url": url})
        added += 1
    return jsonify(added=added, images=pending_images())


@app.post("/api/transcribe")
def api_transcribe():
    audio = request.files.get("audio")
    if audio is None or not audio.filename:
        return jsonify(error="No audio recording was provided."), 400

    suffix = {
        "audio/mp4": ".mp4",
        "audio/mpeg": ".mp3",
        "audio/ogg": ".ogg",
        "audio/wav": ".wav",
        "audio/webm": ".webm",
    }.get(audio.mimetype, ".webm")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="infinity-voice-",
            suffix=suffix,
            dir=UPLOAD_DIR,
            delete=False,
        ) as temp_audio:
            audio.save(temp_audio)
            temp_path = temp_audio.name

        if os.path.getsize(temp_path) == 0:
            return jsonify(error="The audio recording is empty."), 400

        result = backend.transcribe(temp_path)
        if result["status"] == "error":
            return jsonify(error=result["msg"]), 500
        return jsonify(text=result["msg"])
    except Exception as err:
        app.logger.exception("Local voice transcription failed")
        return jsonify(error=f"Local transcription failed: {err}"), 500
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                app.logger.exception("Could not remove temporary audio recording")


@app.post("/api/attachments/clear")
def api_clear_attachments():
    backend.msg = ""
    return jsonify(images=0)


@app.post("/api/stop")
def api_stop():
    ev = _state.get("stop")
    if ev is not None:
        ev.set()
    return jsonify(ok=True)


@app.post("/api/permission")
def api_permission():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("approved"), bool):
        return jsonify(error="Expected a request ID and boolean approval decision."), 400
    request_id = data.get("request_id")
    if not isinstance(request_id, str):
        return jsonify(error="A valid request ID is required."), 400
    with _permission_lock:
        pending = _permission_requests.get(request_id)
        if pending is None:
            return jsonify(error="Permission request is no longer pending."), 404
        if pending["event"].is_set():
            return jsonify(error="Permission request has already been answered."), 409
        pending["approved"] = data["approved"]
        pending["event"].set()
    return jsonify(ok=True)


@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    prompt = (data.get("prompt") or "").strip()
    if not prompt:
        return jsonify(error="Empty message."), 400
    if prompt.lower() in ("/exit", "/bye"):
        return jsonify(error="/exit is disabled in the web host - stop it from the terminal (Ctrl+C)."), 400

    with _lock:
        if _state["busy"]:
            return jsonify(error="Busy - wait for the current reply to finish."), 409
        _state["busy"] = True
        stop_event = threading.Event()
        _state["stop"] = stop_event

    q = queue.Queue()

    def emit(kind, **kw):
        q.put({"type": kind, **kw})

    def worker():
        try:
            process_prompt(prompt, stop_event, emit)
        except SystemExit:
            emit("error", message="The backend tried to exit.")
        except Exception as err:
            utils.log(
                f"Chat request failed ({type(err).__name__}): {err}",
                level="ERROR",
            )
            emit("error", message=str(err) or type(err).__name__)
        finally:
            try:
                utils.save_history(history.history)
            except Exception as err:
                app.logger.exception("Could not save conversation history")
                emit("error", message=f"Could not save conversation history: {err}")
            with _lock:
                _state["busy"] = False
                _state["stop"] = None
            emit("done")

    threading.Thread(target=worker, daemon=True).start()

    def sse():
        try:
            while True:
                try:
                    ev = q.get(timeout=15)
                except queue.Empty:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev["type"] == "done":
                    break
        finally:
            stop_event.set()    # client left (tab closed / refreshed) -> stop generating & tool loop

    return Response(
        stream_with_context(sse()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ======================================================================================
#  ENTRY POINT
# ======================================================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Infinity AI web host")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="bind address (remote addresses require --password)",
    )
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--password", default=None, help="HTTP basic-auth password")
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1") and not args.password:
        parser.error("--password is required when binding to a non-loopback address")
    _password = args.password
    print(f"\n  Infinity AI is running ->  http://{args.host}:{args.port}\n")
    app.run(host=args.host, port=args.port, threaded=True, debug=False)
