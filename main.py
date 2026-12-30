import utils
from classes import tools,config,history

import json
import os
import base64
import time
import threading
from urllib.parse import quote

from rich.console import Console
console = Console()
from rich.live import Live
from rich.markdown import Markdown
from rich.text import Text
import mss

_transcription_lock = threading.Lock()
_transcription_model = None

#TOOLSETS and FUNCTIONS
from functions.web_search_tools import web_search_tool_map,web_search_instructions
from functions.desktop_functions import desktop_tool_map,desktop_tools_instructions
from functions.file_management_functions import file_management_tool_map,file_management_instructions
from functions.coding_functions import coding_tool_map,coding_instructions

tool_set_map={
    "web_search_tools": {"tool_map":web_search_tool_map,"instructions":web_search_instructions},
    "desktop_tools": {"tool_map":desktop_tool_map,"instructions":desktop_tools_instructions},
    "file_management_tools": {"tool_map":file_management_tool_map,"instructions":file_management_instructions},
    "coding_tools": {"tool_map":coding_tool_map,"instructions":coding_instructions},
}


warn2_color = "orange"#"df7700ff"
warn_color = "yellow"#"ffa600"
user_color = "green"#"#008A00"
assistant_color = "green"#"#00A800"
tool_color = "gray39"#"#303030"
response_color = "grey53"#"#636262"
error_color = "red"#"#ad0000"
thinking_color = "cyan"

#FOLDER SETUPS
os.makedirs(r'.\functions',exist_ok=True)
os.makedirs(r'.\tools_schema',exist_ok=True)
os.makedirs(r'.\data',exist_ok=True)
os.makedirs(r'.\workflows',exist_ok=True)


# GLOBAL FUNCTIONS
def view_screen(mon:int=config.mon):
    with mss.MSS() as screen:
        screen.shot(output="monitor-2.png", mon=mon)
    with open('monitor-2.png','rb') as img:
        base64img=base64.b64encode(img.read()).decode('utf-8')
    image_url = f"data:image/png;base64,{base64img}"
    return {
        "role":"tool",
        "name":"view_screen",
        "content":[{'type': 'input_text', 'text': f"User's screenshot at {utils.get_datetime()}"}, {'type': 'input_text', 'text': '[Image output omitted; function-call outputs support text only.]'}]
    }

def update_system_memory(memory:str):
    try:
        utils.write_memory(memory)
        return {
            "role":"tool",
            "name":"update_memory",
            "content":[{'type': 'input_text', 'text': 'Succesfully Written Memory!'}]
        }
    except Exception as e:
        return {
            "role":"tool",
            "name":"update_memory",
            "content":[{'type': 'input_text', 'text': f'An error occured: {e}'}]
        }

def draft_gmail(to:list=None, cc:list=None, bcc:list=None, subject:str=None, body:str=None, wait:int=5):
    base_url = "https://mail.google.com/mail/?view=cm&fs=1"
    params = []
    if to:
        params.append(f"to={quote(','.join(to))}")
    if cc:
        params.append(f"cc={quote(','.join(cc))}")
    if bcc:
        params.append(f"bcc={quote(','.join(bcc))}")
    if subject:
        params.append(f"su={quote(subject)}")
    if body:
        params.append(f"body={quote(body)}")
    gmail_url = f"{base_url}&{'&'.join(params)}" if params else base_url
    open = config.browser.open(gmail_url,new=0)
    if wait: 
        time.sleep(wait)
    if open:
        return {
            "role": "tool",
            "name": "draft_gmail",
            "content": [{'type': 'input_text', 'text': 'Gmail has been drafted successfully. Ask the user to check themselves to make sure and only send when user affirms. Do not send without user confirmation.'}]
        }
    else:
        return {"role": "tool","name": "draft_gmail","content": [{'type': 'input_text', 'text': 'Failed to open the browser to draft Gmail.'}]}

def get_tools(tool_set:str):
    tool_set=tool_set.lower()
    try:
        t = utils.load_schema(name=tool_set)
        t_map = tool_set_map[tool_set]["tool_map"] | global_tool_map
    except (FileNotFoundError,KeyError) as e:
        utils.log(line=f"main.py, line 101; error-> {e}")
        return {
            "role":"tool",
            "name":"get_tools",
            "content":[{'type': 'input_text', 'text': f'Invalid Tool Set Name: {tool_set}'}]
        }
    tools.tool_set=tool_set
    tools.tool_map=t_map
    tools.tools=t
    history.instructions=tool_set_map[tool_set].get("instructions",None)
    return {
        "role": "tool",
        "name": "get_tools",
        "content": [{'type': 'input_text', 'text': f'Switched tools to {tool_set}'}]
    }

