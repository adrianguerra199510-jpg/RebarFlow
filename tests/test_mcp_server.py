"""Pruebas del servidor MCP: flujo completo crear proyecto → elementos → barras → cálculo → exportación."""

import asyncio
import json

import pytest

pytest.importorskip("mcp")

from mcp.client import Client  # noqa: E402

from mcp_server.server import mcp  # noqa: E402


def _call(client, tool, **args):
    async def run():
        result = await client.call_tool(tool, args)
        assert not result.is_error, result.content
        return result.structured_content or json.loads(result.content[0].text)
    return run()


def test_full_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv("REBARFLOW_WORKDIR", str(tmp_path))

    async def scenario():
        async with Client(mcp, raise_exceptions=True) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert {"create_project", "add_bar_group", "calculate", "export_schedule"} <= names
            await _call(client, "create_project", path="obra", name="Obra MCP")
            await _call(client, "add_element", path="obra", name="V-1", element_type="Viga", level="N1", quantity=2)
            await _call(client, "add_bar_group", path="obra", element="V-1", mark="A1", bar="#5", shape="R",
                        dimensions={"length": 5000}, quantity=3)
            await _call(client, "add_bar_group", path="obra", element="V-1", mark="E1", bar="#3", shape="E",
                        dimensions={"a": 220, "b": 420}, quantity=30)
            calc = await _call(client, "calculate", path="obra")
            assert len(calc["lines"]) == 2 and calc["total_weight_kg"] > 0
            files = await _call(client, "export_schedule", path="obra")
            return files

    files = asyncio.run(scenario())
    assert (tmp_path / "obra.rebarflow").exists()
    assert (tmp_path / "obra.xlsx").exists() and (tmp_path / "obra.pdf").exists()


def test_paths_cannot_escape_workdir(tmp_path, monkeypatch):
    monkeypatch.setenv("REBARFLOW_WORKDIR", str(tmp_path / "w"))
    from mcp_server.server import _resolve
    with pytest.raises(ValueError):
        _resolve("../fuera.rebarflow")


def test_toggle_disconnects_and_app_button(tmp_path, monkeypatch):
    monkeypatch.setenv("REBARFLOW_WORKDIR", str(tmp_path))
    from mcp_server import connection

    assert connection.is_enabled()  # encendido por defecto
    connection.set_enabled(False)

    async def scenario():
        async with Client(mcp) as client:
            return await client.call_tool("list_bars", {})

    result = asyncio.run(scenario())
    assert result.is_error and "desactivada" in result.content[0].text
    connection.set_enabled(True)


def test_claude_button_in_window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from gui.app import create_application
    from gui.main_window import MainWindow
    from core.serialization import save_project
    from mcp_server import connection
    from sample_project import build_project

    app = create_application([], dark=False)
    window = MainWindow()
    button = window.claude_button
    assert button.isChecked() and connection.is_registered()
    button.click()
    assert not connection.is_enabled() and "desconectado" in button.text()
    button.click()
    assert connection.is_enabled()

    # Claude pide abrir un proyecto y luego lo modifica: la ventana lo abre y lo recarga.
    path = tmp_path / "p.rebarflow"
    project = build_project()
    save_project(project, path)
    connection.request_open(path)
    button.poll()
    assert window.path == path
    project.elements.pop()
    save_project(project, path)
    import os
    os.utime(path, (1, 1))
    button.poll()
    assert len(window.project.elements) == len(project.elements)
    window.session.modified = False
    window.close()
    app.processEvents()
