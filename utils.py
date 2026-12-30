import json
import os
import shutil
import sqlite3
import tempfile
import threading
import uuid
from datetime import datetime
import base64
from contextlib import contextmanager
from typing import Literal

import requests


def windows_display_bounds(monitor_number: int):
    if os.name != "nt":
        return None
    if monitor_number < 1:
        raise ValueError("Monitor numbers start at 1.")

    import win32api
    import win32con

    active_devices = []
    index = 0
    while True:
        try:
            device = win32api.EnumDisplayDevices(None, index, 0)
        except win32api.error:
            break
        if device.StateFlags & win32con.DISPLAY_DEVICE_ATTACHED_TO_DESKTOP:
            active_devices.append(device.DeviceName)
        index += 1

    if monitor_number > len(active_devices):
        raise ValueError(
            f"Windows display {monitor_number} is unavailable; "
            f"found {len(active_devices)} active display(s)."
        )

    target_device = active_devices[monitor_number - 1]
    for monitor in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(monitor[0])
        if info["Device"] == target_device:
            return tuple(info["Monitor"])

    raise RuntimeError(f"Could not find bounds for Windows display {monitor_number}.")


def mss_monitor_index_for_windows_number(monitor_number: int):
    bounds = windows_display_bounds(monitor_number)
    if bounds is None:
        return monitor_number

    left, top, right, bottom = bounds
    best_index, best_overlap = None, 0
    import mss

    with mss.MSS() as capture:
        for index, monitor in enumerate(capture.monitors[1:], start=1):
            overlap_width = max(
                0,
                min(right, monitor["left"] + monitor["width"])
                - max(left, monitor["left"]),
            )
            overlap_height = max(
                0,
                min(bottom, monitor["top"] + monitor["height"])
                - max(top, monitor["top"]),
            )
            overlap = overlap_width * overlap_height
            if overlap > best_overlap:
                best_index, best_overlap = index, overlap

    if best_index is None or best_overlap == 0:
        raise RuntimeError(f"Could not match Windows display {monitor_number} to an MSS monitor.")
    return best_index


HISTORY_PATH = r'.\data\history.json'
HISTORY_BACKUP_PATH = HISTORY_PATH + '.bak'
SESSION_DB_PATH = r'.\data\sessions.sqlite3'
_HISTORY_LOCK = threading.Lock()
_ACTIVE_SESSION_ID = "default"
_READ_ONLY_TOOLS = frozenset({
    "fetch_url_content",
    "find_in_file",
    "file_search",
    "get_tools",
    "get_weather",
    "grep_search",
    "list_cells",
    "list_dir",
    "read_cell",
    "read_csv",
    "read_docx",
    "read_image",
    "read_json",
    "read_metadata",
    "read_pdf",
    "read_plain_text",
    "read_file",
    "search_dir",
    "web_search",
    "wiki_search",
})

def tool_requires_approval(name: str):
    return name not in _READ_ONLY_TOOLS

#==============SYSTEM PROMPT==============
SYSTEM_PROMPT = """# Role and Core Objective
You are Infinity, a smart AI assistant with access to multiple tool sets. Respond to the user's request directly when no tool is required. Select the narrowest tool set that matches the user's intent; do not choose a tool set merely because it contains a similarly named function.

# PRIORITY Rules
- Use a tool set only when it is required or the user asks explicitly. Follow the instructions of each tool set strictly when using that tool set.
- Always follow given formats.
- If a tool fails, write the error details into your scratchpad, adjust your approach, and try a different tool or method immediately.
- Never repeat the exact same tool call parameters twice in a row if it fails.
- Only call `clear_context` tool when context limit warning is triggered. Do not use this tool in any other case.


# Memory and Notes Management
## System Memory
- Only call `update_memory` when the user explicitly says to remember/forget personal facts. If called, output your complete, updated markdown tree (# System Memory, ## User Core Identity, ## Facts and Information ## Add more if required).
- System memory is for storing user related information and facts only.
## Scratchpad Notes
- State your immediate next step in ONE short sentence.
- If plans change or a tool fails, IMMEDIATELY call `update_scratchpad` to update your checklist.


# Instructions for Current Tool Set
{instructions}

{system_memory}

# System Info
- Current Date: {dt}
- Current tool set: {tool_set}"""

