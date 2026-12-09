from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def _balanced_block(text: str, start: int, opening: str = "{", closing: str = "}") -> tuple[str, int]:
    depth = 0
    quote = None
    escaped = False
    line_comment = False
    block_comment = False
    for index in range(start, len(text)):
        pair = text[index:index + 2]
        if line_comment:
            if text[index] == "\n":
                line_comment = False
            continue
        if block_comment:
            if pair == "]]":
                block_comment = False
            continue
        if quote:
            if escaped:
                escaped = False
            elif text[index] == "\\":
                escaped = True
            elif text[index] == quote:
                quote = None
            continue
        if pair == "--":
            if text[index:index + 4] == "--[[":
                block_comment = True
            else:
                line_comment = True
            continue
        if text[index] in ("\"", "'"):
            quote = text[index]
            continue
        if text[index] == opening:
            depth += 1
        elif text[index] == closing:
            depth -= 1
            if depth == 0:
                return text[start:index + 1], index + 1
    raise ValueError(f"Unbalanced Lua block at byte {start}")


def _animation_calls(block: str, block_offset: int, source: str) -> list[dict[str, Any]]:
    calls = []
    suffixes = dict(re.findall(r'\b(\w+)\s*=\s*\1\s*\.\.\s*"([^"]+)"', block))
    pattern = re.compile(r"\b(PlayAnimation|PushAnimation)\s*\(\s*([^)]*)\)", re.S)
    for match in pattern.finditer(block):
        arguments = match.group(2).strip()
        pieces = arguments.split(",", 1)
        expression = pieces[0].strip()
        literal = re.fullmatch(r'"([^"]+)"', expression)
        dynamic = re.fullmatch(r'(\w+)\s*\.\.\s*"([^"]+)"', expression)
        variable = dynamic.group(1) if dynamic else expression if expression in suffixes else None
        suffix = dynamic.group(2) if dynamic else suffixes.get(expression, "")
        calls.append({
            "method": match.group(1),
            "expression": expression,
            "literal": literal.group(1) if literal else None,
            "variable": variable,
            "suffix": suffix,
            "loop": pieces[1].strip() == "true" if len(pieces) > 1 else False,
            "line": source.count("\n", 0, block_offset + match.start()) + 1,
        })
    return calls


def parse_stategraph(source: str, source_name: str = "SGwilson.lua") -> dict[str, Any]:
    states_start = source.index("local states =")
    states_end = source.index("CommonStates.AddRowStates", states_start)
    graph_name = re.search(r'return\s+StateGraph\("([^"]+)"', source)
    initial = re.search(r'return\s+StateGraph\([^\n]+,\s*"([^"]+)"\s*,\s*actionhandlers\)', source)
    states = []
    for match in re.finditer(r"\bState\s*\{", source[states_start:states_end]):
        absolute_start = states_start + match.start()
        brace = source.index("{", absolute_start)
        block, _ = _balanced_block(source, brace)
        name_match = re.search(r'\bname\s*=\s*"([^"]+)"', block)
        if not name_match:
            continue
        name = name_match.group(1)
        tags_match = re.search(r"\btags\s*=\s*\{([^{}]*)\}", block, re.S)
        tags = re.findall(r'"([^"]+)"', tags_match.group(1)) if tags_match else []
        transitions = []
        event_ranges = []
        for event in re.finditer(r'EventHandler\s*\(\s*"([^"]+)"\s*,\s*function', block):
            event_ranges.append((event.start(), event.group(1)))
        timeout = re.search(r"\bontimeout\s*=\s*function\b", block)
        for transition in re.finditer(r'GoToState\s*\(\s*"([^"]+)"', block):
            trigger = "enter/update/timeline"
            containing_events = [event for event in event_ranges if event[0] < transition.start()]
            if timeout and timeout.start() < transition.start() and not any(
                timeout.start() < event[0] < transition.start() for event in event_ranges
            ):
                trigger = "timeout"
            elif containing_events:
                trigger = containing_events[-1][1]
            transitions.append({
                "target": transition.group(1),
                "trigger": trigger,
                "line": source.count("\n", 0, brace + transition.start()) + 1,
            })
        unique_transitions = []
        seen = set()
        for transition in transitions:
            key = (transition["target"], transition["trigger"], transition["line"])
            if key not in seen:
                seen.add(key)
                unique_transitions.append(transition)
        states.append({
            "name": name,
            "tags": tags,
            "line": source.count("\n", 0, absolute_start) + 1,
            "animations": _animation_calls(block, brace, source),
            "transitions": unique_transitions,
        })
    global_events = []
    events_start = source.index("local events =")
    events_block = source[events_start:states_start]
    event_matches = list(re.finditer(r'EventHandler\s*\(\s*"([^"]+)"\s*,\s*function', events_block))
    for index, event in enumerate(event_matches):
        end = event_matches[index + 1].start() if index + 1 < len(event_matches) else len(events_block)
        block = events_block[event.start():end]
        transitions = [{
            "target": transition.group(1),
            "trigger": event.group(1),
            "line": source.count("\n", 0, events_start + event.start() + transition.start()) + 1,
            "conditional": True,
        } for transition in re.finditer(r'GoToState\s*\(\s*"([^"]+)"', block)]
        global_events.append({"name": event.group(1), "transitions": transitions})
    return {
        "name": graph_name.group(1) if graph_name else Path(source_name).stem,
        "initial": initial.group(1) if initial else "init",
        "source": source_name,
        "execution": "static_graph",
        "states": states,
        "global_events": global_events,
    }
