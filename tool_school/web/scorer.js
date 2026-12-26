"use strict";

// Score a single prediction against a previously validated v1 service.
function scoreCall(service, target, raw) {
  const own = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
  const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const keys = (value, names) => object(value) && Object.keys(value).length === names.length &&
    names.every(name => own(value, name));
  const check = (condition, message) => {
    if (!condition) throw new Error(message);
  };

  function parse() {
    // Let the native parser enforce syntax before inspecting original tokens.
    // JSON.parse alone drops duplicate keys and makes 31.0 indistinguishable from 31.
    const parsed = JSON.parse(raw);
    const scopes = [];
    const tokens = /"(?:[^"\\]|\\.)*"(?:\s*:)?|[{}]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
    const checked = raw.replace(tokens, token => {
      if (token === "{") {
        scopes.push(new Set());
      } else if (token === "}") {
        scopes.pop();
      } else if (token.startsWith('"')) {
        if (token.endsWith(":")) {
          const key = JSON.parse(token.slice(0, -1));
          const scope = scopes[scopes.length - 1];
          check(!scope.has(key), "duplicate JSON key");
          scope.add(key);
        }
      } else if (/[.eE]/.test(token)) {
        check(Number.isFinite(Number(token)), "non-finite number");
        // No v1 action permits null or a float. Keep these schema errors.
        return "null";
      }
      return token;
    });
    check(object(parsed), "expected a JSON object");
    return checked === raw ? parsed : JSON.parse(checked);
  }

  const call = own(target, "tool");
  const metrics = {
    tool_choice: call ? false : null, arguments: call ? false : null,
    schema_valid: false, abstention: call ? null : false, task_success: false
  };
  const record = {metrics, raw, error: null};
  let stage = "parse";
  try {
    const action = parse();
    if (call) metrics.tool_choice = action.tool === target.tool;
    stage = "schema";
    if (keys(action, ["abstain"]) && ["clarify", "no_tool"].includes(action.abstain)) {
      metrics.schema_valid = true;
      if (!call) metrics.abstention = metrics.task_success = action.abstain === target.abstain;
    } else {
      check(keys(action, ["tool", "arguments"]), "expected tool and arguments or abstain");
      const tool = service.tools.find(item => item.name === action.tool);
      check(tool, "unknown tool");
      const props = tool.parameters.properties;
      const args = action.arguments;
      check(keys(args, Object.keys(props)), "missing or extra arguments");
      for (const [name, value] of Object.entries(args)) {
        // Refuse unsafe integers rather than matching a rounded enum value.
        const typed = props[name].type === "integer" ? Number.isSafeInteger(value) : typeof value === "string";
        check(typed && props[name].enum.includes(value), "invalid type or value for " + name);
      }
      metrics.schema_valid = true;
      const matches = other => other.tool === action.tool &&
        Object.keys(args).every(name => args[name] === other.arguments[name]);
      if (call) metrics.arguments = matches(target);
      stage = "execution";
      const fixture = service.fixtures.find(item => matches(item.call));
      check(fixture, "no fixture for arguments");
      record.result = JSON.parse(JSON.stringify(fixture.result));
      // Imported fixtures have unique calls, so an exact match resolves to the same result.
      metrics.task_success = call && metrics.arguments;
    }
    if (!metrics.task_success) record.error = "wrong action or mock outcome";
  } catch (error) {
    record.error = stage + ": " + error.message;
  }
  return record;
}
