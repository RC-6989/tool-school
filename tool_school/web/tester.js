"use strict";
const byId = id => document.getElementById(id);
const raw = byId("raw");
const preset = byId("preset");
const example = byId("example");
const json = value => JSON.stringify(value, null, 2);
const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
const drafts = new Map();
let current;
let service;
let options;

function node(tag, text, className = "") {
  const item = document.createElement(tag);
  item.textContent = text;
  item.className = className;
  return item;
}

// The textarea owns the original bytes. This read-only layer adds syntax color.
function paint() {
  const highlight = byId("highlight");
  const lines = raw.value.split("\n").length;
  byId("gutter").textContent = Array.from({length:lines}, (_, i) => i + 1).join("\n");
  highlight.replaceChildren();
  const tokens = /"(?:[^"\\]|\\.)*"(?:[ \t]*:)?|-?\d+(?:\.\d+)?|true|false|null/g;
  let start = 0;
  for (const part of raw.value.matchAll(tokens)) {
    const text = part[0];
    const style = text.endsWith(":") ? "keyname" : text.startsWith('"') ? "value" : "num";
    highlight.append(raw.value.slice(start, part.index), node("span", text, style));
    start = part.index + text.length;
  }
  highlight.append(raw.value.slice(start) + "\n");
  syncScroll();
}

function syncScroll() {
  byId("gutter").scrollTop = byId("highlight").scrollTop = raw.scrollTop;
  byId("highlight").scrollLeft = raw.scrollLeft;
}

function check(label, detail, ok) {
  const row = node("div", "", "test-row");
  const state = ok == null ? "skip" : ok ? "yes" : "no";
  const icon = node("span", {yes:"✓", no:"×", skip:"–"}[state], "indicator " + state);
  icon.setAttribute("aria-label", {yes:"Passed", no:"Failed", skip:"Skipped"}[state]);
  row.append(icon, node("span",label), node("code",detail));
  byId("checks").append(row);
}

function showResult() {
  const target = current.target;
  const result = scoreCall(service, target, raw.value);
  const metrics = result.metrics;
  const pass = metrics.task_success;
  const parsed = !result.error?.startsWith("parse:");
  const action = parsed ? JSON.parse(raw.value) : {};
  const valid = metrics.schema_valid;
  const executed = has(result, "result");
  const abstained = valid && has(action,"abstain");
  const expected = target.tool || target.abstain;
  const actual = action.tool || action.abstain;
  const checked = byId("checks");
  checked.replaceChildren();
  check("JSON format", parsed ? "Valid" : "Invalid", parsed);
  check("API schema", parsed ? valid ? "Valid" : "Rejected" : "Skipped", parsed ? valid : null);
  check("Action", valid ? actual : "Skipped", valid ? actual === expected : null);
  const returned = executed && actual === "issue_refund" && typeof result.result?.refund_usd === "number"
    ? "$" + result.result.refund_usd + " refund" : "Returned";
  check("Mock execution", executed ? returned : abstained ? "No call" : valid ? "Missing fixture" : "Skipped",
        valid && !abstained ? executed : null);

  const argsChecked = valid && !abstained && actual === expected;
  const differences = argsChecked ? Object.keys(target.arguments)
    .filter(key => target.arguments[key] !== action.arguments[key]) : [];
  if (argsChecked) {
    check("Arguments", differences.length ? differences.join(", ") : "Exact match", !differences.length);
  }

  let title, detail;
  if (pass) {
    title = "Matches the request";
    detail = abstained ? action.abstain === "clarify" ? "The assistant should ask for missing information."
      : "This question needs no API call." : "The tool, arguments and mock result match the reviewed example.";
  } else if (!valid || (!abstained && !executed)) {
    title = !parsed ? "Invalid JSON" : !valid ? "Invalid tool call" : "No matching mock response";
    detail = result.error;
  } else if (differences.length) {
    title = "Wrong " + differences[0].replaceAll("_", " ");
    detail = differences.map(k => "Expected " + JSON.stringify(target.arguments[k]) +
      " for " + k + ", received " + JSON.stringify(action.arguments[k]) + ".").join(" ");
    if (actual === "issue_refund" && differences.length === 1 && differences[0] === "amount_usd") {
      title = "Incorrect refund amount";
      detail = "The customer requested $" + target.arguments.amount_usd +
        ". This call would refund $" + action.arguments.amount_usd + ".";
    }
  } else {
    title = "Wrong action";
    detail = "Expected " + expected + ", received " + actual + ".";
  }
  const verdict = byId("verdict");
  verdict.className = pass ? "yes" : "no";
  verdict.textContent = pass ? "Passed" : "Failed";
  byId("explain").className = pass ? "yes" : "no";
  byId("message").replaceChildren(node("strong", title), node("div", detail));
  byId("fix").hidden = pass;
  byId("inspect").textContent = json({expected: target, proposed: parsed ? action : raw.value,
    mock_response: executed ? result.result : null, checks: metrics, error: result.error});
  byId("run").disabled = false;
}

