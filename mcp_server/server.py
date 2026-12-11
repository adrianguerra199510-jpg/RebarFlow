"""Servidor MCP (Model Context Protocol) de RebarFlow.

Expone herramientas para que un asistente (Claude Desktop, Claude Code, claude.ai…) cree proyectos ``.rebarflow``,
agregue elementos y grupos de barras, calcule la planilla y exporte Excel/PDF. Trabaja sobre archivos de proyecto,
los mismos que abre la interfaz gráfica, así que lo que hace el asistente se puede revisar y seguir editando en la app.

Uso::

    python -m mcp_server                       # stdio (Claude Desktop / Claude Code)
    python -m mcp_server --http --port 8765    # HTTP «streamable» (conector remoto)

Las rutas relativas se resuelven dentro de la carpeta de trabajo (``REBARFLOW_WORKDIR``, por defecto
``~/RebarFlow``); no se permite salir de ella.
"""

from __future__ import annotations

import argparse
import functools
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from core.element import ElementType, StructuralElement
from core.project import PAPER_SIZES, Project
from core.rebar import get_rebar, list_rebars
from core.serialization import FILE_SUFFIX, load_project, save_project
from core.shape_codes import available_shapes, create_shape
from mcp_server.connection import is_enabled, request_open
from engine.bbs_calculator import BBSCalculator, BBSResult
from exporters.excel_exporter import ExcelExporter
from exporters.pdf_exporter import PdfExporter

mcp = MCPServer(
    "RebarFlow",
    instructions=(
        "Herramientas para crear planillas de despiece de acero de refuerzo (BBS). Flujo típico: create_project → "
        "add_element → add_bar_group (consulte list_shapes para los códigos de forma y sus cotas en mm) → "
        "calculate → export_schedule. Los proyectos son archivos .rebarflow que también abre la aplicación gráfica. "
        "Todas las cotas están en milímetros; las barras se designan como '#3'…'#14'."
    ),
)


DISABLED_MESSAGE = ("La conexión con Claude está desactivada en RebarFlow. Pida al usuario que encienda el botón "
                    "«Claude» en la barra de herramientas de la aplicación.")


def tool():
    """Como ``mcp.tool()``, pero la herramienta se niega a trabajar si el interruptor de la app está apagado."""
    def decorate(func):
        @functools.wraps(func)
        def guarded(*args, **kwargs):
            if not is_enabled():
                raise ToolError(DISABLED_MESSAGE)
            try:
                return func(*args, **kwargs)
            except ToolError:
                raise
            except Exception as exc:  # noqa: BLE001 - el mensaje (en español) llega a Claude para que corrija
                raise ToolError(f"{type(exc).__name__}: {exc}") from exc
        return mcp.tool()(guarded)
    return decorate


# ---------------------------------------------------------------------- utilidades
def workdir() -> Path:
    root = Path(os.environ.get("REBARFLOW_WORKDIR", Path.home() / "RebarFlow")).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve(path: str, suffix: str | None = None) -> Path:
    root = workdir()
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = root / target
    target = target.resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"La ruta debe estar dentro de la carpeta de trabajo {root}.")
    if suffix and target.suffix.lower() != suffix:
        target = target.with_name(target.name + suffix)
    return target


def _project_path(path: str) -> Path:
    return _resolve(path, FILE_SUFFIX)


def _load(path: str) -> tuple[Path, Project]:
    target = _project_path(path)
    if not target.exists():
        raise FileNotFoundError(f"No existe el proyecto {target}. Créelo con create_project.")
    return target, load_project(target)


def _element_type(value: str) -> ElementType:
    key = value.strip()
    for member in ElementType:
        if key.upper() == member.name or key.lower() == member.value.lower():
            return member
    raise ValueError(f"Tipo de elemento inválido {value!r}; use: "
                     + ", ".join(f"{m.name} ({m.value})" for m in ElementType))


def _find_element(project: Project, element: str, level: str | None = None) -> StructuralElement:
    if element.isdigit() and int(element) < len(project.elements):
        return project.elements[int(element)]
    matches = [e for e in project.elements if e.name == element and (level is None or e.level == level)]
    if not matches:
        raise ValueError(f"No hay elemento {element!r}" + (f" en {level!r}" if level else "")
                         + ". Use get_project para ver los elementos (o su índice).")
    if len(matches) > 1:
        raise ValueError(f"Hay {len(matches)} elementos {element!r}; indique el nivel o use el índice.")
    return matches[0]


def _calculate(project: Project) -> BBSResult:
    return BBSCalculator(project.stock_length_mm, project.length_rounding_mm, project.reusable_remnant_mm,
                         project.group_label).calculate(project.elements)


def _summary(project: Project) -> dict[str, Any]:
    return {
        "name": project.name,
        "author": project.author,
        "stock_length_mm": project.stock_length_mm,
        "paper": project.paper,
        "elements": [
            {
                "index": i,
                "name": e.name,
                "type": e.element_type.name,
                "level": e.level,
                "substructure": e.substructure,
                "quantity": e.quantity,
                "groups": [
                    {"mark": g.mark, "bar": g.rebar.designation, "shape": g.shape.code,
                     "dimensions": {k: v for k, v in vars(g.shape).items()}, "quantity": g.quantity,
                     "description": g.description, "cut_length_mm": round(g.cut_length_mm, 1)}
                    for g in e.groups
                ],
            }
            for i, e in enumerate(project.elements)
        ],
    }


