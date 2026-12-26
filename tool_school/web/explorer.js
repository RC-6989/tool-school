"use strict";
const cases = [...document.querySelectorAll(".pick")];
const filter = document.querySelector("#filter");

function select(buttons, selected) {
  for (const button of buttons) {
    const active = button === selected;
    button.setAttribute("aria-pressed", String(active));
    document.getElementById(button.getAttribute("aria-controls")).hidden = !active;
  }
}

for (const buttons of [cases, document.querySelectorAll("nav button")]) {
  for (const button of buttons) {
    button.addEventListener("click", () => select(buttons, button));
  }
}

filter.addEventListener("change", () => {
  for (const button of cases) {
    button.hidden = filter.value !== "all" && filter.value !== button.dataset.state;
  }
  const first = cases.find(button => !button.hidden);
  document.getElementById("empty").hidden = Boolean(first);
  select(cases, first);
});
