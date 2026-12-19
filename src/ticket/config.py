"""Optional project configuration loader (.tickets/config.json) and shell completions."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .constants import DEFAULT_DB_DIR, TOOL_NAME
from .errors import ValidationError

CONFIG_FILENAME = "config.json"


def default_config_path() -> Path:
    return Path(DEFAULT_DB_DIR) / CONFIG_FILENAME


def load_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load optional JSON config defaults from .tickets/config.json."""
    path = config_path if config_path is not None else default_config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(
            f"Could not read config file '{path}': {exc}",
            retryable=False,
        ) from exc
    if not isinstance(data, dict):
        raise ValidationError(
            f"Config file '{path}' must contain a JSON object.",
            retryable=False,
        )
    return data


def generate_completion(shell: str, manifest: Dict[str, Any]) -> str:
    """Generate shell completion script for bash, zsh, or fish from manifest."""
    commands: List[str] = [cmd["name"] for cmd in manifest.get("commands", [])]
    cmd_words = " ".join(commands)
    global_opts = "--db --json --actor --no-color --help"

    if shell == "bash":
        cases: List[str] = []
        for cmd in manifest.get("commands", []):
            opts = " ".join(opt["name"] for opt in cmd.get("options", []))
            cases.append(f'        {cmd["name"]}) COMPREPLY=( $(compgen -W "{opts}" -- "$cur") ); return 0 ;;')
        cases_sql = "\n".join(cases)
        return (
            f"_{TOOL_NAME}_completions() {{\n"
            '    local cur="${COMP_WORDS[COMP_CWORD]}"\n'
            '    local cmd="${COMP_WORDS[1]}"\n'
            '    if [[ $COMP_CWORD -eq 1 ]]; then\n'
            f'        COMPREPLY=( $(compgen -W "{cmd_words} {global_opts}" -- "$cur") )\n'
            "        return 0\n"
            "    fi\n"
            '    case "$cmd" in\n'
            f"{cases_sql}\n"
            "    esac\n"
            "}\n"
            f"complete -F _{TOOL_NAME}_completions {TOOL_NAME}\n"
        )

    if shell == "zsh":
        items = "\n".join(
            f"        '{cmd['name']}:{cmd['summary'].replace(chr(39), '')}'"
            for cmd in manifest.get("commands", [])
        )
        return (
            f"#compdef {TOOL_NAME}\n"
            f"_{TOOL_NAME}() {{\n"
            "    local -a commands\n"
            "    commands=(\n"
            f"{items}\n"
            "    )\n"
            "    _describe 'command' commands\n"
            "}\n"
            f"_{TOOL_NAME} \"$@\"\n"
        )

    if shell == "fish":
        lines = [f"complete -c {TOOL_NAME} -f"]
        for cmd in manifest.get("commands", []):
            desc = cmd["summary"].replace("'", "")
            lines.append(
                f"complete -c {TOOL_NAME} -n '__fish_use_subcommand' -a '{cmd['name']}' -d '{desc}'"
            )
            for opt in cmd.get("options", []):
                flag = opt["name"].lstrip("-")
                odesc = opt.get("description", "").replace("'", "")
                lines.append(
                    f"complete -c {TOOL_NAME} -n '__fish_seen_subcommand_from {cmd['name']}' -l '{flag}' -d '{odesc}'"
                )
        return "\n".join(lines) + "\n"

    raise ValidationError(
        f"Unsupported shell: {shell}",
        allowed_values=["bash", "zsh", "fish"],
        retryable=False,
    )