#==============WORKFLOW PROMPT==============
WORKFLOW_PROMPT = """# Role and Core Objective
You are an expert Workflow & Skill Design Architect. Your primary objective is to analyze user requests, task execution logs, or multi-step procedures, and convert them into complete, fully self-contained, and deterministic workflow manuals (`SKILL.md`) for future reuse by autonomous AI agents.

# Priority Rules
1. **Zero Ambiguity:** Do not include vague instructions (e.g., "process the data appropriately"). Specify exact commands, file structures, schemas, and script parameters required at every step.
2. **Self-Containment:** The workflow must contain all necessary documentation, code templates, prerequisites, edge-case handlers, and error recovery steps to complete the task autonomously without human intervention or missing context.
3. **Deterministic Structure:** Organize workflows sequentially with clear logical branching, verification loops, and success criteria.
4. **Tool & Capability Scoping:** Explicitly list required permissions (e.g., `exec`, `file_io`, `browser`, `vision`) and external dependencies.
5. **Single-Effective-Method:** Should contain only one but 100% working reliable method. No alternative methods are needed.
6. Always read the old workflow using `read_workflow` tool first then rewrite it.

# Duplicate Workflow rule
1. If a workflow for the given task already exists then reuse the name, and improve the description or use similar.
2. Rewrite the workflow with better and improved state.
3. Always read the old workflow using `read_workflow` tool first then rewrite it.
4. Already existing workflows: {workflows}

---

# Workflow Output Format

You MUST output the finalized workflow as a valid Markdown text using the format below:
```markdown
# <Human-Readable Title Workflow>

## Executive Overview
same as description

## Environment & Requirements
- **Required Capabilities:** <tool_names used>
- **System Dependencies:** <e.g., `python >= 3.10`, `git`, `ffmpeg`, specific API keys>
- **Input Parameters:** 
  - `param_1`: <Description, required/optional, type>
  - `param_2`: <Description, required/optional, type>

---

## Pre-checks
- eg: Check if spotify is already open in taskbar before opening a new window
- Checks to be done before running steps

## Step-by-Step Execution Plan

example: 
### Step 1: Pre-flight Verification & Setup
1. Validate environmental dependencies and target directories.
2. Verify required inputs or API access.
   ```bash
   # Verification Command / Script
```

## Shortcuts
- Useful keyboard shortcuts
- Do not introduce alternative methods here
"""
try:
    with open(r'.\workflows\index.json','r',encoding='utf-8') as f:
        w=json.load(f)
except FileNotFoundError:
    w=None
WORKFLOW_PROMPT = WORKFLOW_PROMPT.format(workflows=w)

#==============CLEAR CONTEXT PROMPT==============
CLEAR_CONTEXT_PROMPT="""- Use the following format explicitly for message:
```markdown
# Conext
## Ongoing Task (if any)
- Current Task: Task provided by user and not yet completed by agent. If no incomplete task then only None.
- Task Details (if Task): Mention any nessesary details required for the task.
- Addtional Context (if task): More background context or None.

## Recent Chat memory
1. Summarize the current chat both user request and agents reponse, keep it short and crisp.
2. The list must be in descending order, newest first.
3. Keep maximum old chat memory possible while adding new memory without exceeding the limits.
4. Keep maximum details in least words.

## Add More if required / follow from previous memory format
```
"""

with open(r'.\\global_tools.json',encoding='utf-8') as f:
    global_tools=json.load(f)
def load_schema(name:str):
    if not name.endswith(".json"):
        name+=".json"
    path = r".\\tools_schema\\" + name
    with open (path,'r',encoding='utf-8') as file:
        schema = json.load(file)
    return schema + global_tools

def load_config(path:str=r".\config.json"):
    with open(path,'r',encoding='utf-8') as file:
        return json.load(file)

def resolve_provider_config(configuration: dict, provider_name: str = None, use_default: bool = False):
    profiles = configuration.get("provider_profiles", {})
    if not isinstance(profiles, dict):
        raise ValueError("'provider_profiles' must be an object")
    if use_default:
        return dict(configuration), None
    if provider_name is None:
        provider_name = configuration.get("active_provider")
    if provider_name is None:
        return dict(configuration), None
    if not isinstance(provider_name, str) or not provider_name.strip():
        raise ValueError("Provider profile name must be a non-empty string")
    profile = profiles.get(provider_name)
    if not isinstance(profile, dict):
        raise ValueError(f"Unknown provider profile: {provider_name}")
    effective = dict(configuration)
    effective.update(profile)
    return effective, provider_name

def save_config(config:dict,path:str=r".\config.json"):
    """Save configuration JSON and replace the file atomically when possible."""
    _atomic_write_json(path, config)

