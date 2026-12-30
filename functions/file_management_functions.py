from classes import config

import json
import os
import csv
import shutil
from itertools import islice

from PIL import Image
from docx import Document as DocxDocument
import pymupdf

file_management_instructions = """**Use this tool set for filesystem housekeeping and targeted reading. For implementing, patching, searching, or debugging source code, switch to `coding_tools`.**

**START BY SETTING A `BASE_DIR` USING `set_base_dir` AND CHOOSING THE RIGHT READER FOR THE FILE TYPE.**

## Objective
- Create, read, inspect, list, rename, or delete files and directories inside the active base directory.
- Read only the exact information needed for the task, preferring the most specific reader for the file type over broad raw reads.
- Treat relative paths as trusted workspace paths and reject anything that attempts to escape the allowed directory.
- Prefer precise, minimal, and deterministic operations over broad scans, full-file rewrites, or destructive changes.

## Safe Operating Rules
- Validate every path and the purpose of the operation before reading, creating, writing, renaming, or deleting anything.
- Reject path traversal attempts (such as `..` or escapes outside the allowed directory) before execution.
- Never read, expose, or modify content outside the allowed workspace or provided file path.
- Always check whether a target exists before reading, renaming, deleting, or patching.
- Ensure parent directories exist before creating files or nested folders, and avoid overwriting user data unless clearly required.

## Reading Best Practices
- Read narrow ranges whenever possible using `start_line` and `end_line`.
- Search large text files for a keyword before reading the whole file, or use a targeted search followed by a narrow read when in doubt.
- Prefer a single relevant page for PDFs rather than extracting the full document.
- Use `max_results`, `max_matches`, `max_rows`, `max_lines`, or `max_paragraphs` to keep outputs bounded; each option has a hard maximum.
- To choose image files from a folder, use `search_dir` with `images_only`, `max_results`, and `result_order` (`first` or `last`), then pass each returned full path to `read_image`.
- If a file is binary or unsupported, return a clear explanation and suggest the appropriate tool.

## Output & Reliability Rules
- Keep outputs concise, relevant, and easy to reason over: clearly state the action, target path, relevant extracted content (preserving helpful structure like headings, tables, key-value pairs, code blocks, and line numbers), and final result.
- Truncate large outputs only after preserving the meaningful portion.
- Explicitly report edge cases such as empty files or no search matches instead of guessing.
- Surface the real error clearly when a tool fails instead of hiding the cause, and confirm the final path on success.

## Execution Pattern
1. Ensure `BASE_DIR` is set and identify the file type / appropriate tool.
2. Validate the target path and the specific purpose of the action.
3. Perform the minimal targeted operation (e.g., narrow line/page/row read or specific file/directory action).
4. Extract, summarize, or confirm the result clearly and briefly.
5. If a read is incomplete, perform one focused follow-up read rather than reading everything blindly.
"""

BASE_DIR = None
MAX_DIRECTORY_RESULTS = 100
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}
MAX_CSV_ROWS = 100
MAX_TEXT_LINES = 500
MAX_MATCHES = 100
MAX_DOCX_PARAGRAPHS = 100


def _bounded_limit(value: int, name: str, maximum: int):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer.")
    return min(value, maximum)


#Helper Functions
def _validate_file(path: str):
    if path is None or str(path).strip() == "":
        return False, "No file path provided."

    resolved_path = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.exists(resolved_path):
        return False, f"Path does not exist: {resolved_path}"
    if not os.path.isfile(resolved_path):
        return False, f"Path is not a valid file: {resolved_path}"
    return True, resolved_path


def _normalize_text(value, limit: int = config.max_chrs):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    text = str(value)
    if len(text) > limit:
        return text[:limit] + "\n...[truncated]"
    return text


def _read_text_file(path: str, start_line: int = 1, end_line: int = 100):
    if start_line < 1:
        raise ValueError("start_line must be >= 1")
    if end_line < start_line:
        raise ValueError("end_line must be >= start_line")

    encodings = ["utf-8", "utf-8-sig", "latin-1", "cp1252"]
    last_error = None

    for encoding in encodings:
        try:
            with open(path, "r", encoding=encoding, errors="strict") as handle:
                lines = handle.readlines()
            start_idx = max(start_line - 1, 0)
            end_idx = min(end_line, len(lines))
            return "".join(lines[start_idx:end_idx])
        except UnicodeDecodeError as exc:
            last_error = exc
        except Exception as exc:
            last_error = exc
            break

    if last_error is not None:
        raise last_error
    return ""

