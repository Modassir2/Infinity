import utils
from classes import tools,config,history

import json
import os
import base64
import time
import threading
import subprocess
from urllib.parse import quote

from rich.console import Console
console = Console()
from rich.live import Live
from rich.markdown import Markdown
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
with open(r'.\\global_tools.json',encoding='utf-8') as f:
    global_tools=json.load(f)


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
        "type": "function_call_output", "output":[{'type': 'input_text', 'text': f"User's screenshot at {utils.get_datetime()}"}, {'type': 'input_text', 'text': '[Image output omitted; function-call outputs support text only.]'}]
    }

def update_system_memory(memory:str):
    try:
        utils.write_memory(memory)
        return {
            "type": "function_call_output", "output":[{'type': 'input_text', 'text': 'Succesfully Written Memory!'}]
        }
    except Exception as e:
        return {
            "type": "function_call_output", "output":[{'type': 'input_text', 'text': f'An error occured: {e}'}]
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
            "type": "function_call_output", "output": [{'type': 'input_text', 'text': 'Gmail has been drafted successfully. Ask the user to check themselves to make sure and only send when user affirms. Do not send without user confirmation.'}]
        }
    else:
        return {"type": "function_call_output", "output": [{'type': 'input_text', 'text': 'Failed to open the browser to draft Gmail.'}]}

def get_tools(tool_set:str):
    tool_set=tool_set.lower()
    try:
        t = utils.load_schema(name=tool_set) + global_tools
        t_map = tool_set_map[tool_set]["tool_map"] | global_tool_map
    except (FileNotFoundError,KeyError) as e:
        utils.log(line=f"main.py, line 101; error-> {e}")
        return {
            "type": "function_call_output", "output":[{'type': 'input_text', 'text': f'Invalid Tool Set Name: {tool_set}'}]
        }
    tools.tool_set=tool_set
    tools.tool_map=t_map
    tools.tools=t
    history.instructions=tool_set_map[tool_set].get("instructions",None)
    return {
        "type": "function_call_output", "output": [{'type': 'input_text', 'text': f'Switched tools to {tool_set}'}]
    }

def check_model_endpoint():
    try:
        models = config.client.models.list(timeout=10)
    except Exception as error:
        utils.log(
            f"Model endpoint check failed: {type(error).__name__}: {error}",
            level="WARN",
        )
        return f"Model endpoint check failed ({type(error).__name__}): {error}"
    model_ids = [model.id for model in models.data]
    if config.model in model_ids:
        return (
            f"Endpoint reachable; provider '{config.active_provider}' and configured "
            f"model '{config.model}' are available."
        )
    if model_ids:
        return (
            f"Endpoint reachable via provider '{config.active_provider}', but configured "
            f"model '{config.model}' was not listed. "
            f"Available models: {', '.join(model_ids)}"
        )
    return "Endpoint reachable, but the server returned no model IDs."