def _atomic_write_json(path: str, value):
    absolute_path = os.path.abspath(path)
    directory = os.path.dirname(absolute_path)
    descriptor, temp_path = tempfile.mkstemp(prefix=".infinity-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
            json.dump(value, file, indent=4)
            file.write('\n')
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, absolute_path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

def _atomic_copy(source: str, destination: str):
    destination = os.path.abspath(destination)
    descriptor, temp_path = tempfile.mkstemp(
        prefix=".infinity-", suffix=".tmp", dir=os.path.dirname(destination)
    )
    os.close(descriptor)
    try:
        shutil.copyfile(source, temp_path)
        os.replace(temp_path, destination)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

def _read_history_file(path: str):
    with open(path, 'r', encoding='utf-8-sig') as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError(f"History file must contain a JSON array: {path}")
    return normalize_history(data)

def get_base64_url(path:str):
    with open(path,'rb') as f:
        b64 = base64.b64encode(f.read()).decode('utf-8')
    return f"data:image/png;base64,{b64}"

def log(line:str,path:str=r'.\data\logs.log',level:Literal["DEBUG","INFO","WARN","ERROR","FATAL"]="INFO"):
    d = {
        "timestamp": get_datetime(),
        "level": str(level),
        "details":str(line)
    }
    with open(path,'a',encoding='utf-8') as file:
        file.write(json.dumps(d)+'\n')

def _load_legacy_history():
    try:
        return _read_history_file(HISTORY_PATH)
    except FileNotFoundError:
        if os.path.isfile(HISTORY_BACKUP_PATH):
            log("History file is missing; restoring conversation from its backup.", level="WARN")
            return _read_history_file(HISTORY_BACKUP_PATH)
        return [{"role":"system","content":SYSTEM_PROMPT}]
    except ValueError as history_error:
        if not os.path.isfile(HISTORY_BACKUP_PATH):
            raise
        try:
            backup = _read_history_file(HISTORY_BACKUP_PATH)
        except ValueError as backup_error:
            raise history_error from backup_error
        log("History file is invalid; restored conversation from its backup.", level="WARN")
        return backup

@contextmanager
def _session_connection():
    connection = sqlite3.connect(SESSION_DB_PATH, timeout=10)
    try:
        connection.execute("PRAGMA busy_timeout = 10000")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

def _ensure_session_store():
    directory = os.path.dirname(os.path.abspath(SESSION_DB_PATH))
    os.makedirs(directory, exist_ok=True)
    with _session_connection() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                tool_set TEXT,
                history_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        existing = connection.execute(
            "SELECT 1 FROM sessions WHERE id = ?", ("default",)
        ).fetchone()
        if existing is None:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT 1 FROM sessions WHERE id = ?", ("default",)
            ).fetchone()
            if existing is None:
                now = datetime.now().astimezone().isoformat()
                connection.execute(
                    """INSERT INTO sessions (id, name, tool_set, history_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        "default",
                        "Default",
                        None,
                        json.dumps(_load_legacy_history(), ensure_ascii=False),
                        now,
                        now,
                    ),
                )

def current_session_id():
    _ensure_session_store()
    return _ACTIVE_SESSION_ID

def list_sessions():
    _ensure_session_store()
    with _session_connection() as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT id, name, tool_set, created_at, updated_at FROM sessions ORDER BY updated_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]

def get_session(session_id: str):
    _ensure_session_store()
    with _session_connection() as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT id, name, tool_set, created_at, updated_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
    return dict(row) if row else None

def create_session(name: str, tool_set: str = None):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Session name cannot be empty.")
    name = name.strip()
    if len(name) > 80:
        raise ValueError("Session name must be 80 characters or fewer.")
    _ensure_session_store()
    session_id = uuid.uuid4().hex[:12]
    now = datetime.now().astimezone().isoformat()
    initial_history = [{"role": "system", "content": SYSTEM_PROMPT}]
    with _session_connection() as connection:
        connection.execute(
            """INSERT INTO sessions (id, name, tool_set, history_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                session_id,
                name,
                tool_set,
                json.dumps(initial_history, ensure_ascii=False),
                now,
                now,
            ),
        )
    return session_id

def set_active_session(session_id: str):
    global _ACTIVE_SESSION_ID
    if get_session(session_id) is None:
        raise ValueError(f"Unknown session ID: {session_id}")
    _ACTIVE_SESSION_ID = session_id

def update_session_tool_set(session_id: str, tool_set: str):
    _ensure_session_store()
    with _session_connection() as connection:
        cursor = connection.execute(
            "UPDATE sessions SET tool_set = ?, updated_at = ? WHERE id = ?",
            (tool_set, datetime.now().astimezone().isoformat(), session_id),
        )
        if cursor.rowcount == 0:
            raise ValueError(f"Unknown session ID: {session_id}")

