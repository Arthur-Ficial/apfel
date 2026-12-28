"""Structured message requests must budget for the output schema.

Without the schema, history trimming can consume the space reserved for the
reply or leave a request that overflows at generation time. Check both CLI
entry points here. InputTokensCountTests covers the resulting trim decision.
"""
import pathlib
import re

SOURCES = pathlib.Path(__file__).parents[2] / "Sources"


def check_session_schema(filename, start):
    source = (SOURCES / filename).read_text()
    _, marker, body = source.partition(start)
    assert marker, f"Update the message path marker for {filename}: {start}"
    _, builder, arguments = body.partition("ContextManager.makeSession(")
    assert builder, f"Locate the message session builder in {filename} and update this scan"
    depth = 1
    for index, char in enumerate(arguments):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                break
    assert depth == 0, f"Could not find the end of makeSession in {filename}"
    assert re.search(r"\bresponseSchema:\s*schema\b", arguments[:index]), (
        f"{filename}: pass responseSchema: schema to ContextManager.makeSession "
        "so history trimming includes the output format"
    )


def test_messages_prompt_budgets_for_schema():
    check_session_schema("CLI.swift", "func messagesPrompt(")


def test_batch_messages_budget_for_schema():
    check_session_schema("BatchRunner.swift", "case .messages(")
