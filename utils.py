import json
import os
from datetime import datetime
import base64
from typing import Literal

import requests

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

def save_config(config:dict,path:str=r".\config.json"):
    """Save configuration JSON and replace the file atomically when possible."""
    absolute_path = os.path.abspath(path)
    temp_path = absolute_path + ".tmp"
    with open(temp_path,'w',encoding='utf-8') as file:
        json.dump(config,file,indent=4)
        file.write('\n')
    os.replace(temp_path,absolute_path)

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

def save_history(history:list):
    #log("History Saved utils.txt save_history() line 63",path=r".\data\debug.txt",level="DEBUG")
    with open(r'.\data\history.json','w',encoding='utf-8') as f:
        json.dump(normalize_history(history),f,indent=4)
    
def load_history():
    try:
        with open(r".\data\history.json",'r',encoding='utf-8-sig') as file:
            return normalize_history(json.load(file))
    except FileNotFoundError:
        #return [{"role":"system","content":SYSTEM_PROMPT.format(tool_set="global_tools",instructions=None,memory=read_memory(),dt=get_datetime())}]
        return [{"role":"system","content":SYSTEM_PROMPT}]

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