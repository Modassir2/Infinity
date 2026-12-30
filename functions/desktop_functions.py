import utils
from classes import config

import base64
import time
import re

import pyautogui
import mss
import win32gui
import win32con
import cv2
import numpy as np
from langchain_community.retrievers import BM25Retriever
from langchain_core.documents import Document


w = config.res_x
h = config.res_y
mon =  config.mon
desktop_tools_instructions = """Work Flow:
1. Analyze the task completely.
2. Generate a detailed step-by-step plan marked as "Step 1:", "Step 2:", etc.
3. Present this plan to the user before proceeding.

## EXECUTION ORDER:
Step Generation → User Confirmation → Execute Step 1 → Verify & Report → Execute Step 2 → ... Continue until complete

## EXECUTION PHASE (ONLY AFTER STEP CONFIRMATION):
After the user acknowledges the plan:
1. Execute each step in strict order
2. At each step, search for relevant keyboard shortcuts using search_shortcut tool
3. Use the appropriate tool (left_click, type_text, press_keyboard_buttons, scroll, etc.) to perform the action
4. Verify completion by taking a screenshot and analyzing the result
5. Acknowledge the result and move to the next step

## PRIORITY RULES:
-. NEVER execute actions before generating and confirming steps with the user
-. Acknowledge your actions after each step and confirm status to the user before moving forward
-. Follow the workflow order strictly - no deviations
-. Ask the user for clarification if any task details are vague
-. Improvise or edit steps if circumstances require it (but inform the user)
-. Do not submit forms, emails, payments, bookings - only fill in details and ask user to continue
-. The `type_text` tool automatically brings the textbox to focus, no need to click first"""

#================HELPER FUNCTIONS================
def get_screenshot(mon:int=mon):
    with mss.MSS() as screen:
        screen.shot(output="monitor-2.png", mon=utils.mss_monitor_index_for_windows_number(mon))
    with open('monitor-2.png','rb') as img:
        base64img=base64.b64encode(img.read()).decode('utf-8')
    return f"data:image/png;base64,{base64img}"