def clear_context(message:str):
    history.history=[history.history[0]]
    history.history.extend(
        [
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "Continue with the task as per the previous agent (if no tasks / all tasks completed then inform me so)."}]
            },
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": f"Previous Agent: \n{message}"}],
            }
        ]
    )
    return {
        "type": "function_call_output", "output": [{'type': 'input_text', 'text': 'Cleard context!'}]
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
    reasoning = ""
    history.update_sys_prompt()
    history.optimize_history()
    
    if history.tokens >= (config.ctx_token-config.buffer_token):
        history.history.append(
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": f"Critical Warning! Token Limit is near {history.tokens}/{config.ctx_token}({history.tokens/config.ctx_token*100}%). `clear_context` as soon as possible\n{utils.CLEAR_CONTEXT_PROMPT}"}]
            }
        )
    utils.save_history(history.history)
    utils.log(
        "Responses API input structure: "
        + json.dumps([
            {
                "index": index,
                "type": item.get("type"),
                "role": item.get("role"),
                "keys": sorted(item.keys()),
                "content": [
                    {"type": part.get("type"), "keys": sorted(part.keys())}
                    if isinstance(part, dict) else type(part).__name__
                    for part in item.get("content", [])
                ] if isinstance(item.get("content"), list) else type(item.get("content")).__name__,
                "output": [
                    {"type": part.get("type"), "keys": sorted(part.keys())}
                    if isinstance(part, dict) else type(part).__name__
                    for part in item.get("output", [])
                ] if isinstance(item.get("output"), list) else type(item.get("output")).__name__,
            }
            for index, item in enumerate(history.history)
        ], ensure_ascii=False),
        level="DEBUG",
    )
    utils.log("Calling responses.create.", level="DEBUG")
    utils.save_history(history.history)
    response = config.client.responses.create(
        input=history.history,
        model=config.model,
        stream=True,
        tools=tools.tools,
    )
    utils.log("responses.create returned a stream.", level="DEBUG")
    for event in response:
        event_type = getattr(event, "type", "")
        is_thinking = False
        tool_call = False
        preview_id = None

        if event_type == "response.output_text.delta":
            output += event.delta
        elif event_type in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
            is_thinking = True
            reasoning = (reasoning + event.delta)[-600:]
        elif event_type == "response.output_item.added":
            item = event.item
            if getattr(item, "type", None) == "function_call":
                pending_calls[item.id] = {
                    "id": item.call_id,
                    "name": item.name,
                    "arguments_str": getattr(item, "arguments", "") or "",
                }
                tool_call = True
                preview_id = item.id
        elif event_type == "response.function_call_arguments.delta":
            pending_calls.setdefault(event.item_id, {
                "id": "",
                "name": "",
                "arguments_str": "",
            })["arguments_str"] += event.delta
            preview_id = event.item_id
            tool_call = True
        elif event_type == "response.output_item.done":
            item = event.item
            item_data = item.model_dump(exclude_none=True)
            item_type = item_data.get("type")
            if item_type == "function_call":
                response_items[event.output_index] = item_data
                tool_call = True
            elif item_type == "message":
                text = "".join(
                    part.get("text", "")
                    for part in item_data.get("content", [])
                    if part.get("type") == "output_text"
                )
                response_items[event.output_index] = item_data
                if not output:
                    output = text
            elif item_type == "reasoning":
                response_items[event.output_index] = item_data
        elif event_type in ("response.completed", "response.incomplete"):
            record_response_usage(event.response)

        yield {
            "content": output,
            "thinking": is_thinking,
            "tool_call": tool_call,
            "tools": None,
            "reasoning": reasoning if is_thinking else "",
            "tool_preview": (
                (preview_id, pending_calls[preview_id]["name"], pending_calls[preview_id]["arguments_str"][:200])
                if preview_id else None
            ),
        }

    if output and not any(item.get("role") == "assistant" for item in response_items.values()):
        response_items[-1] = {
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": output}],
        }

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

    utils.save_history(history.history)

    if tool_dict:
        if history.run_tool_turns >= config.max_agent_turns:
            limit_message = (
                f"Stopped after {config.max_agent_turns} tool-call rounds. "
                "Send another message if you want to continue."
            )
            for call_id in tool_dict:
                history.history.append({
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": [{"type": "input_text", "text": limit_message}],
                })
            history.history.append({
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": limit_message}],
            })
            history.user_turn = True
            utils.save_history(history.history)
            yield {
                "content": limit_message,
                "thinking": None,
                "tool_call": False,
                "tools": None,
            }
        else:
            history.run_tool_turns += 1
            tool_dict = load_args(tool_dict)
            if tool_dict.get("error"):
                history.user_turn = False
                yield {
                    "content": output,
                    "thinking": None,
                    "tool_call": True,
                    "tools": tool_dict,
                }
                for call_id, call in tool_dict["calls"].items():
                    if isinstance(call, dict) and call.get("id"):
                        history.history.append({
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": [{"type": "input_text", "text": tool_dict["error"]}],
                        })
                utils.save_history(history.history)
            else:
                history.user_turn = False
                yield {
                    "content": output,
                    "thinking": None,
                    "tool_call": True,
                    "tools": tool_dict,
                }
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
    command = command.strip()
    command_head, _, command_arg = command.partition(" ")
    command_name = command_head.lower()
    if not command_name.startswith("/"):
        return False
    if command_name == '/exit' or command_name == '/bye':
        exit()
    elif command_name == "/image":
        path = command_arg.strip()
        if path.startswith('"') and path.endswith('"'):
            path = path[1:-1]
        if not os.path.isfile(path):
            return "Invalid Path"
        base64url=utils.get_base64_url(path)
        if not msg:
            msg = [{"type": "input_image", "image_url": base64url}]
        else:
            msg.append({"type": "input_image", "image_url": base64url})
        feedback= f"Image Attached: {path}"
    elif command_name == '/remove_imgs':
        msg = ""
        feedback= "Removed Attached Images"
    elif command_name == '/clear_imgs':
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
    elif command_name == '/clear':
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
                    {"type":"message","role":"system","content":[{"type":"input_text","text":f"You are a expert token truncation system model. Output only a message summarizing the given chat. {utils.CLEAR_CONTEXT_PROMPT}"}]},
                    {"type":"message","role":"user","content":[{"type":"input_text","text":f"Truncate the following chat:\n{chat_logs}"}]},
                ],
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            record_response_usage(response)
            output = response.output_text
            history.history = [
                {"type": "message", "role": "system", "content": [{"type": "input_text", "text": utils.SYSTEM_PROMPT}]},
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Truncate this conversation."}]},
                {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": output}],
                },
            ]
            utils.save_history(history.history)
            feedback= history.return_tokens()
    elif command_name == '/update':
        config.update_config()
        feedback= "Updated Config!"
    elif command_name == '/tokens':
        feedback= history.return_tokens()
    elif command_name == '/memory':
        feedback= f"**Model Memory:**\n{utils.read_memory()}"
    elif command_name == '/general_tools':
        if tools.tool_set == "general_tools":
            feedback= "General tools are already active!"
        get_tools("general_tools.json")
        feedback= "Switched back General tools"
    elif command_name == '/tools':
        feedback= f"Current Tool Set: {tools.tool_set}"
    elif command_name == '/health':
        feedback = check_model_endpoint()
    elif command_name == '/providers':
        providers = ["default"] + sorted(config.provider_profiles)
        feedback = (
            f"Active provider: {config.active_provider}\n"
            f"Available providers: {', '.join(providers)}"
        )
    elif command_name == '/provider':
        provider_name = command_arg.strip()
        if not provider_name:
            feedback = "Usage: /provider <name|default>"
        else:
            use_default = provider_name.lower() == "default"
            config.update_config(
                provider_name=None if use_default else provider_name,
                use_default=use_default,
            )
            feedback = f"Switched to provider '{config.active_provider}' ({config.model})."
    elif command_name == '/save_workflow':
        name = command_arg.strip()
        workflow = save_workflow(name=name)
        feedback= f"Saved workflow -> {workflow}"
    elif command_name == '/help':
        feedback= help_text
    elif command_name == '/del':
        history.history = [{"type":"message","role":"system","content":[{"type":"input_text","text":utils.SYSTEM_PROMPT}]}]
        history.run_tool_turns = 0
        history.update_sys_prompt()
        utils.save_history(history.history)
        feedback= "History Context Erased"
    elif command_name.startswith('/'):
        feedback= f"Unknown Command: {command}"
    else:
        feedback= None

    if feedback:
        #history.history.append({"role":"user","content":command})
        #history.history.append({"role":"assistant","content":feedback})
        return feedback
    else:
        return False

