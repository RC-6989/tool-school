"""Reusable input validation for agent applications. Never dispatch a tool."""
from copy import deepcopy
from pathlib import Path

from . import contracts, data, openapi, providers


def _parse_tool(entry):
    if not isinstance(entry, dict) or entry.get("type", "function") != "function":
        raise ValueError("expected a function definition")
    fn = entry.get("function", entry)
    if not isinstance(fn, dict) or (fn is not entry and entry.get("type") != "function"):
        raise ValueError("invalid nested function definition")
    name = fn.get("name")
    if not isinstance(name, str) or not name.strip() or name != name.strip() or not name.isprintable():
        raise ValueError("invalid tool name")
    fields = fn.keys() & {"parameters", "input_schema", "inputSchema"}
    if len(fields) != 1:
        raise ValueError("expected exactly one of parameters, input_schema or inputSchema")
    schema = fn[fields.pop()]
    if not isinstance(schema, dict):
        raise ValueError("expected an input schema object")
    # Imported function parameters are already shaped as the agent sees them.
    # Do not wrap them in OpenAPI's path/query/body groups.
    root = {k: v for k, v in schema.items() if k not in ("$defs", "definitions")}
    defs = {}
    parameters = contracts.normalize(openapi._resolve(schema, root, [50000], definitions=defs))
    if parameters.get("type") != "object":
        raise ValueError("tool parameters must declare an object")
    if defs:
        parameters["$defs"] = {k: contracts.normalize(v) for k, v in defs.items()}
    description = fn.get("description", "")
    if not isinstance(description, str):
        raise ValueError("invalid function description")
    return name, dict(parameters=parameters, description=description)


class Toolset:
    """Compile an allowlist once. Validate completed calls without making requests."""

    def __init__(self, definitions):
        if not isinstance(definitions, list) or not definitions:
            raise ValueError("expected a nonempty list of function definitions")
        data._check_json(definitions)
        self._tools = {}
        for entry in definitions:
            name, tool = _parse_tool(entry)
            if name in self._tools:
                raise ValueError("duplicate tool name")
            self._tools[name] = tool

    @classmethod
    def from_openapi(cls, path, operations, *, fail_on_warning=False):
        if isinstance(operations, str):
            raise ValueError("supply a list of operation IDs")
        instance = cls.__new__(cls)
        instance._tools = openapi.compile_tools(openapi.load(Path(path)), list(operations))
        if fail_on_warning and instance.warnings:
            raise ValueError("input schema warnings: inspect with catalog --check")
        return instance

    @property
    def warnings(self):
        return {name: deepcopy(tool["warnings"]) for name, tool in self._tools.items() if tool.get("warnings")}

    @property
    def names(self):
        return tuple(self._tools)

    def definitions(self, target="responses"):
        """Return detached tool definitions suitable for the requested client format."""
        return deepcopy(openapi.definitions(self._tools, target))

    def validate(self, name, arguments):
        """Raise ValueError on any unlisted tool or invalid arguments."""
        if not isinstance(name, str) or name not in self._tools:
            raise ValueError("unknown tool")
        if not isinstance(arguments, dict):
            raise ValueError("expected an argument object")
        data._check_json(arguments)
        contracts.validate(self._tools[name]["parameters"], arguments)

    def validate_response(self, response, *, require_call=False, max_calls=None):
        """Return normalized calls only if every call in a completed response passes."""
        if max_calls is not None and (type(max_calls) is not int or max_calls < 0):
            raise ValueError("max_calls must be a nonnegative integer")
        calls = providers.extract(response)
        if require_call and not calls:
            raise ValueError("a tool call is required")
        if max_calls is not None and len(calls) > max_calls:
            raise ValueError("too many tool calls")
        for index, call in enumerate(calls):
            try:
                self.validate(call["name"], call["arguments"])
            except ValueError as exc:
                raise ValueError(f"call {index}: {exc}") from None
        return calls