def check_path(path:str):
    if not BASE_DIR:
        return {"status":False,"message":"BASE DIRECTORY not set, please set_base_dir first."}
    if path.startswith('..'):
        return {"status":False,"message":"BASE DIRECTORY escaping detected!"}
    return {"status":True,"message":None}

def resolve_path(path:str):
    if BASE_DIR:
       return os.path.join(BASE_DIR,path)
    return os.path.abspath(path)

#==================READ====================
def read_metadata(path:str):
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"read_metadata","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    full_path=resolve_path(path)
    if not os.path.exists(full_path):
        return {"role":"tool","name":"read_metadata","content":[{'type': 'input_text', 'text': f'Path does not exist: {full_path}'}]}
    try:
        metadata = os.stat(full_path)
        return {"role":"tool","name":"read_metadata","content":[{'type': 'input_text', 'text': str({'path': full_path, 'type': 'directory' if os.path.isdir(full_path) else 'file', 'size_bytes': metadata.st_size, 'created_timestamp': metadata.st_ctime, 'modified_timestamp': metadata.st_mtime, 'accessed_timestamp': metadata.st_atime, 'permissions': metadata.st_mode})}]}
    except Exception as e:
        return {"role":"tool","name":"read_metadata","content":[{'type': 'input_text', 'text': f'An error occurred while reading metadata; {e}'}]}

def read_image(path: str):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "read_image", "content": [{'type': 'input_text', 'text': message}]}

    ext = os.path.splitext(message)[1].lower()
    if ext not in IMAGE_EXTENSIONS:
        return {"role": "tool", "name": "read_image", "content": [{'type': 'input_text', 'text': f"Unsupported image type: {ext.lstrip('.') or 'unknown'}; only png, jpg, and jpeg are supported."}]}

    try:
        with Image.open(message) as img:
            image_format = img.format or ext.lstrip(".").upper()
            width, height = img.size
            img.verify()
        return {"role": "tool", "name": "read_image", "content": [{'type': 'input_text', 'text': f"Image verified: {width}x{height} {image_format}. The configured endpoint only accepts text in tool outputs, so image pixels were not sent."}]}
    except Exception as exc:
        return {"role": "tool", "name": "read_image", "content": [{'type': 'input_text', 'text': f'Failed to read image: {exc}'}]}


def read_plain_text(path: str, start_line: int = 1, end_line: int = 100, max_lines: int = 100):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "read_plain_text", "content": [{'type': 'input_text', 'text': message}]}

    try:
        max_lines = _bounded_limit(max_lines, "max_lines", MAX_TEXT_LINES)
        effective_end_line = min(end_line, start_line + max_lines - 1)
        content = _read_text_file(message, start_line=start_line, end_line=effective_end_line)
        if effective_end_line < end_line:
            content += f"\n...[truncated to {max_lines} lines]"
        return {"role": "tool", "name": "read_plain_text", "content": [{'type': 'input_text', 'text': content or 'File is empty.'}]}
    except ValueError as exc:
        return {"role": "tool", "name": "read_plain_text", "content": [{'type': 'input_text', 'text': f'Invalid line range or result limit: {exc}'}]}
    except UnicodeDecodeError:
        return {"role": "tool", "name": "read_plain_text", "content": [{'type': 'input_text', 'text': f'Could not decode file as UTF-8 text: {path}. Use a specialized reader for binary files.'}]}
    except Exception as exc:
        return {"role": "tool", "name": "read_plain_text", "content": [{'type': 'input_text', 'text': f'Failed to read text file: {exc}'}]}