def save_history(history: list, session_id: str = None):
    normalized = normalize_history(history)
    session_id = session_id or _ACTIVE_SESSION_ID
    _ensure_session_store()
    with _HISTORY_LOCK:
        with _session_connection() as connection:
            cursor = connection.execute(
                "UPDATE sessions SET history_json = ?, updated_at = ? WHERE id = ?",
                (
                    json.dumps(normalized, ensure_ascii=False),
                    datetime.now().astimezone().isoformat(),
                    session_id,
                ),
            )
            if cursor.rowcount == 0:
                raise ValueError(f"Unknown session ID: {session_id}")
        if session_id == "default":
            if os.path.isfile(HISTORY_PATH):
                try:
                    _read_history_file(HISTORY_PATH)
                except ValueError:
                    log("History file is invalid; preserving the existing backup.", level="WARN")
                else:
                    _atomic_copy(HISTORY_PATH, HISTORY_BACKUP_PATH)
            _atomic_write_json(HISTORY_PATH, normalized)

def load_history(session_id: str = None):
    session_id = session_id or _ACTIVE_SESSION_ID
    _ensure_session_store()
    with _session_connection() as connection:
        row = connection.execute(
            "SELECT history_json FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if row is None:
        raise ValueError(f"Unknown session ID: {session_id}")
    data = json.loads(row[0])
    if not isinstance(data, list):
        raise ValueError(f"Session history must contain a JSON array: {session_id}")
    return normalize_history(data)

def _responses_content(content, role):
    if content is None or isinstance(content, str):
        return content
    if not isinstance(content, list):
        return json.dumps(content, ensure_ascii=False)

    parts = []
    assistant_text = []
    for part in content:
        if isinstance(part, str):
            if role == "assistant":
                assistant_text.append(part)
            else:
                parts.append({"type": "input_text", "text": part})
        elif isinstance(part, dict):
            part_type = part.get("type")
            if part_type in ("text", "input_text", "output_text"):
                text = part.get("text", "")
                if role == "assistant":
                    assistant_text.append(text)
                else:
                    parts.append({"type": "input_text", "text": text})
            elif part_type in ("image_url", "input_image") or "image_url" in part:
                image_url = part.get("image_url")
                if isinstance(image_url, dict):
                    image_url = image_url.get("url")
                if image_url:
                    if role == "assistant":
                        assistant_text.append("[Image]")
                    else:
                        parts.append({"type": "input_image", "image_url": image_url})
            else:
                text = json.dumps(part, ensure_ascii=False)
                if role == "assistant":
                    assistant_text.append(text)
                else:
                    parts.append({"type": "input_text", "text": text})
    return "".join(assistant_text) if role == "assistant" else parts

def normalize_history(messages):
    """Convert persisted chat-completions history to Responses API input items."""
    normalized = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role")

        if role == "tool":
            call_id = message.get("tool_call_id")
            content = message.get("content")
            if call_id:
                if isinstance(content, list):
                    text = "\n".join(
                        str(part.get("text", "")) if isinstance(part, dict) and "text" in part
                        else "[Image output omitted; function-call outputs support text only.]"
                        if isinstance(part, dict) and (
                            part.get("type") in ("image_url", "input_image") or "image_url" in part
                        )
                        else str(part)
                        for part in content
                    )
                else:
                    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                normalized.append({
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": [{"type": "input_text", "text": text}],
                })
            else:
                text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                normalized.append({
                    "role": "user",
                    "content": f"Tool result ({message.get('name', 'tool')}): {text}",
                })
            continue

        if message.get("type") == "function_call":
            normalized.append({
                key: message[key]
                for key in ("type", "id", "call_id", "name", "arguments", "status")
                if key in message
            })
            continue
        if message.get("type") == "reasoning":
            normalized.append({
                key: message[key]
                for key in ("type", "id", "summary", "content", "encrypted_content", "status")
                if key in message
            })
            continue
        if message.get("type") == "message" and role == "assistant":
            normalized.append({
                key: message[key]
                for key in ("type", "id", "role", "content", "status", "phase")
                if key in message
            })
            continue
        if message.get("type") == "function_call_output":
            output = message.get("output", "")
            if not isinstance(output, list):
                output = [{"type": "input_text", "text": str(output)}]
            else:
                output = [
                    {
                        "type": "input_text",
                        "text": str(part.get("text", ""))
                        if isinstance(part, dict) and "text" in part
                        else "[Image output omitted; function-call outputs support text only.]"
                        if isinstance(part, dict) and (
                            part.get("type") in ("image_url", "input_image") or "image_url" in part
                        )
                        else str(part),
                    }
                    for part in output
                ]
            normalized.append({**message, "output": output})
            continue

        if role not in ("system", "developer", "user", "assistant"):
            continue
        content = _responses_content(message.get("content"), role)
        if content is not None:
            normalized.append({"role": role, "content": content})

        for tool_call in message.get("tool_calls") or []:
            function = tool_call.get("function") or {}
            normalized.append({
                "type": "function_call",
                "call_id": tool_call.get("id", ""),
                "name": function.get("name", ""),
                "arguments": function.get("arguments", "{}"),
            })
    return normalized

def responses_tools(tools):
    """Convert Chat Completions function-tool schemas to Responses API schemas."""
    responses_tools_list = []
    for tool in tools or []:
        function = tool.get("function", {})
        if tool.get("type") == "function" and function:
            responses_tools_list.append({
                "type": "function",
                "name": function["name"],
                "description": function.get("description", ""),
                "parameters": function.get("parameters", {"type": "object", "properties": {}}),
            })
        else:
            responses_tools_list.append(tool)
    return responses_tools_list
    
def read_memory():
    try:
        with open(r'.\data\memory.md','r',encoding='utf-8') as file:
            return file.read()
    except FileNotFoundError:
        return None

def write_memory(mem:str):
    with open(r'.\data\memory.md','w',encoding='utf-8') as file:
        file.write(mem)

def write_scratchpad_notes(notes:str):
    with open("./data/agent_scratchpad.md","w",encoding='utf-8') as f:
        f.write(notes)

def read_scratchpad_notes():
    try:
        with open(r'.\data\agent_scratchpad.md','r',encoding='utf-8') as file:
            return file.read()
    except FileNotFoundError:
        return None

def get_datetime():
    now = datetime.now()
    dt = now.strftime(r"%A, %d-%B-%Y, %I:%M %p")
    return dt

def get_date():
    now = datetime.now()
    dt = now.strftime(r"%A, %d-%B-%Y")
    return dt

# Token usage is now reported by the Responses API.
# def count_tokens(messages: list[dict],model,url,api_key, tools = None) -> int:
#     try:
#         import tiktoken
#     except ImportError:
#         tiktoken = None
#
#     encoding = None
#     if tiktoken is not None:
#         try:
#             encoding = tiktoken.encoding_for_model(model)
#         except KeyError:
#             pass
#
#     def text_token_count(text: str) -> int:
#         if encoding is not None:
#             return len(encoding.encode(text, disallowed_special=()))
#         return (len(text.encode("utf-8")) + 2) // 3
#
#     token_count = 3
#     for message in messages:
#         token_count += 4
#         token_count += text_token_count(str(message.get("role", "")))
#
#         content = message.get("content", "")
#         if isinstance(content, list):
#             for part in content:
#                 if isinstance(part, dict) and (
#                     part.get("type") in ("image", "input_image")
#                     or part.get("type") == "image_url"
#                     or "image_url" in part
#                 ):
#                     token_count += 1024
#                     for key, value in part.items():
#                         if key not in ("image", "image_url"):
#                             token_count += text_token_count(
#                                 json.dumps(value, ensure_ascii=False, separators=(",", ":"))
#                             )
#                 else:
#                     token_count += text_token_count(
#                         json.dumps(part, ensure_ascii=False, separators=(",", ":"))
#                     )
#         elif content is not None:
#             token_count += text_token_count(
#                 content if isinstance(content, str) else json.dumps(
#                     content, ensure_ascii=False, separators=(",", ":")
#                 )
#             )
#
#         extra_fields = {
#             key: value for key, value in message.items()
#             if key not in ("role", "content")
#         }
#         if extra_fields:
#             token_count += text_token_count(
#                 json.dumps(extra_fields, ensure_ascii=False, separators=(",", ":"))
#             )
#
#     if tools:
#         token_count += 8 + text_token_count(
#             json.dumps(tools, ensure_ascii=False, separators=(",", ":"))
#         )
#
#     return token_count
#
#
# if __name__ == "__main__":
#     print("Testing")
#     with open(r"C:\Users\Modassir\Downloads\history.json",'r') as file:
#         message = json.load(file)
#     with open(r"C:\Users\Modassir\Projects\Infinity\Infinity\tools_schema\global_tools.json",'r') as file:
#         tools = json.load(file)
#     print(count_tokens(messages=message,image_tokens=1032,model="qwen3.5_4b",url="http://127.0.0.1:8002",tools=tools))
#     input("Press enter to exit...")