def clear_context(message:str):
    history.history=[history.history[0]]
    history.history.extend(
        [
            {
                "role": "user",
                "content": "Continue with the task as per the previous agent (if no tasks / all tasks completed then inform me so)."
            },
            {
                "role": "assistant",
                "content": f"Previous Agent: \n{message}"
            }
        ]
    )
    return {
        "role": "tool",
        "name": "clear_context",
        "content": [{'type': 'input_text', 'text': 'Cleard context!'}]
    }


#----------TEST AND DEBUGGIN AREA----------
#print(json.dumps(fetch_url_content(url="https://www.timeanddate.com/worldclock/india/kolkata"),indent=4))
#f=desktop_tool_map["draft_gmail"]
#time.sleep(3)
#print(f("helo","nah"))
#exit()
#------------------------------------------


# GLOBAL VARIABLES, LOT OF PAIN AND BRAIN
global_tool_map = {
    "get_tools":get_tools,
    "view_screen":view_screen,
    "draft_gmail":draft_gmail,
    "update_system_memory":update_system_memory,
    "clear_context":clear_context
}
tools.tool_map=global_tool_map


# MAIN FUNCTIONS
def record_response_usage(response):
    usage = response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    total_tokens = usage.get("total_tokens") if isinstance(usage, dict) else getattr(usage, "total_tokens", None)
    if isinstance(total_tokens, int) and not isinstance(total_tokens, bool):
        history.update(total_tokens)
    else:
        utils.log("Responses API response did not include usage.total_tokens.", level="WARN")

def generate():
    output = ""
    response_items = {}
    pending_calls = {}
    history.update_sys_prompt()
    history.history = utils.normalize_history(history.history)
    history.optimize_history()
    
    if history.tokens >= (config.ctx_token-config.buffer_token):
        history.history.append(
            {
                "role": "user",
                "content": f"Critical Warning! Token Limit is near {history.tokens}/{config.ctx_token}({history.tokens/config.ctx_token*100}%). `clear_context` as soon as possible\n{utils.CLEAR_CONTEXT_PROMPT}"
            }
        )
    utils.save_history(history.history)
    response = config.client.responses.create(
        input=history.history,
        model=config.model,
        stream=True,
        tools=utils.responses_tools(tools.tools),
    )
    for event in response:
        event_type = getattr(event, "type", "")
        is_thinking = False
        tool_call = False

        if event_type == "response.output_text.delta":
            output += event.delta
        elif event_type in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
            is_thinking = True
        elif event_type == "response.output_item.added":
            item = event.item
            if getattr(item, "type", None) == "function_call":
                pending_calls[item.id] = {
                    "id": item.call_id,
                    "name": item.name,
                    "arguments_str": getattr(item, "arguments", "") or "",
                }
                tool_call = True
        elif event_type == "response.function_call_arguments.delta":
            pending_calls.setdefault(event.item_id, {
                "id": "",
                "name": "",
                "arguments_str": "",
            })["arguments_str"] += event.delta
            tool_call = True
        elif event_type == "response.output_item.done":
            item = event.item
            if getattr(item, "type", None) == "function_call":
                item_data = item.model_dump(exclude_none=True)
                response_items[event.output_index] = utils.normalize_history([item_data])[0]
                tool_call = True
            elif getattr(item, "type", None) == "message":
                item_data = item.model_dump(exclude_none=True)
                text = "".join(
                    part.get("text", "")
                    for part in item_data.get("content", [])
                    if part.get("type") == "output_text"
                )
                response_items[event.output_index] = utils.normalize_history([item_data])[0]
                if not output:
                    output = text
            elif getattr(item, "type", None) == "reasoning":
                item_data = item.model_dump(exclude_none=True)
                response_items[event.output_index] = utils.normalize_history([item_data])[0]
        elif event_type in ("response.completed", "response.incomplete"):
            record_response_usage(event.response)

        yield {
            "content": output,
            "thinking": is_thinking,
            "tool_call": tool_call,
            "tools": None,
        }

    if output and not any(item.get("role") == "assistant" for item in response_items.values()):
        response_items[-1] = {"role": "assistant", "content": output}

    tool_dict = {}
    for _, response_item in sorted(response_items.items()):
        if response_item.get("type") == "function_call":
            call_id = response_item["call_id"]
            tool_dict[response_item["call_id"]] = {
                "id": call_id,
                "name": response_item["name"],
                "arguments_str": response_item["arguments"],
            }
            history.history.append(response_item)
        else:
            history.history.append(response_item)

    for item_id, call in pending_calls.items():
        call_id = call["id"] or item_id
        if call_id not in tool_dict:
            tool_dict[call_id] = {
                "id": call_id,
                "name": call["name"],
                "arguments_str": call["arguments_str"] or "{}",
            }
            history.history.append({
                "type": "function_call",
                "call_id": call_id,
                "name": call["name"],
                "arguments": call["arguments_str"] or "{}",
            })

    if tool_dict:
        tool_dict = load_args(tool_dict)
        history.user_turn=False
        yield {
            "content": output,
            "thinking": None,
            "tool_call": True,
            "tools": tool_dict,
        }
        if tool_dict.get("error"):
            for call_id, call in tool_dict["calls"].items():
                if isinstance(call, dict) and call.get("id"):
                    history.history.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": [{"type": "input_text", "text": tool_dict["error"]}],
                    })
    else:
        history.user_turn=True
        yield {
            "content":output,
            "thinking":None,
            "tool_call":False,
            "tools":None
        }