def execute_tools(tool_dict:dict, permission_callback=None):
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
        if utils.tool_requires_approval(name):
            if permission_callback is None or not permission_callback(name, args):
                utils.log(f"User denied tool action: {name}", level="INFO")
                history.history.append({
                    "type": "function_call_output",
                    "call_id": tool_dict[id]["id"],
                    "output": [{"type": "input_text", "text": "User explicitly denied this tool action; it was not executed. Ask the user to accecpt permission."}],
                })
                utils.save_history(history.history)
                tool_responses.append(f"[Denied:] {name}")
                continue
        tool_status = "failed"
        try:
            run_lifecycle_hooks("before_tool", {
                "session_id": history.session_id,
                "tool_name": name,
                "arguments": args,
            })
            tool_response = tools.tool_map[name](**args) #Tool Execution is here............
            tool_status = "completed"
            tool_response["call_id"] = tool_dict[id]["id"]
        except Exception as e:
            utils.log(f"Tool {name} failed: {type(e).__name__}: {e}", level="ERROR")
            tool_response = {
                "type":"function_call_output",
                "call_id": tool_dict[id]["id"],
                "output":[{"type":"input_text","text":f"Tool execution failed ({type(e).__name__}): {e}"}]
            }
        #content = tool_response["content"]
        try:
            run_lifecycle_hooks("after_tool", {
                "session_id": history.session_id,
                "tool_name": name,
                "arguments": args,
                "status": tool_status,
            })
        except Exception as e:
            utils.log(f"After-tool hook failed for {name}: {type(e).__name__}: {e}", level="ERROR")
            hook_error = f"After-tool hook failed ({type(e).__name__}): {e}"
            #content = content + [hook_error] if isinstance(content, list) else [{"type": "input_text", "text": str(content)},hook_error,]
            if type(tool_response["output"]) == list:
                tool_response["output"].append({"type": "input_text","text": hook_error})
            elif type(tool_response["output"]) == str:
                tool_response["output"]+= '\n' + hook_error
            else:
                tool_response["output"] = [{"type": "input_text", "text": hook_error}]

        history.history.append(tool_response) # Tool Response Appended Here............

        #history.history.append({
        #    "type": "function_call_output",
        #    "call_id": tool_dict[id]["id"],
        #    "output": content,
        #})
        utils.save_history(history.history)

        #printing tool response...lwk, nothing important
        content = tool_response["output"]
        if type(content) == list:
            output = ''
            for i in content:
                if isinstance(i, dict) and i.get("text"):
                    output += f"{i.get('text')}\n"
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