def read_csv(path: str, max_rows: int = 50):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "read_csv", "content": [{'type': 'input_text', 'text': message}]}

    try:
        max_rows = _bounded_limit(max_rows, "max_rows", MAX_CSV_ROWS)
    except ValueError as exc:
        return {"role": "tool", "name": "read_csv", "content": [{'type': 'input_text', 'text': f'Invalid row limit: {exc}'}]}

    try:
        with open(message, "r", encoding="utf-8-sig", newline="", errors="replace") as handle:
            sample = handle.read(4096)
            handle.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",;|\t") if sample else csv.excel
            reader = csv.reader(handle, dialect=dialect)
            rows = list(islice(reader, max_rows + 1))

        if not rows:
            return {"role": "tool", "name": "read_csv", "content": [{'type': 'input_text', 'text': 'CSV file is empty.'}]}

        has_more = len(rows) > max_rows
        visible_rows = rows[:max_rows]
        table_lines = []
        header = visible_rows[0]
        table_lines.append("| " + " | ".join(str(cell) for cell in header) + " |")
        table_lines.append("| " + " | ".join("---" for _ in header) + " |")

        for row in visible_rows[1:]:
            padded_row = []
            for idx in range(len(header)):
                value = row[idx] if idx < len(row) else ""
                padded_row.append(str(value))
            table_lines.append("| " + " | ".join(padded_row) + " |")

        if has_more:
            table_lines.append(f"...[truncated to {max_rows} rows]")
        return {"role": "tool", "name": "read_csv", "content": [{'type': 'input_text', 'text': '\n'.join(table_lines)}]}
    except Exception as exc:
        return {"role": "tool", "name": "read_csv", "content": [{'type': 'input_text', 'text': f'Failed to read CSV: {exc}'}]}


def find_in_file(path: str, query: str, case_sensitive: bool = False, max_matches: int = 20):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "find_in_file", "content": [{'type': 'input_text', 'text': message}]}

    if query is None or str(query).strip() == "":
        return {"role": "tool", "name": "find_in_file", "content": [{'type': 'input_text', 'text': 'Search query cannot be empty.'}]}

    try:
        max_matches = _bounded_limit(max_matches, "max_matches", MAX_MATCHES)
    except ValueError as exc:
        return {"role": "tool", "name": "find_in_file", "content": [{'type': 'input_text', 'text': f'Invalid match limit: {exc}'}]}

    try:
        text = _read_text_file(message, start_line=1, end_line=10**7)
    except Exception as exc:
        return {"role": "tool", "name": "find_in_file", "content": [{'type': 'input_text', 'text': f'Failed to read file for search: {exc}'}]}

    search_query = str(query)
    matches = []
    has_more = False
    target_lines = text.splitlines()
    for line_number, line in enumerate(target_lines, start=1):
        candidate = line if case_sensitive else line.lower()
        query_value = search_query if case_sensitive else search_query.lower()
        if query_value in candidate:
            if len(matches) == max_matches:
                has_more = True
                break
            matches.append(f"{line_number}: {line.rstrip()}")

    if not matches:
        return {"role": "tool", "name": "find_in_file", "content": [{'type': 'input_text', 'text': f'No matches found for: {search_query}'}]}

    if has_more:
        matches.append(f"...[truncated to {max_matches} matches]")
    return {"role": "tool", "name": "find_in_file", "content": [{'type': 'input_text', 'text': '\n'.join(matches)}]}


def read_json(path: str):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "read_json", "content": [{'type': 'input_text', 'text': message}]}

    try:
        with open(message, "r", encoding="utf-8", errors="replace") as handle:
            content = json.load(handle)
        return {"role": "tool", "name": "read_json", "content": [{'type': 'input_text', 'text': _normalize_text(content)}]}
    except Exception as exc:
        return {"role": "tool", "name": "read_json", "content": [{'type': 'input_text', 'text': f'Failed to read JSON: {exc}'}]}