def load_args(tool_dict:dict):
    if not tool_dict:
        return {}
    for id in tool_dict:
        args = tool_dict[id].get('arguments_str', tool_dict[id].get('arguments', ''))
        try:
            parsed_args = args if isinstance(args, dict) else json.loads(args) if args else {}
        except (json.decoder.JSONDecodeError, TypeError) as e:
            return {"error":f"Invalid Tool Call Generated: {e}\n{args}", "calls": tool_dict}
        if not isinstance(parsed_args, dict):
            return {
                "error": f"Invalid Tool Call Generated: arguments for {tool_dict[id].get('name', id)} must be a JSON object",
                "calls": tool_dict,
            }
        tool_dict[id]['args'] = parsed_args
    return tool_dict

def run_command(command: str):
    global msg
    if command[0]!="/":
        return False
    if command == '/exit' or command == '/bye':
        exit()
    elif command[:6] == "/image":
        path = command[7:].strip()
        if path.startswith('"'):
            path = path[1:-1]
        if not os.path.isfile(path):
            feedback= "Invalid Path"
        base64url=utils.get_base64_url(path)
        if not msg:
            msg = [{"type":"image_url","image_url":{"url":base64url}}]
        else:
            msg.append({"type":"image_url","image_url":{"url":base64url}})
        feedback= f"Image Attached: {path}"
    elif command == '/remove_imgs':
        msg = ""
        feedback= "Removed Attached Images"
    elif command == '/clear_imgs':
        h=history.history
        for i in range(len(h)):
            if h[i].get("role") == "user" and type(h[i].get("content"))==list:
                content = h[i]["content"]
                for j in range(len(content)):
                    if content[j].get("type") == "input_image" or content[j].get("image_url"):
                        content[j]={"type": "input_text", "text": "User removed the attached image from history."}
            elif h[i].get("type") == "function_call_output" and type(h[i].get("output"))==list:
                for j in range(len(h[i]["output"])):
                    if h[i]["output"][j].get("type") == "input_image":
                        h[i]["output"][j]={"type": "input_text", "text": "User removed the attached image from history."}
        utils.save_history(history.history)
        feedback= "All Images Cleared from History!"
    elif command == '/clear':
        history.optimize_history()
        if len(history.history)<4:
            feedback = "Not Enough chat messages to clear!"
        else:
            chat_logs=''
            for m in history.history[1:]:
                if m.get("type") == "function_call":
                    chat_logs += f"Tool Call: {m.get('name')}({m.get('arguments', '')})"
                elif m.get("type") == "function_call_output":
                    chat_logs += f"Tool Output: {_get_content(m.get('output'))}"
                else:
                    chat_logs += f"{m.get('role', 'assistant').upper()}: {_get_content(m.get('content'))}"
                chat_logs= chat_logs.strip() + '\n\n'
            response = config.client.responses.create(
                model=config.model,
                input=[
                    {"role":"system","content":f"You are a expert token truncation system model. Output only a message summarizing the given chat. {utils.CLEAR_CONTEXT_PROMPT}"},
                    {"role":"user","content":f"Truncate the following chat:\n{chat_logs}"},
                ],
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            record_response_usage(response)
            output = response.output_text
            history.history = [{"role":"system","content":utils.SYSTEM_PROMPT},{"role":"user","content":"Truncate this conversation."},{"role":"assistant","content":output}]
            utils.save_history(history.history)
            feedback= history.return_tokens()
    elif command == '/update':
        config.update_config()
        feedback= "Updated Config!"
    elif command == '/tokens':
        feedback= history.return_tokens()
    elif command == '/memory':
        feedback= f"**Model Memory:**\n{utils.read_memory()}"
    elif command == '/general_tools':
        if tools.tool_set == "general_tools":
            feedback= "General tools are already active!"
        get_tools("general_tools.json")
        feedback= "Switched back General tools"
    elif command == '/tools':
        feedback= f"Current Tool Set: {tools.tool_set}"
    elif command[:14] == '/save_workflow':
        name = command[15:]
        workflow = save_workflow(name=name)
        feedback= f"Saved workflow -> {workflow}"
    elif command == '/help':
        feedback= help_text
    elif command == '/del':
        history.history = [{"role":"system","content":utils.SYSTEM_PROMPT}]
        history.update_sys_prompt()
        utils.save_history(history.history)
        feedback= "History Context Erased"
    elif command[0] == '/':
        feedback= f"Unknown Command: {command}"
    else:
        feedback= None

    if feedback:
        #history.history.append({"role":"user","content":command})
        #history.history.append({"role":"assistant","content":feedback})
        return feedback
    else:
        return False

def execute_tools(tool_dict:dict):
    tool_calls=[]
    tool_responses = []
    if not tool_dict:
        return
    for id in tool_dict:
        name = tool_dict[id]["name"]
        args = tool_dict[id]["args"]
        tool_calls.append(f"[Executed:] {name}({args})")
        call_item = {
            "type": "function_call",
            "call_id": tool_dict[id]["id"],
            "name": name,
            "arguments": tool_dict[id]["arguments_str"],
        }
        if not any(
            item.get("type") == "function_call" and item.get("call_id") == tool_dict[id]["id"]
            for item in history.history
        ):
            history.history.append(call_item)
        try:
            tool_response = tools.tool_map[name](**args) #Tool Execution is here............
        except Exception as e:
            tool_response = {
                "role":"tool",
                "name":name,
                "content":[{"type":"input_text","text":f"An error occured while executing tool call: {e}"}]
            }
        content = tool_response["content"]
        history.history.append({
            "type": "function_call_output",
            "call_id": tool_dict[id]["id"],
            "output": content,
        })
        utils.save_history(history.history)

        #printing tool response...lwk, nothing important
        if type(content) == list:
            output = ''
            for i in content:
                if isinstance(i, dict) and i.get("text"):
                    output += i.get("text") + '\n'
            output = output.strip()
        else:
            output = str(content or "").strip()
        output = output.strip().splitlines()
        if not output:
            print_output = "No Output / Only Image Output"
        elif len(output)>1:
            print_output = output[0][:50].strip() +'...'
        elif len(output[0])>50:
            print_output = output[0][:50]+'...'
        else:
            print_output = output[0]
        tool_responses.append(f"{print_output}")
    for i in tool_responses:
        utils.log(line=i,level="INFO")
    return tool_calls

def save_workflow(name:str):
    msg = utils.normalize_history(history.history)
    msg[0] = {**msg[0], "content": utils.WORKFLOW_PROMPT}
    msg.append({"role":"user","content":f"Save the task you just did(i.e {name}) as a workflow for future reference."})
    workflow_tools = [
        {
            "type":"function",
            "name":"save_workflow",
            "description":"saves workflow.",
            "parameters":{
                    "type":"object",
                    "properties":{
                        "name":{"type":"string","description":"Name of the workflow"},
                        "description":{"type":"string","description":"Clear and concise explanation that tells what invoke it and what it does and when it is required."},
                        "workflow":{"type":"string","description":"Workflow text to be saved, markdown block."}
                    },
                    "required":["name","description","workflow"]
                },
        },
        {
            "type":"function",
            "name":"read_workflow",
            "description":"reads workflow.",
            "parameters":{
                    "type":"object",
                    "properties":{
                        "name":{"type":"string","description":"Name of the workflow to read."}
                    },
                    "required":["name"]
                },
        }
    ]
    read=False
    while True:
        response = config.client.responses.create(
            model=config.model,
            input=msg,
            tools=workflow_tools,
        )
        record_response_usage(response)
        tool_dict = {}
        for item in response.output:
            item_data = item.model_dump(exclude_none=True)
            if item_data.get("type") in ("message", "reasoning"):
                msg.extend(utils.normalize_history([item_data]))
            elif item_data.get("type") == "function_call":
                call_id = item_data["call_id"]
                call = {
                    "type": "function_call",
                    "call_id": call_id,
                    "name": item_data["name"],
                    "arguments": item_data.get("arguments", "{}"),
                }
                msg.append(call)
                tool_dict[call_id] = {
                    "id": call_id,
                    "name": call["name"],
                    "arguments_str": call["arguments"],
                }

        if not tool_dict:
            return response.output_text.strip()

        tool_dict = load_args(tool_dict)
        if tool_dict.get("error"):
            for call_id, call in tool_dict["calls"].items():
                if isinstance(call, dict) and call.get("id"):
                    msg.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": [{"type": "input_text", "text": tool_dict["error"]}],
                    })
            continue

        output = ""
        for call_id, call in tool_dict.items():
            args = call["args"]
            if call["name"] == "save_workflow":
                workflow_name = args["name"]
                workflow = args["workflow"]
                desc = args["description"]
                try:
                    with open(r".\workflows\index.json",'r',encoding='utf-8') as f:
                        index_data = json.load(f)
                except FileNotFoundError:
                    index_data = {}

                if workflow_name in index_data and not read:
                    result = f"Workflow already exists: {workflow_name}. Please read it before overwriting."
                    utils.log(f"workflow already exists: {workflow_name}",level="DEBUG")
                else:
                    index_data[workflow_name] = desc
                    with open(r".\workflows\index.json",'w',encoding='utf-8') as f:
                        json.dump(index_data,f,indent=4)
                    with open(fr".\workflows\{workflow_name}.md",'w',encoding='utf-8') as f:
                        f.write(workflow)
                    output = f"Name: {workflow_name}; Desc: {desc[:47]+'...' if len(desc)>50 else desc}"
                    result = output
                    msg.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": [{"type": "input_text", "text": result}],
                    })
                    return output.strip()
            elif call["name"] == "read_workflow":
                workflow_name = args["name"]
                try:
                    with open(rf'.\workflows\{workflow_name}.md','r',encoding='utf-8') as f:
                        result = f.read()
                    read = True
                    console.print(f"Reading Workflow: {workflow_name}",style=warn_color)
                except FileNotFoundError:
                    result = f"Workflow not found: {workflow_name}"
                    utils.log(line=result,level="ERROR")
            else:
                result = f"Invalid workflow tool name: {call['name']}"
                utils.log(line=result,level="WARN")
            msg.append({
                "type": "function_call_output",
                "call_id": call_id,
                "output": [{"type": "input_text", "text": result}],
            })

