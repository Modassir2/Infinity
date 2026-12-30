import json
import subprocess

import utils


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