def read_docx(path: str, max_paragraphs: int = 100):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "read_docx", "content": [{'type': 'input_text', 'text': message}]}

    try:
        max_paragraphs = _bounded_limit(max_paragraphs, "max_paragraphs", MAX_DOCX_PARAGRAPHS)
    except ValueError as exc:
        return {"role": "tool", "name": "read_docx", "content": [{'type': 'input_text', 'text': f'Invalid paragraph limit: {exc}'}]}

    try:
        document = DocxDocument(message)
        paragraphs = []
        for para in document.paragraphs:
            if para.text.strip():
                paragraphs.append(para.text)
                if len(paragraphs) > max_paragraphs:
                    break
        has_more = len(paragraphs) > max_paragraphs
        content = "\n".join(paragraphs[:max_paragraphs]) if paragraphs else "Document is empty."
        if has_more:
            content += f"\n...[truncated to {max_paragraphs} paragraphs]"
        return {"role": "tool", "name": "read_docx", "content": [{'type': 'input_text', 'text': content}]}
    except Exception as exc:
        return {"role": "tool", "name": "read_docx", "content": [{'type': 'input_text', 'text': f'Failed to read DOCX: {exc}'}]}

def read_pdf(path: str, page: int = 1):
    ok, message = _validate_file(path)
    if not ok:
        return {"role": "tool", "name": "read_pdf", "content": [{'type': 'input_text', 'text': message}]}

    try:
        with pymupdf.open(message) as document:
            total_pages = len(document)
            if total_pages == 0:
                return {"role": "tool", "name": "read_pdf", "content": [{'type': 'input_text', 'text': 'PDF has no readable pages.'}]}

            page_number = max(1, min(int(page), total_pages))
            page_text = document[page_number - 1].get_text("text").strip()
            output = f"Page {page_number}/{total_pages}:\n{page_text}" if page_text else (
                f"Page {page_number}/{total_pages} has no extractable text. "
                "The configured endpoint only accepts text in tool outputs, so a rendered page image cannot be sent."
            )
            return {
                "role": "tool",
                "name": "read_pdf",
                "content": [{'type': 'input_text', 'text': output}],
            }
    except Exception as exc:
        return {"role": "tool", "name": "read_pdf", "content": [{'type': 'input_text', 'text': f'Failed to read PDF: {exc}'}]}

#==================WRITE====================
##Directory Management
def make_dir(path:str,exist_ok:bool=True):
    full_path=resolve_path(path)
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"make_dir","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    try:
        os.makedirs(full_path,exist_ok=exist_ok)
        return {"role":"tool","name":"make_dir","content":[{'type': 'input_text', 'text': f'Successfully made directory: {path}'}]}
    except Exception as e:
        #utils.log(line=f"Error in making dir; {e}",level="WARN")
        return {"role":"tool","name":"make_dir","content":[{'type': 'input_text', 'text': f'An error occured while making directory; {e}'}]}

def delete_dir(path:str,recursive:bool=False):
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"delete_dir","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    full_path = resolve_path(path)
    if not os.path.exists(full_path):
        return {"role":"tool","name":"delete_dir","content":[{'type': 'input_text', 'text': f'Path does not exist: {full_path}'}]}
    try:
        if recursive:
            shutil.rmtree(full_path)
        else:
            os.rmdir(full_path)
        return {"role":"tool","name":"delete_dir","content":[{'type': 'input_text', 'text': f'Successfully deleted directory: {path}'}]}
    except Exception as e:
        return {"role":"tool","name":"delete_dir","content":[{'type': 'input_text', 'text': f'An error occurred while deleting directory; {e}'}]}

def list_dir(path:str, max_results:int=100):
    try:
        max_results = _bounded_limit(max_results, "max_results", MAX_DIRECTORY_RESULTS)
    except ValueError as exc:
        return {"role":"tool","name":"list_dir","content":[{'type': 'input_text', 'text': exc}]}
    if not os.path.exists(path):
        return {"role":"tool","name":"list_dir","content":[{'type': 'input_text', 'text': f'Path does not exist: {path}'}]}
    items = sorted(os.listdir(path), key=str.casefold)
    has_more = len(items) > max_results
    items = items[:max_results]
    note = f" (showing first {max_results})" if has_more else ""
    return {"role":"tool","name":"list_dir","content":[{'type': 'input_text', 'text': f'Items in Directory{note}: {items}'}]}