def transcribe(audio_path: str) -> dict:
    global _transcription_model

    def error_result(message: str) -> dict:
        utils.log(line=f"Local speech transcription failed: {message}", level="ERROR")
        return {"status": "error", "msg": message}

    if not isinstance(audio_path, str) or not audio_path.strip():
        return error_result("audio_path must be a non-empty path string.")

    path = os.path.abspath(os.path.expanduser(audio_path))
    if not os.path.isfile(path):
        return error_result(f"Audio file not found: {path}")

    try:
        with _transcription_lock:
            if _transcription_model is None:
                from faster_whisper import WhisperModel

                _transcription_model = WhisperModel(
                    "medium.en",
                    device="cpu",
                    compute_type="int8",
                )

            segments, _ = _transcription_model.transcribe(
                path,
                language="en",
                beam_size=5,
                vad_filter=True,
            )
            transcript = "".join(segment.text for segment in segments).strip()

        return {"status": "success", "msg": transcript}
    except Exception as err:
        return error_result(f"{type(err).__name__}: {err}")

def _get_content(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    else:
        output=""
        for item in content:
            if isinstance(item, str):
                output += "\n" + item
            elif isinstance(item, dict) and item.get("type") in ("text", "input_text", "output_text"):
                output += "\n" + item.get("text", "")
            elif isinstance(item, dict) and item.get("type") in ("image_url", "input_image"):
                output+= "\nAttached Image"
        return output.strip()

def load_history_text():
    text= ""
    for msg in history.history:
        if msg.get("type") == "function_call":
            text += f"Infinity: [Executing:] {msg.get('name', '?')}({msg.get('arguments', '')})\n"
        elif msg.get("type") == "function_call_output":
            text += f"Tool output: {_get_content(msg.get('output'))}\n"
        elif msg.get("role", "").lower()=="user":
            if msg.get("content"):
                text+= f"\nYou: {_get_content(msg['content'])}\n"
        elif msg.get("role", "").lower()=="assistant":
            if msg.get("content"):
                text+= f"Infinity: {_get_content(msg['content'])}\n"
            if msg.get("tool_calls"):
                text += "Infinity: "
                for i in msg["tool_calls"]:
                    text+= f"[Executing:] {i["function"]["name"]}({i["function"]["arguments"]})\n"
    return text.strip()

msg=""
help_text = ("""
# 🛠️ Command Help Menu

* **`/help`** — Display this menu.
* **`/image <path>`** — Attach image by full path (eg `/image C:/image path.png/`).
* **`/remove_imgs`** — Removed all attached images.
* **`/clear_imgs`** — Remove all images from context history.
* **`/clear`** — Truncate current conversation history.
* **`/update`** — Reload configuration and refresh memory settings.
* **`/tokens`** — Print token usage statistics.
* **`/memory`** — View active model memory.
* **`/general_tools`** — Reset back to general tools set.
* **`/tools`** — Print currently active tool set.
* **`/del`** — Delete the current context, without saving to memory.
* **`/save_workflow <task>`** — Save a completed task a workflow.
* **`/exit`** or **`/bye`** — Exit the application.
""")


#The CUI
if __name__=="__main__":
    while True:
        try:
            #console.print()
            if history.user_turn:
                console.print("[USER:]",style=user_color)
                prompt = input()
                if not prompt.strip():
                    console.print("Empty Message detected!",style=warn_color)
                    continue
                command = prompt.strip().lower()
                command_output = run_command(command)
                if command_output:
                    console.print(command_output,style=warn_color)
                    utils.save_history(history.history)
                    continue
                #prompt = prompt + f"\nTimestamp: {utils.get_datetime()}"
                if not msg:
                    msg = prompt
                else:
                    msg.append({"type":"text","text":prompt})
                history.history.append({"role":"user","content":msg})
                msg=""
                console.print()

                utils.save_history(history.history)

                console.print("[Infinity:]",style=assistant_color)

            with Live(console=console,auto_refresh=False,vertical_overflow="ellipsis",transient=False) as live:
                response = generate()
                history.start_timer(live,text="Processing",color="yellow")
                p_timer=True;t_timer=False
                for chunk in response:
                    if p_timer:
                        history.stop_timer(live);p_timer=False
                    if chunk["thinking"] and not t_timer:
                        history.start_timer(live,text="Thinking",color=thinking_color)
                        t_timer=True
                    elif not chunk["thinking"] and t_timer:
                        history.stop_timer(live)
                        t_timer=False
                    if chunk["content"]:
                        live.update(Markdown(chunk["content"]),refresh=True)
                    
            tool_dict = chunk["tools"]

            if tool_dict:
                if tool_dict.get("error"):
                    history.user_turn = False
                    console.print(tool_dict["error"],style=error_color)
                else:
                    history.user_turn = False
                    tool_response = execute_tools(tool_dict)
                    for i in tool_response:
                        console.print(i,style=tool_color)
            else:
                history.user_turn = True

            utils.save_history(history.history)
        except KeyboardInterrupt:
            history.user_turn = True
            utils.save_history(history.history)
            continue
        #except Exception as e:
            #utils.log(e,level="FATAL")
            #history.user_turn = True
            #console.print(f"An Error occured: \n{e}",style=error_color,markup=False)
            #continue