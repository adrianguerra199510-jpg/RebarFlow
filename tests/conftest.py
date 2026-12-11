import os

# La interfaz se prueba sin pantalla; debe fijarse antes de importar Qt.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_claude_config(tmp_path_factory, monkeypatch):
    """El botón «Claude» y el servidor MCP no deben tocar la configuración real del usuario ni de Claude Desktop."""
    root = tmp_path_factory.mktemp("claude-config")
    monkeypatch.setenv("REBARFLOW_CONFIG_DIR", str(root / "rebarflow"))
    monkeypatch.setenv("CLAUDE_DESKTOP_CONFIG", str(root / "claude" / "claude_desktop_config.json"))
