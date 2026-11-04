"""File-tool advice must match the resolved roster, without schema mutation."""

from copy import deepcopy
from itertools import combinations
from unittest.mock import patch

import pytest

from model_tools import _compute_tool_definitions
from tools.terminal_tool import TERMINAL_TOOL_DESCRIPTION

FILE_TOOLS = ("read_file", "search_files", "patch", "write_file")
SUBSETS = [set(c) for n in range(5) for c in combinations(FILE_TOOLS, n)]


def _definitions(names):
    return [
        {"type": "function", "function": {
            "name": name, "description": TERMINAL_TOOL_DESCRIPTION if name == "terminal" else name,
            "parameters": {"type": "object", "properties": {}},
        }}
        for name in ["terminal", *sorted(names)]
    ]


@pytest.mark.parametrize("available", SUBSETS)
def test_guidance_uses_requirement_filtered_roster(available):
    # Request all file tools, but simulate check_fn suppressing any subset.
    registered = _definitions(available)
    before = deepcopy(registered)
    with patch("model_tools.registry.get_definitions", return_value=registered):
        result = _compute_tool_definitions(
            enabled_toolsets=["terminal", "file"], quiet_mode=True,
            skip_tool_search_assembly=True,
        )
    desc = next(d["function"]["description"] for d in result if d["function"]["name"] == "terminal")
    for name in FILE_TOOLS:
        assert (name in desc) == (name in available)
    if not available:
        assert "Use shell commands or scripts for file inspection and edits" in desc
    assert registered == before, "A narrow session must not mutate shared schemas"


def test_repeated_resolution_does_not_leak_advice_between_scopes():
    descriptions = []
    for names in [set(), set(FILE_TOOLS), set(), set(FILE_TOOLS)]:
        with patch("model_tools.registry.get_definitions", return_value=_definitions(names)):
            result = _compute_tool_definitions(
                enabled_toolsets=["terminal", "file"], quiet_mode=True,
                skip_tool_search_assembly=True,
            )
        descriptions.append(next(d["function"]["description"] for d in result if d["function"]["name"] == "terminal"))
    assert descriptions[0] == descriptions[2]
    assert descriptions[1] == descriptions[3]
    assert descriptions[0] != descriptions[1]


def test_public_resolution_is_cache_stable_and_respects_disabled_file_scope(monkeypatch):
    import model_tools

    monkeypatch.setattr(model_tools, "_tool_defs_cache", {})
    monkeypatch.setenv("TERMINAL_ENV", "local")
    scopes = [(["terminal"], None), (["terminal", "file"], None),
              (["terminal", "file"], ["file"])]
    descriptions = []
    for enabled, disabled in scopes:
        first = model_tools.get_tool_definitions(
            enabled_toolsets=enabled, disabled_toolsets=disabled, quiet_mode=True,
        )
        second = model_tools.get_tool_definitions(
            enabled_toolsets=enabled, disabled_toolsets=disabled, quiet_mode=True,
        )
        assert first == second  # Cache hits preserve the exact schema bytes/content.
        names = {d["function"]["name"] for d in first}
        desc = next(d["function"]["description"] for d in first if d["function"]["name"] == "terminal")
        for name in FILE_TOOLS:
            assert (name in desc) == (name in names)
        descriptions.append(desc)
    assert descriptions[0] == descriptions[2]
    assert descriptions[0] != descriptions[1]


def test_static_schema_does_not_reference_other_toolsets():
    assert not any(name in TERMINAL_TOOL_DESCRIPTION for name in FILE_TOOLS)