def annonated_cursor(coords:list[int,int],image_url:str=None):
    if not image_url:
        image_url = get_screenshot()
    image_b64=image_url[22::]
    x,y=map(int,coords)
    #Decode base64 string to OpenCV image
    img_data = base64.b64decode(image_b64)
    nparr = np.frombuffer(img_data, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    #Crosshair parameters
    color = (0, 0, 255) #Future Moda dont forget -> (BGR not RGB)
    thickness = 2
    size = 12
    #Draw horizontal and vertical lines (+)
    cv2.line(img, (x - size, y), (x + size, y), color, thickness)
    cv2.line(img, (x, y - size), (x, y + size), color, thickness)
    # 4. Re-encode image back to base64
    _, buffer = cv2.imencode('.png', img)
    base64img = base64.b64encode(buffer).decode('utf-8')
    return f"data:image/png;base64,{base64img}"

def _get_open_apps_raw():
    windows = []
    def callback(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title:
                windows.append((title, hwnd))
        return True
    win32gui.EnumWindows(callback, None)
    return windows

def focus_window(app_name):
    current_hwnd = win32gui.GetForegroundWindow() 
    windows = _get_open_apps_raw()
    name_lower = app_name.lower()
    for title, hwnd in windows:
        if name_lower in title.lower():
            if hwnd == current_hwnd:
                return True
            win32gui.SetForegroundWindow(hwnd)
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            return True
    return False

def load_BM25Retriever(index_path:str,n:int=4):
    with open(index_path, "r", encoding="utf-8") as f:
        raw_lines = f.readlines()
    saved_lines = [line for line in raw_lines if line.strip()]
    #print(saved_lines)
    clean_chunks = [Document(page_content=line) for line in saved_lines]

    def advanced_alphanumeric_tokenizer(text: str):
        return re.findall(r'\b\w+\b', text.lower())

    bm25_search_engine = BM25Retriever.from_documents(
        documents=clean_chunks, 
        k=n,
        preprocess_func=advanced_alphanumeric_tokenizer
    )

    return bm25_search_engine

def generate_feedback(action: str,img_b64: str):
    sys_prompt = """Given the screenshot and reasoning, generate a valid feedback if the action was completed successfuly or failed. If action is failed, explain the reason of failure.
    The red cross is the coordinates where the user clicked at to complete the action. If the click was at wrong coordinates then tell the user to correct the coordinates. (for eg. You clicked at wroing coordinates / You clicked on file explorer icon mistakenly etc).
    If the action is compeleted successfuly then validate the action (for eg. You successfully opened xyz app.), no explanations required."""
    messages = [
        {"role":"system","content":sys_prompt},
        {"role":"user","content":[{"type":"input_text","text":f"Action: {action}"},{"type":"input_image","image_url":img_b64}]}
    ]
    response = config.client.responses.create(
        model=config.model,
        input=messages,
    )
    return response.output_text

#===============FUNCTIONS FOR MODEL=================
def l_click(coordinates:list,reason:str,wait:int=3):
    try:
        x,y=coordinates
    except ValueError as e:
        return {"role":"tool","name":"left_click","content":[{'type': 'input_text', 'text': f'Invalid argument passed: {e}'}]}
    x_pixel=int((x/1000)*w)
    y_pixel=int((y/1000)*h)
    try:
        pyautogui.click(x_pixel, y_pixel)
    except pyautogui.FailSafeException:
        return {
        "role":"tool",
        "name":"left_click",
        "content":[{'type': 'input_text', 'text': f'fail-safe triggered from mouse moving to a corner of the screen/ invalid coordiantes.'}]
    }
    time.sleep(max(wait,2))
    utils.log(f"l_click: {x},{y} -> {x_pixel},{y_pixel}")
    return {
        "role":"tool",
        "name":"left_click",
        "content":[{'type': 'input_text', 'text': f'Clicked at [{x},{y}]. The endpoint only accepts text tool outputs, so no screenshot is attached.'}]
    }

def r_click(coordinates:list,reason:str,wait:int=3):
    try:
        x,y=coordinates
    except ValueError as e:
        return {"role":"tool",
                "name":"right_click",
                "content":[{'type': 'input_text', 'text': f'Invalid argument passed: {e}'}]
            }
    x_pixel=int((x/1000)*w)
    y_pixel=int((y/1000)*h)
    try:
        pyautogui.rightClick(x_pixel, y_pixel)
    except pyautogui.FailSafeException:
        return {
        "role":"tool",
        "name":"right_click",
        "content":[{'type': 'input_text', 'text': f'fail-safe triggered from mouse moving to a corner of the screen/ invalid coordiantes.'}]
    }
    time.sleep(max(wait,2))
    utils.log(f"r_click: {x},{y} -> {x_pixel},{y_pixel}")
    return {
        "role":"tool",
        "name":"right_click",
        "content":[{'type': 'input_text', 'text': f'Right-clicked at [{x},{y}]. The endpoint only accepts text tool outputs, so no screenshot is attached.'}]
    }

def view_screen():
    return {
        "role":"tool",
        "name":"view_screen",
        "content":[{'type': 'input_text', 'text': 'Screen images cannot be returned by this endpoint because function-call outputs only accept text.'}]
    }

def type_text(text:str,reason:str,textbox_coordinates:list=None,press_enter:bool=True,wait:int=2):
    if textbox_coordinates:
        x,y=textbox_coordinates
        x_pixel=int((x/1000)*w)
        y_pixel=int((y/1000)*h)
        pyautogui.click(x_pixel,y_pixel)
        time.sleep(0.5)
        #pyautogui.moveTo(0,0)
    pyautogui.typewrite(text)
    time.sleep(1)
    if press_enter:
        pyautogui.hotkey(['enter'])
    time.sleep(max(wait,2))
    return {
        "role":"tool",
        "name":"type_text",
        "content":[{'type': 'input_text', 'text': f"Typed: {(text if len(text) <= 1001 else text[:1000] + '...')}. The endpoint only accepts text tool outputs, so no screenshot is attached."}]
    }

def press_keyboard_buttons(shortcut:list,app_name:str,reason:str,wait:int=2):
    if not isinstance(shortcut, list) or not all(isinstance(key, str) for key in shortcut):
        return {'role':'tool','name':'press_keyboard_buttons','content':[{'type': 'input_text', 'text': 'Invalid shortcut: shortcut must be a list of strings.'}]}
    if app_name.lower()=='none':
        app_name=None
    if app_name:
        status=focus_window(app_name)
        if status==False:
            return {'role':'tool','name':'press_keyboard_buttons',"content":[{'type': 'input_text', 'text': f'App not found: {app_name}.List of Open Apps:\n{_get_open_apps_raw()}'}]}
    key_str=" + ".join(shortcut)
    try:
        pyautogui.hotkey(shortcut)
        utils.log(f"press_keyboard_buttons: {shortcut}")
        time.sleep(max(wait,2))
        return {
            "role":"tool",
            "name":"press_keyboard_buttons",
            "content":[{'type': 'input_text', 'text': f'Successfully executed: {key_str.strip()}. The endpoint only accepts text tool outputs, so no screenshot is attached.'}]
        }
    except ValueError as e:
        return {'role':'tool','name':'press_keyboard_buttons','content':[{'type': 'input_text', 'text': f'Invalid shortcut: {key_str}; {e}'}]}
    except pyautogui.FailSafeException as e:
        return {'role':'tool','name':'press_keyboard_buttons','content':[{'type': 'input_text', 'text': f'Fail Safe Exception: {e}'}]}
    
def scroll(coordinates:list,reason:str=None,amount:int=6,direction_down:bool=True,wait:int=2):
    x,y=coordinates
    pixel_x=int((x/1000)*w)
    pixel_y=int((y/1000)*h)
    amount*=50
    pyautogui.moveTo(pixel_x,pixel_y)
    if direction_down:
        pyautogui.scroll(-amount)
    else:
        pyautogui.scroll(amount)
    time.sleep(max(wait,2))
    return {
            "role":"tool",
            "name":"scroll",
            "content":[{'type': 'input_text', 'text': f"Successfully scrolled {amount} units {('down' if direction_down else 'up')} at ({x},{y}). The endpoint only accepts text tool outputs, so no screenshot is attached."}]
        }

def open_in_chrome(url:str,reason:str,wait:int=5):
    if url:
        config.browser.open(url)
    if wait:
        time.sleep(wait)
    return {
        "role":"tool",
        "name":"open_in_chrome",
        "content":[{'type': 'input_text', 'text': f'Successfully opened {url} in Chrome. The endpoint only accepts text tool outputs, so no screenshot is attached.'}]
    }

def search_shortcut(query:str,return_matches:int=4):
    bm25_search_engine = load_BM25Retriever(index_path=r'.\data\shortcuts.md',n=return_matches)
    matched_documents = bm25_search_engine.invoke(query)
    del bm25_search_engine

    response = "Matched Shortcuts:\n"
    for idx, doc in enumerate(matched_documents):
        response += f"[Match {idx + 1}]:\n"
        response += str(doc.page_content) + '\n'

    return {"role":"tool","name":"search_shortcut","content":[{'type': 'input_text', 'text': response}]}
    #return matched_documents

def wait(interval:int,reason:str):
    time.sleep(interval)
    return {
            "role":"tool",
            "name":"wait",
            "content":[{'type': 'input_text', 'text': f'Wait period of {interval}s is finished.'}]
        }

desktop_tool_map = {
    "view_screen": view_screen,
    "type_text": type_text,
    "press_keyboard_buttons": press_keyboard_buttons,
    "left_click": l_click,
    "right_click": r_click,
    "scroll": scroll,
    "open_in_chrome":open_in_chrome,
    "search_shortcut":search_shortcut,
    "wait": wait
}

if __name__=="__main__":
    import json
    time.sleep(3)
    #display_img(base64_image=img)
    a=search_shortcut(index=r'.\data\shortcuts.md',query="Open file explorer")
    #print(a)
    print(json.dumps(a,indent=4))
    print(a["content"][0]["text"])
    exit()