# ---------------------------------------------------------------------- catálogo
@tool()
def list_shapes() -> list[dict[str, Any]]:
    """Catálogo de formas: código, nombre y parámetros (nombre, tipo, valor por defecto, opciones). Cotas en mm."""
    shapes = []
    for code, cls in available_shapes().items():
        params = [
            {"name": p.name, "label": p.label, "kind": p.kind, "default": p.default, "optional": p.optional,
             **({"choices": [c[0] for c in p.choices]} if p.choices else {})}
            for p in cls.parameters() if not p.hidden or p.kind == "lengths"
        ]
        shapes.append({"code": code, "name": cls.name, "description": cls.description, "parameters": params})
    return shapes


@tool()
def list_bars() -> list[dict[str, Any]]:
    """Barras disponibles con diámetro (mm) y masa lineal (kg/m)."""
    return [{"designation": r.designation, "diameter_mm": r.diameter_mm, "kg_per_m": r.linear_mass_kg_m}
            for r in list_rebars()]


@tool()
def list_projects() -> list[str]:
    """Proyectos .rebarflow de la carpeta de trabajo (rutas relativas)."""
    root = workdir()
    return sorted(str(p.relative_to(root)) for p in root.rglob(f"*{FILE_SUFFIX}"))


# ---------------------------------------------------------------------- proyecto
@tool()
def create_project(path: str, name: str, author: str = "", stock_length_mm: float = 12000.0,
                   paper: str = "letter", client: str = "", work_code: str = "", drawing: str = "",
                   schedule_number: str = "", delivery_date: str = "", overwrite: bool = False) -> dict[str, Any]:
    """Crea un proyecto vacío en ``path`` (relativo a la carpeta de trabajo). ``paper``: 'letter' o 'a4'."""
    target = _project_path(path)
    if target.exists() and not overwrite:
        raise FileExistsError(f"Ya existe {target}; use overwrite=true para reemplazarlo.")
    if paper not in PAPER_SIZES:
        raise ValueError(f"paper debe ser uno de {PAPER_SIZES}")
    project = Project(name=name, author=author, stock_length_mm=stock_length_mm, paper=paper, client=client,
                      work_code=work_code, drawing=drawing, schedule_number=schedule_number,
                      delivery_date=delivery_date)
    save_project(project, target)
    return {"path": str(target), "project": _summary(project)}


@tool()
def create_sample_project(path: str = "ejemplo.rebarflow", overwrite: bool = False) -> dict[str, Any]:
    """Crea el proyecto de ejemplo de RebarFlow (zapatas, columnas y vigas en 2 niveles)."""
    from sample_project import build_project

    target = _project_path(path)
    if target.exists() and not overwrite:
        raise FileExistsError(f"Ya existe {target}; use overwrite=true para reemplazarlo.")
    project = build_project()
    save_project(project, target)
    return {"path": str(target), "project": _summary(project)}


@tool()
def get_project(path: str) -> dict[str, Any]:
    """Contenido del proyecto: elementos (con su índice) y grupos de barras con su longitud de corte."""
    target, project = _load(path)
    return {"path": str(target), "project": _summary(project)}


@tool()
def update_project(path: str, name: str | None = None, author: str | None = None,
                   stock_length_mm: float | None = None, length_rounding_mm: float | None = None,
                   reusable_remnant_mm: float | None = None, paper: str | None = None,
                   client: str | None = None, work_code: str | None = None, drawing: str | None = None,
                   schedule_number: str | None = None, delivery_date: str | None = None) -> dict[str, Any]:
    """Cambia datos generales del proyecto (solo los indicados)."""
    target, project = _load(path)
    changes = {k: v for k, v in locals().items() if k not in ("path", "target", "project") and v is not None}
    data = {**vars(project), **changes}
    project = Project(**data)
    save_project(project, target)
    return {"path": str(target), "updated": sorted(changes)}


# ---------------------------------------------------------------------- elementos y barras
@tool()
def add_element(path: str, name: str, element_type: str, level: str = "", quantity: int = 1,
                substructure: str = "") -> dict[str, Any]:
    """Agrega un elemento estructural. ``element_type``: BEAM, COLUMN, FOOTING, SLAB, WALL u OTHER
    (o Viga, Columna, Zapata, Losa, Muro, Otros). ``quantity`` = elementos iguales."""
    target, project = _load(path)
    element = StructuralElement(name, _element_type(element_type), level, quantity, substructure=substructure)
    project.elements.append(element)
    save_project(project, target)
    return {"index": len(project.elements) - 1, "element": name, "level": level}