def confirm_tool_action(name: str, args: dict):
    preview = json.dumps(args, ensure_ascii=False)
    if len(preview) > 1200:
        preview = preview[:1197] + "..."
    console.print(f"[Permission required] {name}: {preview}", style=warn_color)
    return input("Allow this action? [y/N] ").strip().lower() in ("y", "yes")

def save_workflow(name:str):
    msg = [item.copy() for item in history.history]
    msg[0] = {**msg[0], "content": [{"type": "input_text", "text": utils.WORKFLOW_PROMPT}]}
    msg.append({"type":"message","role":"user","content":[{"type":"input_text","text":f"Save the task you just did(i.e {name}) as a workflow for future reference."}]})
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
                msg.append(item_data)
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


HOOK_EVENTS = frozenset({"before_run", "after_run", "before_tool", "after_tool"})
def run_lifecycle_hooks(event: str, payload: dict):
    if event not in HOOK_EVENTS:
        raise ValueError(f"Unsupported lifecycle hook event: {event}")
    configuration = utils.load_config()
    hooks = configuration.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("Configuration 'hooks' must be an object.")
    commands = hooks.get(event, [])
    if not isinstance(commands, list):
        raise ValueError(f"Hook list for {event} must be an array.")

    for index, command in enumerate(commands):
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(argument, str) or not argument for argument in command)
        ):
            raise ValueError(
                f"Hook {event}[{index}] must be a non-empty array of command arguments."
            )
        result = subprocess.run(
            command,
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "no output"
            raise RuntimeError(
                f"Hook {event}[{index}] exited with status {result.returncode}: {detail}"
            )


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
    for msg in history.history[1:]:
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
* **`/health`** — Check endpoint connectivity and configured model availability.
* **`/providers`** — List configured provider profiles.
* **`/provider <name|default>`** — Switch provider/model configuration.
* **`/del`** — Delete the current context, without saving to memory.
* **`/save_workflow <task>`** — Save a completed task a workflow.
* **`/exit`** or **`/bye`** — Exit the application.
""")


#The CUI
if __name__=="__main__":
    active_run_payload = None
    previous_chat = load_history_text()
    if previous_chat:
        console.print(previous_chat, markup=False)
        console.print()
    while True:
        try:
            #console.print()
            if history.user_turn:
                console.print("[USER:]",style=user_color)
                prompt = input()
                if not prompt.strip():
                    console.print("Empty Message detected!",style=warn_color)
                    continue
                active_run_payload = {"session_id": history.session_id, "prompt": prompt}
                run_lifecycle_hooks("before_run", active_run_payload)
                command = prompt.strip()
                command_output = run_command(command)
                if command_output:
                    console.print(command_output,style=warn_color)
                    utils.save_history(history.history)
                    payload = active_run_payload
                    active_run_payload = None
                    run_lifecycle_hooks("after_run", payload)
                    continue
                #prompt = prompt + f"\nTimestamp: {utils.get_datetime()}"
                if not msg:
                    msg = []
                msg.append({"type": "input_text", "text": prompt})
                history.history.append({"type":"message","role":"user","content":msg})
                history.run_tool_turns = 0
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
                    tool_response = execute_tools(tool_dict, permission_callback=confirm_tool_action)
                    for i in tool_response:
                        console.print(i,style=tool_color)
            else:
                history.user_turn = True

            utils.save_history(history.history)
            if history.user_turn and active_run_payload:
                payload = active_run_payload
                active_run_payload = None
                run_lifecycle_hooks("after_run", payload)
        except KeyboardInterrupt:
            history.user_turn = True
            utils.save_history(history.history)
            if active_run_payload:
                payload = active_run_payload
                active_run_payload = None
                run_lifecycle_hooks("after_run", payload)
            continue
        except Exception as e:
            utils.log(e,level="FATAL")
            history.user_turn = True
            console.print(f"An Error occured: \n{e}",style=error_color,markup=False)
            if active_run_payload:
                payload = active_run_payload
                active_run_payload = None
                try:
                    run_lifecycle_hooks("after_run", payload)
                except Exception as hook_error:
                    console.print(
                        f"After-run hook failed: {hook_error}",
                        style=error_color,
                        markup=False,
                    )
            continue