def rename_dir(path:str, new_path:str):
    check_old=check_path(path)
    check_new=check_path(new_path)
    if not check_old["status"]:
        return {"role":"tool","name":"rename_dir","content":[{'type': 'input_text', 'text': str(check_old['message'])}]}
    if not check_new["status"]:
        return {"role":"tool","name":"rename_dir","content":[{'type': 'input_text', 'text': str(check_new['message'])}]}
    full_old_path = resolve_path(path)
    full_new_path = resolve_path(new_path)
    if not os.path.exists(full_old_path):
        return {"role":"tool","name":"rename_dir","content":[{'type': 'input_text', 'text': f'Path does not exist: {full_old_path}'}]}
    try:
        os.rename(full_old_path, full_new_path)
        return {"role":"tool","name":"rename_dir","content":[{'type': 'input_text', 'text': f'Successfully renamed directory: {path} -> {new_path}'}]}
    except Exception as e:
        return {"role":"tool","name":"rename_dir","content":[{'type': 'input_text', 'text': f'An error occurred while renaming directory; {e}'}]}

def set_base_dir(abs_path:str):
    global BASE_DIR
    BASE_DIR = abs_path
    return {"role":"tool","name":"set_base_dir","content":[{'type': 'input_text', 'text': f'Base Directory set to {BASE_DIR}'}]}

def search_dir(path:str, pattern:str=None, max_results:int=100, images_only:bool=False, result_order:str="first"):
    try:
        max_results = _bounded_limit(max_results, "max_results", MAX_DIRECTORY_RESULTS)
    except ValueError as exc:
        return {"role":"tool","name":"search_dir","content":[{'type': 'input_text', 'text': exc}]}
    if result_order not in {"first", "last"}:
        return {"role":"tool","name":"search_dir","content":[{'type': 'input_text', 'text': "result_order must be 'first' or 'last'."}]}
    if not os.path.exists(path):
        return {"role":"tool","name":"search_dir","content":[{'type': 'input_text', 'text': f'Path does not exist: {path}'}]}
    matches = []
    total_matches = 0
    for root, dirs, files in os.walk(path):
        dirs.sort(key=str.casefold)
        file_names = set(files)
        for name in sorted(dirs + files, key=str.casefold):
            is_image = os.path.splitext(name)[1].lower() in IMAGE_EXTENSIONS
            if (not images_only or (name in file_names and is_image)) and (pattern is None or pattern.lower() in name.lower()):
                total_matches += 1
                relative_path = os.path.relpath(os.path.join(root, name), path)
                if result_order == "last":
                    matches.append(relative_path)
                    if len(matches) > max_results:
                        matches.pop(0)
                else:
                    matches.append(relative_path)
                if result_order == "first" and len(matches) > max_results:
                    break
        if result_order == "first" and len(matches) > max_results:
            break
    has_more = total_matches > max_results
    if result_order == "first":
        matches = matches[:max_results]
    note = f" (showing {result_order} {max_results})" if has_more else ""
    return {"role":"tool","name":"search_dir","content":[{'type': 'input_text', 'text': f'Search results{note}: {matches}'}]}

##File management
def create_file(path:str, content:str=""):
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"create_file","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    full_path=resolve_path(path)
    parent_dir = os.path.dirname(full_path)
    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)
    try:
        with open(full_path, 'w', encoding='utf-8') as file:
            file.write(content)
        return {"role":"tool","name":"create_file","content":[{'type': 'input_text', 'text': f'Successfully created file: {path}'}]}
    except Exception as e:
        return {"role":"tool","name":"create_file","content":[{'type': 'input_text', 'text': f'An error occurred while creating file; {e}'}]}

def patch_file(path:str, old_text:str, new_text:str):
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"patch_file","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    full_path=resolve_path(path)
    if not os.path.exists(full_path):
        return {"role":"tool","name":"patch_file","content":[{'type': 'input_text', 'text': f'Path does not exist: {full_path}'}]}
    try:
        with open(full_path, 'r', encoding='utf-8') as file:
            content = file.read()
        if old_text not in content:
            return {"role":"tool","name":"patch_file","content":[{'type': 'input_text', 'text': f'The specified text was not found in file: {path}'}]}
        updated_content = content.replace(old_text, new_text, 1)
        with open(full_path, 'w', encoding='utf-8') as file:
            file.write(updated_content)
        return {"role":"tool","name":"patch_file","content":[{'type': 'input_text', 'text': f'Successfully patched file: {path}'}]}
    except Exception as e:
        return {"role":"tool","name":"patch_file","content":[{'type': 'input_text', 'text': f'An error occurred while patching file; {e}'}]}