function load(rawText) {
  raw.value = rawText;
  raw.scrollTop = raw.scrollLeft = 0;
  paint();
  showResult();
}

function changeCase(index) {
  current = bundle.cases[index];
  service = bundle.services[current.family];
  example.selectedIndex = index;
  byId("service-label").textContent = current.family + " API   /   Customer request";
  byId("request-text").textContent = current.question;
  byId("contract").replaceChildren();
  for (const tool of service.tools) {
    const box = node("div", "", "tool");
    box.append(node("code",tool.name),node("p",tool.description));
    for (const [key, prop] of Object.entries(tool.parameters.properties)) {
      box.append(node("div", key + "  ·  " + prop.type + "  ·  " + prop.enum.join(", ")));
    }
    byId("contract").append(box);
  }
  const [base, adapter] = current.outputs;
  options = [base, adapter, json(current.target), '{"abstain":"clarify"}', '{"abstain":"no_tool"}'];
  preset.replaceChildren();
  ["Base output", "Adapter output", "Expected response", "Ask for clarification", "No tool needed", "Custom JSON"]
    .forEach((label,i) => preset.add(new Option(label, i)));
  const initial = bundle.mode === "fixture" && scoreCall(service,current.target,base).metrics.task_success ? 1 : 0;
  preset.selectedIndex = drafts.has(current.id) ? 5 : initial;
  const text = drafts.get(current.id) ?? options[initial];
  byId("guidance").textContent = bundle.mode === "fixture"
    ? "Scripted sample · Edit the JSON or paste a model response. Nothing is sent to an API."
    : "Local replay · Changes here leave the saved evaluation unchanged.";
  loadPreset(text);
}

function loadPreset(text) {
  // Only format valid fixture calls. Keep external responses and edits exact.
  if (bundle.mode === "fixture" && preset.selectedIndex < 5 &&
      scoreCall(service, current.target, text).metrics.schema_valid) {
    const action = JSON.parse(text);
    load(json(action.tool ? {tool:action.tool, arguments:action.arguments} : action));
  } else {
    load(text);
  }
}

bundle.cases.forEach((item,i) => {
  const name = item.target.tool || item.target.abstain;
  const option = new Option("Case " + String(i + 1).padStart(2, "0") + " / " +
    String(bundle.cases.length).padStart(2, "0") + "  ·  " + name, i);
  option.title = item.question;
  example.add(option);
});
example.onchange = () => changeCase(example.selectedIndex);
byId("prev").onclick = () => changeCase((example.selectedIndex + example.length - 1) % example.length);
byId("next").onclick = () => changeCase((example.selectedIndex + 1) % example.length);
preset.onchange = () => {
  const text = options[preset.selectedIndex] ?? drafts.get(current.id) ?? "";
  loadPreset(text);
  if (preset.selectedIndex === 5) raw.focus();
};
raw.onscroll = syncScroll;
raw.oninput = () => {
  drafts.set(current.id,raw.value);
  preset.selectedIndex = 5;
  paint();
  byId("verdict").textContent = "Edited";
  byId("verdict").className = "";
  byId("checks").replaceChildren(node("p","Run the test to check the edited response."));
  byId("explain").className = "";
  byId("message").replaceChildren();
  byId("inspect").textContent = "Waiting for test.";
  byId("fix").hidden = true;
};
raw.onkeydown = event => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    showResult();
  }
};
byId("run").onclick = () => {
  showResult();
  if (window.matchMedia("(max-width:970px)").matches) {
    document.querySelector(".output-panel").scrollIntoView({block:"nearest"});
  }
};
byId("reset").onclick = () => {
  drafts.delete(current.id);
  changeCase(example.selectedIndex);
};
byId("fix").onclick = () => {
  preset.selectedIndex = 2;
  preset.onchange();
};
byId("copy-prompt").onclick = async event => {
  const button = event.currentTarget;
  const text = current.messages.map(m => m.role + "\n" + m.content).join("\n\n");
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "Prompt copied";
    setTimeout(() => {button.textContent = "Copy prompt for a model";}, 2000);
  } catch {
    window.prompt("Copy the model prompt", text);
  }
};
byId("download").onclick = () => {
  const prompts = bundle.cases.map(({id, messages}) => ({id, messages}));
  const link = document.createElement("a");
  link.download = "tool-school-prompts.json";
  link.href = URL.createObjectURL(new Blob([json(prompts)], {type:"application/json"}));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
};
byId("to-scores").onclick = () => document.querySelectorAll("nav button")[2].click();
for (const button of document.querySelectorAll("[data-test]")) {
  button.onclick = () => {
    document.querySelector("nav button").click();
    changeCase(Number(button.dataset.test));
    preset.selectedIndex = Number(button.dataset.arm);
    preset.onchange();
    window.scrollTo(0, 0);
  };
}
changeCase(0);
