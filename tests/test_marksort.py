"""Orden de las marcas de barra: alfabético, numérico y alfanumérico, y mover filas a mano."""

from __future__ import annotations

import pytest

from core.element import ElementType, StructuralElement
from core.marksort import MODES, first_number, natural_key, sort_marks
from core.rebar import get_rebar
from core.serialization import project_from_dict, project_to_dict
from core.shape_codes import StraightBar
from core.project import Project
from engine.bbs_calculator import BBSCalculator

MARKS = ["B1", "A10", "a2", "A1", "C3", "10", "3", "X", "sin"]


def test_alphabetical_order_compares_letter_by_letter_ignoring_case():
    assert sort_marks(["A2", "A10", "A1", "B1", "a3"], "alpha") == ["A1", "A10", "A2", "a3", "B1"]
    assert sort_marks(["A2", "A10", "A1", "B1", "a3"], "alpha", descending=True) == ["B1", "a3", "A2", "A10", "A1"]


def test_alphanumeric_order_compares_the_numbers_by_value():
    assert sort_marks(["A10", "A2", "B1", "A1", "A100"], "natural") == ["A1", "A2", "A10", "A100", "B1"]
    assert sort_marks(["A10", "A2", "B1", "A1", "A100"], "natural", descending=True) == ["B1", "A100", "A10", "A2", "A1"]
    assert sort_marks(["1", "10", "2", "A1"], "natural") == ["1", "2", "10", "A1"]  # los números puros antes que las letras
    assert natural_key("A2") < natural_key("A10") < natural_key("B1")
    assert natural_key("a2") == natural_key("A2")  # sin distinguir mayúsculas


def test_numeric_order_uses_the_first_number_of_the_mark_and_puts_marks_without_number_last():
    assert first_number("A12") == 12 and first_number("V-3.5") == 3.5 and first_number("sin") is None
    ordered = sort_marks(MARKS, "numeric")
    assert ordered == ["A1", "B1", "a2", "3", "C3", "10", "A10", "sin", "X"]
    # a igual número se usa el orden alfanumérico; "sin número" va al final también en sentido descendente
    assert sort_marks(MARKS, "numeric", descending=True) == ["A10", "10", "C3", "3", "a2", "B1", "A1", "X", "sin"]


@pytest.mark.parametrize("mode", MODES)
def test_descending_is_the_reverse_of_ascending_when_there_are_no_ties(mode):
    marks = ["A4", "B7", "C1", "D12", "E9"]
    assert sort_marks(marks, mode, descending=True) == sort_marks(marks, mode)[::-1]


def test_sorting_is_stable_for_equal_marks_and_accepts_any_key():
    items = [("A1", 1), ("A1", 2), ("A1", 3)]
    assert sort_marks(items, "natural", key=lambda item: item[0]) == items
    with pytest.raises(ValueError, match="Orden desconocido"):
        sort_marks(["A1"], "random")


# ------------------------------------------------------------------ elemento
def _element(marks):
    element = StructuralElement("V-1", ElementType.BEAM)
    for index, mark in enumerate(marks):
        element.add_group(mark, get_rebar("#4"), StraightBar(1000 + 100 * index), 1)
    return element


def test_the_element_sorts_its_marks_and_reports_whether_the_order_changed():
    element = _element(["A10", "A2", "B1", "A1"])
    assert element.sort_groups("natural") is True
    assert [g.mark for g in element.groups] == ["A1", "A2", "A10", "B1"]
    assert element.sort_groups("natural") is False  # ya estaba así
    assert element.sort_groups("alpha", descending=True) is True
    assert [g.mark for g in element.groups] == ["B1", "A2", "A10", "A1"]


def test_the_groups_keep_their_data_when_they_move():
    element = _element(["C", "A", "B"])
    lengths = {g.mark: g.shape.length for g in element.groups}
    element.sort_groups("alpha")
    assert {g.mark: g.shape.length for g in element.groups} == lengths


def test_a_mark_moves_up_and_down_one_place_and_stops_at_the_ends():
    element = _element(["A1", "A2", "A3"])
    a1, a2, a3 = element.groups
    assert element.move_group(a2, -1) and [g.mark for g in element.groups] == ["A2", "A1", "A3"]
    assert not element.move_group(a2, -1)  # ya es la primera
    assert element.move_group(a2, 2) and [g.mark for g in element.groups] == ["A1", "A3", "A2"]
    assert not element.move_group(a2, 1) and not element.move_group(a1, 0)
    assert element.groups == [a1, a3, a2]


def test_the_order_is_the_order_of_the_schedule_and_is_saved_with_the_project():
    element = _element(["A1", "A2", "A10", "B1"])
    element.move_group(element.groups[3], -3)  # B1 sube al principio
    result = BBSCalculator().calculate([element])
    assert [line.mark for line in result.lines] == ["B1", "A1", "A2", "A10"]  # la planilla sigue el orden de las marcas
    project = Project(name="P", elements=[element])
    copy = project_from_dict(project_to_dict(project))
    assert [g.mark for g in copy.elements[0].groups] == ["B1", "A1", "A2", "A10"]
    element.sort_groups("natural")
    assert [line.mark for line in BBSCalculator().calculate([element]).lines] == ["A1", "A2", "A10", "B1"]


def test_sub_marks_travel_with_their_master_mark():
    element = StructuralElement("C-1", ElementType.COLUMN)
    element.add_group("B1", get_rebar("#4"), StraightBar(2000), 1)
    element.add_group("A1", get_rebar("#4"), StraightBar(30_000, joint="coupler"), 1)  # se divide en A1.1, A1.2, A1.3
    element.sort_groups("natural")
    schedule = BBSCalculator().calculate([element]).element_schedules[0]
    assert [line.mark for line in schedule.lines] == ["A1", "B1"]
    assert [part.mark for part in schedule.lines[0].parts] == ["A1.1", "A1.2", "A1.3"]
