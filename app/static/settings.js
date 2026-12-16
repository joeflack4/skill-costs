import { h, when, api, quiet } from "/static/common.js";

const $ = (id) => document.getElementById(id);

async function change(body) {
  try {
    $("failed").hidden = true;
    const result = await api("/api/settings", body);
    if (result.token) showToken(result.token, body.kind === "telemetry");
    await load();
  } catch (error) {
    $("failed").hidden = false;
    $("failed").textContent = error.message;
  }
}

function showToken(token, telemetry) {
  $("token-box").hidden = false;
  $("token").value = token;
  $("token").type = "password";
  $("token-next").textContent = telemetry ? "Use it as the telemetry export’s Bearer token. See the setup guide’s cloud section."
    : `On that computer, run: python3 collector/skill_costs.py setup --url ${location.origin}`;
  $("token-box").scrollIntoView({ block: "center" });
}

const act = (text, run) => h("button", { class: "button", type: "button", onclick: run }, text);

async function load() {
  const data = await api("/api/settings");
  $("computers").replaceChildren(...data.computers.map((c) => h("li", { class: "border-t border-line first:border-0 py-3 flex flex-wrap items-center gap-2" },
    h("div", { class: "grow min-w-48" }, h("div", { class: "font-medium" }, c.name, c.revoked && h("span", { class: "text-quiet font-normal" }, " (access removed)")),
      h("div", { class: "text-sm text-quiet" }, `${c.kind === "telemetry" ? "Cloud telemetry · " : ""}${c.id} · last reported ${when(c.last_seen)}${quiet(c) ? " ⚠ quiet for over a day" : ""}`)),
    act("Rename", () => { const name = prompt("New name", c.name); if (name?.trim()) change({ action: "rename_computer", id: c.id, name }); }),
    act("New token", () => confirm(`Make a new token for ${c.name}? Its old one stops working.`) && change({ action: "replace_token", id: c.id, kind: c.kind })),
    !c.revoked && act("Remove access", () => confirm(`Stop accepting data from ${c.name}? Its past usage stays.`) && change({ action: "revoke_computer", id: c.id })))));
  const pairs = (id, entries, remove) => $(id).replaceChildren(...entries.map(([from, to]) => h("li", { class: "border-t border-line first:border-0 py-2 flex items-center gap-2" },
    h("span", { class: "grow break-all" }, `${from} → ${to}`), act("Remove", () => change(remove(from))))));
  pairs("aliases", Object.entries(data.aliases), (alias) => ({ action: "delete_alias", alias }));
  pairs("tasks", Object.entries(data.tasks), (task) => ({ action: "delete_task", task }));
  $("known-skills").replaceChildren(...data.known_skills.map((s) => h("option", { value: s })));
  $("known-tasks").replaceChildren(...data.known_tasks.map((s) => h("option", { value: s })));
}

for (const form of document.querySelectorAll("form[data-action]")) form.addEventListener("submit", async (event) => {
  event.preventDefault();
  await change({ action: form.dataset.action, ...Object.fromEntries(new FormData(form)) });
  if ($("failed").hidden) form.reset();
});
$("copy").addEventListener("click", async () => { await navigator.clipboard.writeText($("token").value); $("copy").textContent = "Copied"; setTimeout(() => { $("copy").textContent = "Copy"; }, 2000); });
$("hide").addEventListener("click", () => { $("token").value = ""; $("token-box").hidden = true; });
load();