@tool()
def remove_element(path: str, element: str, level: str | None = None) -> str:
    """Elimina un elemento (por nombre, o por índice como texto, p. ej. '2')."""
    target, project = _load(path)
    found = _find_element(project, element, level)
    project.elements.remove(found)
    save_project(project, target)
    return f"Eliminado {found.name} ({found.level})."


@tool()
def add_bar_group(path: str, element: str, mark: str, bar: str, shape: str, dimensions: dict[str, Any],
                  quantity: int, description: str = "", level: str | None = None,
                  standard_hooks: bool = False) -> dict[str, Any]:
    """Agrega un grupo de barras (una marca) a un elemento.

    - ``element``: nombre del elemento (o su índice como texto); ``level`` para distinguir homónimos.
    - ``bar``: '#3'…'#14'. ``shape``: código del catálogo (R, L, U, E, G, EU, Z, Q, O, ET, ETR, AR, ES, X).
    - ``dimensions``: parámetros de la forma en mm (ver list_shapes), p. ej. {"a": 250, "b": 450} para E,
      {"length": 5600} para R, {"legs": [400, 300, 400]} para X.
    - ``quantity``: barras por elemento.
    - ``standard_hooks``: para L y U, calcula la pata con el gancho estándar de 90° de norma (b/c se ignoran).
    """
    target, project = _load(path)
    found = _find_element(project, element, level)
    rebar = get_rebar(bar)
    if standard_hooks and shape in ("L", "U"):
        cls = available_shapes()[shape]
        dims = {k: v for k, v in dimensions.items() if k not in ("b", "c")}
        shape_obj = cls.with_standard_hook(rebar, **dims) if shape == "L" else cls.with_standard_hooks(rebar, **dims)
    else:
        shape_obj = create_shape(shape, **dimensions)
    group = found.add_group(mark, rebar, shape_obj, quantity, description)
    save_project(project, target)
    return {"element": found.name, "mark": mark, "cut_length_mm": round(group.cut_length_mm, 1),
            "dimensions": vars(shape_obj)}


@tool()
def remove_bar_group(path: str, element: str, mark: str, level: str | None = None) -> str:
    """Elimina la marca ``mark`` de un elemento."""
    target, project = _load(path)
    found = _find_element(project, element, level)
    groups = [g for g in found.groups if g.mark == mark]
    if not groups:
        raise ValueError(f"{found.name} no tiene la marca {mark!r}.")
    found.groups.remove(groups[0])
    save_project(project, target)
    return f"Eliminada la marca {mark} de {found.name}."


@tool()
def open_in_app(path: str) -> str:
    """Abre el proyecto en la aplicación RebarFlow si está abierta (aparece como una pestaña nueva en unos segundos).
    Los proyectos ya abiertos en la app se recargan solos cuando se modifican con estas herramientas."""
    target, _ = _load(path)
    request_open(target)
    return f"Se pidió a RebarFlow que abra {target}."


# ---------------------------------------------------------------------- cálculo y exportación
@tool()
def calculate(path: str) -> dict[str, Any]:
    """Calcula la planilla: filas por marca, resumen por diámetro (peso, barras comerciales, desperdicio) y avisos."""
    _, project = _load(path)
    result = _calculate(project)
    return {
        "lines": [
            {"element": l.element.name, "level": l.level, "mark": l.mark, "bar": l.rebar.designation,
             "shape": l.shape.code, "cut_length_mm": l.cut_length_mm, "total_bars": l.total_bars,
             "total_length_m": round(l.total_length_m, 2), "total_weight_kg": round(l.total_weight_kg, 2),
             **({"warnings": list(l.warnings)} if l.warnings else {})}
            for l in result.lines
        ],
        "by_diameter": [
            {"bar": s.rebar.designation, "total_bars": s.total_bars, "length_m": round(s.total_length_m, 2),
             "weight_kg": round(s.total_weight_kg, 2), "stock_bars": s.stock_bars,
             "waste_pct": round(100 * s.waste_pct, 2)}
            for s in result.diameter_summaries
        ],
        "total_length_m": round(result.total_length_m, 2),
        "total_weight_kg": round(result.total_weight_kg, 2),
        "total_waste_pct": round(100 * result.total_waste_pct, 2),
    }


@tool()
def export_schedule(path: str, excel: bool = True, pdf: bool = True, output_name: str | None = None) -> dict[str, str]:
    """Exporta la planilla del proyecto a Excel (.xlsx) y/o PDF junto al proyecto (o a ``output_name``)."""
    target, project = _load(path)
    result = _calculate(project)
    base = _resolve(output_name) if output_name else target
    header = dict(info=project.header_fields(), logo_png=project.logo_png)
    written = {}
    if excel:
        written["excel"] = str(ExcelExporter(project.name, project.author, **header)
                               .export(result, base.with_suffix(".xlsx")))
    if pdf:
        written["pdf"] = str(PdfExporter(project.name, project.author, page_size=project.paper, **header)
                             .export(result, base.with_suffix(".pdf")))
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor MCP de RebarFlow")
    parser.add_argument("--http", action="store_true", help="usar HTTP streamable en vez de stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.http:
        mcp.run("streamable-http", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
