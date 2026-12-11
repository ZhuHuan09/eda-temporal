"""Select saved evaluator feedback that matches the request actually dispatched."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any


def select_scored_turn(
    records: Sequence[Mapping[str, Any]],
    next_dispatched_messages: list[dict[str, str]] | None,
    feedback: Callable[[Mapping[str, Any]], str],
) -> Mapping[str, Any]:
    """Return the first authenticated score that reproduces the next request.

    The caller authenticates the raw response, request, and scoring receipts.
    Records must be ordered with genuinely scored artifacts before replayed
    copies. Once a request is dispatched, its prefix is authoritative, even
    when a fresh run of the verifier would give slightly different feedback.
    """
    if not records:
        raise ValueError("A saved response requires an associated score")

    first = records[0]
    if any(
        row["raw_sha256"] != first["raw_sha256"]
        or row["messages"] != first["messages"]
        or row["content"] != first["content"]
        for row in records[1:]
    ):
        raise ValueError("Multiple successful replies or request histories for one turn")
    if next_dispatched_messages is None:
        return first

    for row in records:
        expected = [
            *row["messages"],
            {"role": "assistant", "content": row["content"]},
            {"role": "user", "content": feedback(row["score"])},
        ]
        if expected == next_dispatched_messages:
            return row
    raise ValueError("No saved verifier feedback reproduces the dispatched prefix")
