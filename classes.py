import utils

import threading
import time
import os
import webbrowser

from openai import  OpenAI
from rich.console import Console
from rich.live import Live
from rich.text import Text


console = Console()

#==================DEFAULTS====================
possible_paths = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]
chrome_path = next((path for path in possible_paths if os.path.exists(path)), None)
#print(chrome_path);exit()

class Config:
    def __init__(self):
        self.update_config()
    def update_config(self, provider_name=None, use_default=False):
        root_config = utils.load_config()
        config, active_provider = utils.resolve_provider_config(
            root_config,
            provider_name=provider_name,
            use_default=use_default,
        )
        base_url = config.get("base_url","https://api.openai.com/v1")
        n_retry = config.get("n_retry",3)
        if isinstance(n_retry, bool) or not isinstance(n_retry, int) or n_retry < 0:
            raise ValueError("'n_retry' must be a non-negative integer")
        max_agent_turns = config.get("max_agent_turns",20)
        if (
            isinstance(max_agent_turns, bool)
            or not isinstance(max_agent_turns, int)
            or max_agent_turns < 1
        ):
            raise ValueError("'max_agent_turns' must be a positive integer")
        request_timeout = config.get("request_timeout",120)
        if (
            isinstance(request_timeout, bool)
            or not isinstance(request_timeout, (int, float))
            or request_timeout <= 0
        ):
            raise ValueError("'request_timeout' must be a positive number of seconds")
        api_key = config.get("api_key")
        if not api_key:
            raise ValueError("'api_key' not provided in config.json")
        model = config.get("model_id")
        if not model:
            raise ValueError("'model_id' not provided in config.json")
        ctx_token = config.get("context_length",8192)
        buffer_token = int(config.get("buffer_token",2048))
        def_res = {'x':1920,'y':1080}
        res_x = int(config.get("screen_resolution",def_res)['x'])
        res_y = int(config.get("screen_resolution",def_res)['y'])
        mon = int(config.get("primary_monitor",1))
        image_n = int(config.get("keep_images",999))
        browser_path = config.get("chrome_path",chrome_path)
        if browser_path:
            webbrowser.register("chrome",None,webbrowser.BackgroundBrowser(browser_path))
            browser = webbrowser.get("chrome")
        else:
            browser = webbrowser
        client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            max_retries=n_retry,
            timeout=float(request_timeout),
        )
        old_client = getattr(self, "client", None)
        self.provider_profiles = root_config.get("provider_profiles", {})
        self.active_provider = active_provider or "default"
        self.url = base_url
        self.n_retry = n_retry
        self.max_agent_turns = max_agent_turns
        self.request_timeout = float(request_timeout)
        self.max_chrs = config.get("max_characters",10000)
        self.api_key = api_key
        self.client = client
        self.model = model
        self.ctx_token = ctx_token
        self.buffer_token = buffer_token
        self.res_x = res_x
        self.res_y = res_y
        self.mon = mon
        self.image_n = image_n
        self.browser = browser
        if old_client is not None:
            old_client.close()



class ToolSet:
    def __init__(self):
        self.tool_set = None
        self.tools = utils.global_tools
        self.tool_map = None



class History:
    def __init__(self):
        #Main items
        self.user_turn = True
        self.run_tool_turns = 0
        self.instructions=None
        self.session_id = "default"
        self.history = utils.load_history()
        self.optimize_history()
        utils.save_history(self.history)
        self.tokens = 0
        self.timer=False
    def update_sys_prompt(self):
        self.history[0]["content"] = [{
            "type": "input_text",
            "text": utils.SYSTEM_PROMPT.format(
                tool_set=tools.tool_set,
                instructions=self.instructions,
                system_memory=utils.read_memory(),
                dt=f"Current Date and Time: {utils.get_date()}",
                scratchpad_notes=utils.read_scratchpad_notes()
            ),
        }]
    def update(self, total_tokens: int):
        self.tokens = total_tokens
    def print_tokens(self,console:Console):
        ctx_token=config.ctx_token
        console.print(f"Token count: {self.tokens}/{ctx_token}; {(self.tokens/ctx_token)*100:.2f}%", style="yellow")
    def return_tokens(self):
            ctx_token=config.ctx_token
            return f"Token count: {self.tokens}/{ctx_token}; {(self.tokens/ctx_token)*100:.2f}%"
    def optimize_history(self):
        #===========IMAGE===================
        h = self.history
        n = config.image_n
        #counting imgs in tools only
        img_index_list=[]
        for i in range(len(h)):
            if h[i].get("type") == "function_call_output" and type(h[i].get("output"))==list:
                msg=h[i]['output']
                for j in msg:
                    if isinstance(j, dict) and (j.get('type') == "input_image" or j.get('image_url')):
                        img_index_list.append(i)
        if len(img_index_list)>n:
            x=len(img_index_list)-n
            for i in range(x):
                msg=h[img_index_list[i]]['output']
                for j in range(len(msg)):
                    if isinstance(msg[j], dict) and (msg[j].get('type') == "input_image" or msg[j].get('image_url')):
                        msg[j]={"type":"input_text","text":"Attached Image/Screenshot has been removed to save token space and processing time."}
                        break
        #=============REASONING=============
        c=0;N=5 #N= Leave last n reasoning contents
        for msg in self.history:
            if msg.get("type") == "reasoning" or (
                msg.get("role")=="assistant" and (msg.get("reasoning_content",False) or msg.get("reasoning",False))
            ):
                c+=1
        idx=0
        while c>N:
            msg= self.history[idx]
            if msg.get("type") == "reasoning":
                self.history.pop(idx)
                c-=1
                continue
            if msg.get("role")=="assistant" and (msg.get("reasoning_content",False) or msg.get("reasoning",False)):
                msg.pop("reasoning_content",None);msg.pop("reasoning",None)
                c-=1
            idx+=1
        #=============LOOP CHECKING=========
        assistant_msgs=[]
        for i in self.history:
            if i.get("role")=="assistant":
                assistant_msgs.append(i)
        if len(assistant_msgs)>=3:
            a,b,c=assistant_msgs[-3:]
            if a==b==c:
                self.history.append({"type":"message","role":"user","content":[{"type":"input_text","text":"You are stuck in a loop, you have been looping for the last 3 turns."}]})
    def start_timer(self,live:Live,text:str,color:str="cyan"):
        #if not self.timer:
        def run_timer():
            start_timer = time.time()
            while self.timer:
                elapsed = time.time() - start_timer
                text2=Text(f"{text}... {elapsed:.1f}s",style=color)
                live.update(text2,refresh=True)
                time.sleep(0.01)
        timer_thread = threading.Thread(target=run_timer,daemon=True)
        self.timer = True
        timer_thread.start()
    def stop_timer(self,live:Live):
        #if self.timer:
        self.timer = False
        time.sleep(0.1)
        #console.file.write("\r\x1b[K")
        live.update("",refresh=True)

config = Config()
tools = ToolSet()
history = History()

if __name__ == "__main__":
    from rich.console import Console
    console = Console()
    console.print("abcedefghijklmnopqrstuvwxyz"*2)
    #console.print(f"",end=f"{' ':<54}")
    console.file.write("\r\x1b[K")
    console.print("Hello")

    #history.optimize_history()
    #import json
    #print(json.dumps(history.history[:7],indent=4))
    config.browser.open("youtube.com")