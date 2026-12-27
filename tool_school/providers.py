"""Extract ordered function requests from one recorded, non-streaming response."""

import json

from . import data, evaluation


def _require(ok, message="invalid response structure"):
    if not ok:
        raise ValueError(message)


def _object(value):
    _require(isinstance(value, dict))
    _require(value.get("error") is None and value.get("incomplete_details") is None
             and value.get("status", "completed") == "completed", "incomplete response")
    return value


def _blocks(value):
    _require(isinstance(value, list))
    return [_object(item) for item in value]


def _call(item, *, native=False):
    name = item.get("name")
    _require(isinstance(name, str) and bool(name.strip()), "invalid function name")
    data._check_json(name)
    args = item.get("input" if native else "arguments")
    try:
        if native:
            # Reject Python-only values and detach nested inputs from the trace.
            data._check_json(args)
            args = json.dumps(args, allow_nan=False)
        _require(isinstance(args, str))
        arguments = evaluation.parse(args)
        data._check_json(arguments)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("invalid function arguments") from None
    return {"name": name, "arguments": arguments}


def _finish(envelope, key, expected):
    _require(envelope.get(key, expected) == expected, "incomplete or inconsistent finish")


def _chat(message):
    _object(message)
    _require(message.get("role", "assistant") == "assistant" and "type" not in message)
    _require(message.get("function_call") is None and "delta" not in message
             and "output" not in message and "choices" not in message, "unsupported assistant message")
    text = message.get("content")
    refusal = message.get("refusal")
    _require(text is None or isinstance(text, str))
    _require(refusal is None or isinstance(refusal, str))
    calls = []
    if message.get("tool_calls") is not None:
        for item in _blocks(message["tool_calls"]):
            _require(item.get("type") == "function", "unsupported tool type")
            calls.append(_call(_object(item.get("function"))))
    _require(calls or text or refusal, "empty assistant message")
    _finish(message, "finish_reason", "tool_calls" if calls else "stop")
    return calls


def _responses(response):
    _require(response.get("object", "response") == "response" and "type" not in response)
    items = _blocks(response["output"])
    calls = []
    answer = False
    for item in items:
        kind = item.get("type")
        if kind == "function_call":
            calls.append(_call(item))
        elif kind == "message":
            _require(item.get("role", "assistant") == "assistant")
            for block in _blocks(item.get("content")):
                _require(isinstance(block.get("type"), str))
                field = {"output_text": "text", "refusal": "refusal"}.get(block.get("type"))
                _require(field and isinstance(block.get(field), str), "unsupported output content")
                answer = True
        elif kind != "reasoning":
            raise ValueError("unsupported output item")
    _require(calls or answer, "empty response output")
    return calls


def _anthropic(response):
    _require(response.get("type", "message") == "message"
             and response.get("role", "assistant") == "assistant")
    calls = []
    answer = False
    for block in _blocks(response["content"]):
        kind = block.get("type")
        if kind == "tool_use":
            calls.append(_call(block, native=True))
        elif kind == "text":
            _require(isinstance(block.get("text"), str))
            answer = True
        elif kind not in ("thinking", "redacted_thinking"):
            raise ValueError("unsupported content block")
    _require(calls or answer, "empty message content")
    _finish(response, "stop_reason", "tool_use" if calls else "end_turn")
    return calls


def extract(response: dict) -> list:
    """Return calls or an empty list for a completed answer. Never invoke tools."""
    _object(response)
    _require(response.get("function_call") is None and "delta" not in response,
             "unsupported response format")
    chat = "tool_calls" in response or isinstance(response.get("content"), str) or "refusal" in response
    anthropic = isinstance(response.get("content"), list)
    _require(sum(("choices" in response, "output" in response, chat, anthropic)) == 1,
             "ambiguous or unsupported response")
    _require(anthropic or "stop_reason" not in response, "inconsistent response format")
    _require(chat or "finish_reason" not in response, "inconsistent response format")
    if "choices" in response:
        _require(response.get("object", "chat.completion") == "chat.completion" and "type" not in response)
        choices = _blocks(response["choices"])
        _require(len(choices) == 1, "expected exactly one choice")
        choice = choices[0]
        index = choice.get("index", 0)
        _require("delta" not in choice and type(index) is int and index == 0)
        calls = _chat(choice.get("message"))
        _finish(choice, "finish_reason", "tool_calls" if calls else "stop")
        return calls
    if "output" in response:
        return _responses(response)
    if anthropic:
        return _anthropic(response)
    _require(response.get("role") == "assistant" or "tool_calls" in response)
    return _chat(response)
