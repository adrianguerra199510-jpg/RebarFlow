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
