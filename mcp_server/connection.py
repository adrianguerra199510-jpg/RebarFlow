"""Interruptor «Conectar con Claude»: estado encendido/apagado y registro en Claude Desktop.

El estado se guarda en ``mcp.json`` en la carpeta de configuración de RebarFlow (``%APPDATA%\\RebarFlow`` en
Windows, ``~/.config/rebarflow`` en otros sistemas; ``REBARFLOW_CONFIG_DIR`` la reemplaza). Viene **encendido** por
defecto. El servidor MCP lo consulta en cada llamada, así que apagarlo desconecta a Claude al instante, sin reiniciar
nada: las herramientas responden que la conexión está desactivada.

Encenderlo también registra el servidor en la configuración de Claude Desktop (``claude_desktop_config.json``) si
aún no está; Claude Desktop lo carga la próxima vez que se abre.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SERVER_KEY = "rebarflow"


def config_dir() -> Path:
    if os.environ.get("REBARFLOW_CONFIG_DIR"):
        return Path(os.environ["REBARFLOW_CONFIG_DIR"])
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "RebarFlow"
    return Path.home() / ".config" / "rebarflow"


def _state_file() -> Path:
    return config_dir() / "mcp.json"


def is_enabled() -> bool:
    try:
        return bool(json.loads(_state_file().read_text(encoding="utf-8")).get("enabled", True))
    except (OSError, ValueError):
        return True  # por defecto, encendido


def set_enabled(enabled: bool) -> None:
    path = _state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabled": bool(enabled)}), encoding="utf-8")


def claude_desktop_config_path() -> Path:
    if os.environ.get("CLAUDE_DESKTOP_CONFIG"):
        return Path(os.environ["CLAUDE_DESKTOP_CONFIG"])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def server_command() -> dict:
    """Cómo arranca Claude Desktop el servidor: ``RebarFlow-MCP.exe`` junto al ejecutable, o ``python -m mcp_server``."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).with_name("RebarFlow-MCP.exe" if sys.platform == "win32" else "RebarFlow-MCP")
        return {"command": str(exe), "args": []}
    root = Path(__file__).resolve().parent.parent
    return {"command": sys.executable, "args": ["-m", "mcp_server"], "cwd": str(root),
            "env": {"PYTHONPATH": str(root)}}


def register_in_claude_desktop() -> Path:
    """Agrega (o actualiza) la entrada ``rebarflow`` en la configuración de Claude Desktop, sin tocar las demás."""
    path = claude_desktop_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        raise ValueError(f"No se pudo leer {path}: no es JSON válido; corríjalo a mano.") from None
    servers = data.setdefault("mcpServers", {})
    wanted = server_command()
    if servers.get(SERVER_KEY) != wanted:
        servers[SERVER_KEY] = wanted
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def is_registered() -> bool:
    try:
        data = json.loads(claude_desktop_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return SERVER_KEY in data.get("mcpServers", {})


def request_open(path: Path) -> None:
    """Pide a la aplicación abierta que abra ``path`` (la app revisa las peticiones cada pocos segundos)."""
    file = config_dir() / "open_requests.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        pending = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pending = []
    if str(path) not in pending:
        pending.append(str(path))
    file.write_text(json.dumps(pending, ensure_ascii=False), encoding="utf-8")


def take_open_requests() -> list[Path]:
    file = config_dir() / "open_requests.json"
    try:
        pending = json.loads(file.read_text(encoding="utf-8"))
        file.unlink()
    except (OSError, ValueError):
        return []
    return [Path(item) for item in pending]