def write_file(path:str, content:str=""):
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"write_file","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    full_path=resolve_path(path)
    parent_dir = os.path.dirname(full_path)
    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)
    try:
        with open(full_path, 'w', encoding='utf-8') as file:
            file.write(content)
        return {"role":"tool","name":"write_file","content":[{'type': 'input_text', 'text': f'Successfully wrote file: {path}'}]}
    except Exception as e:
        return {"role":"tool","name":"write_file","content":[{'type': 'input_text', 'text': f'An error occurred while writing file; {e}'}]}

def rename_file(path:str, new_path:str):
    check_old=check_path(path)
    check_new=check_path(new_path)
    if not check_old["status"]:
        return {"role":"tool","name":"rename_file","content":[{'type': 'input_text', 'text': str(check_old['message'])}]}
    if not check_new["status"]:
        return {"role":"tool","name":"rename_file","content":[{'type': 'input_text', 'text': str(check_new['message'])}]}
    full_old_path = resolve_path(path)
    full_new_path = resolve_path(new_path)
    if not os.path.exists(full_old_path):
        return {"role":"tool","name":"rename_file","content":[{'type': 'input_text', 'text': f'Path does not exist: {full_old_path}'}]}
    try:
        os.rename(full_old_path, full_new_path)
        return {"role":"tool","name":"rename_file","content":[{'type': 'input_text', 'text': f'Successfully renamed file: {path} -> {new_path}'}]}
    except Exception as e:
        return {"role":"tool","name":"rename_file","content":[{'type': 'input_text', 'text': f'An error occurred while renaming file; {e}'}]}

def delete_file(path:str):
    check=check_path(path)
    if not check["status"]:
        return {"role":"tool","name":"delete_file","content":[{'type': 'input_text', 'text': str(check['message'])}]}
    full_path=resolve_path(path)
    if not os.path.exists(full_path):
        return {"role":"tool","name":"delete_file","content":[{'type': 'input_text', 'text': f'Path does not exist: {full_path}'}]}
    try:
        os.remove(full_path)
        return {"role":"tool","name":"delete_file","content":[{'type': 'input_text', 'text': f'Successfully deleted file: {path}'}]}
    except Exception as e:
        return {"role":"tool","name":"delete_file","content":[{'type': 'input_text', 'text': f'An error occurred while deleting file; {e}'}]}


file_management_tool_map={
    "make_dir": make_dir,
    "delete_dir": delete_dir,
    "rename_dir": rename_dir,
    "set_base_dir": set_base_dir,
    "create_file": create_file,
    "patch_file": patch_file,
    "write_file": write_file,
    "read_metadata": read_metadata,
    "rename_file": rename_file,
    "delete_file": delete_file,
    "read_pdf": read_pdf,
    "read_image": read_image,
    "read_plain_text": read_plain_text,
    "read_csv": read_csv,
    "find_in_file": find_in_file,
    "read_json": read_json,
    "read_docx": read_docx,
    "list_dir":list_dir,
    "search_dir":search_dir
}

if __name__=="__main__":

    print(set_base_dir(r"D:\\"))
    input()
    print(make_dir(r'\moda'))
    input()
    print(make_dir(r'\moda\a\b'))
    input()
    print(delete_dir(r'\moda\a',recursive=True))
    input()
    print(list_dir(r'\\'))
    input()
    print(rename_dir(r'\moda',r'\modassir'))
    input()
    print(create_file(r'\modassir\1.txt',"Hello, Test123"))
    input()
    print(delete_file(r"moda\1.txt"))
    input()
    print(patch_file(r'modassir/1.txt','Test','It works!!'))
    input()
    print(rename_file(r'modassir/1.txt',r'modassir/2.txt'))
    input()
    print("End")
    #print(make_dir(r'moda\1'))