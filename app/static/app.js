import { h, money, percent, compact, when, api, quiet } from "/static/common.js";

const $ = (id) => document.getElementById(id);
const filters = { days: "30", computer: "", session: "", mode: "runs", none: "1", ...JSON.parse(localStorage.filters || "{}") };
const open = new Set();
let data;

const NONE = "No skill";
const color = (skill, slot) => skill === null ? "var(--none)" : slot ? `var(--slot-${slot})` : "var(--other)";

// Parts of the whole: skills that own a colour, then one grey part for the rest, then usage outside any skill.
// Coloured parts stay in colour order, because that order was checked for colour-blind readers.
function parts() {
  const shown = data.skills.filter((s) => s.cost > 0 && (filters.none === "1" || s.skill !== null));
  const total = shown.reduce((sum, s) => sum + s.cost, 0);
  const own = shown.filter((s) => s.skill !== null && s.slot && s.cost / total >= 0.01).sort((a, b) => a.slot - b.slot);
  const rest = shown.filter((s) => s.skill !== null && !own.includes(s)), none = shown.find((s) => s.skill === null);
  const out = own.map((s) => ({ name: s.skill, skills: [s.skill], fill: color(s.skill, s.slot), slot: s.slot, cost: s.cost }));
  if (rest.length === 1) out.push({ name: rest[0].skill, skills: [rest[0].skill], fill: color(rest[0].skill, rest[0].slot), slot: rest[0].slot, cost: rest[0].cost });
  else if (rest.length) out.push({ name: `${rest.length} smaller skills`, skills: rest.map((s) => s.skill), fill: "var(--other)", cost: rest.reduce((sum, s) => sum + s.cost, 0) });
  if (none) out.push({ name: NONE, skills: [null], fill: "var(--none)", cost: none.cost });
  return { total, list: out.map((p) => ({ ...p, share: p.cost / total })) };
}

const ink = (part) => part.name === NONE ? "var(--on-none)" : part.slot === 4 ? "#0b0b0b" : "#ffffff";

function tip(node, lines) {
  const show = (event) => {
    const box = $("tip"), at = node.getBoundingClientRect();
    box.replaceChildren(...lines().map(([value, label, fill]) => h("div", { class: "flex items-center gap-2" },
      fill && h("span", { class: "w-3 h-0.5 shrink-0", style: { background: fill } }), h("strong", {}, value), h("span", { class: "text-quiet" }, label))));
    box.hidden = false;
    const x = event.clientX || at.left + at.width / 2, y = event.clientY || at.top;
    box.style.left = Math.max(8, Math.min(x + 12, innerWidth - box.offsetWidth - 8)) + "px";
    box.style.top = (y - box.offsetHeight - 12 < 8 ? y + 20 : y - box.offsetHeight - 12) + "px";
  };
  for (const name of ["pointermove", "focus"]) node.addEventListener(name, show);
  for (const name of ["pointerleave", "blur"]) node.addEventListener(name, () => { $("tip").hidden = true; });
  return node;
}

function drawSummary({ total, list }) {
  $("total").textContent = money(total);
  const sum = (field) => data.skills.filter((s) => filters.none === "1" || s.skill !== null).reduce((n, s) => n + s[field], 0);
  $("totals").textContent = `${sum("requests").toLocaleString("en-US")} requests · ${compact(sum("input") + sum("cache_write") + sum("cache_read"))} tokens in · ${compact(sum("output"))} out`;
  $("bar").replaceChildren(...list.map((p) => {
    const block = tip(h("div", { class: "fill h-7 rounded min-w-[3px] flex items-center text-xs font-semibold hover:brightness-110", tabindex: "0", role: "img",
      "aria-label": `${p.name}: ${percent(p.share)}, ${money(p.cost)}`, style: { background: p.fill, color: ink(p), "flex": `${p.share} 1 0px` } }),
      () => [[`${percent(p.share)} · ${money(p.cost)}`, p.name, p.fill]]);
    return block;
  }));
  // Print a share inside its block only where it fits.
  [...$("bar").children].forEach((block, i) => {
    const text = Math.round(list[i].share * 100) + "%";
    if (block.offsetWidth > text.length * 8 + 12) block.append(h("span", { class: "pl-1.5" }, text));
  });
  $("key").replaceChildren(...list.map((p) => h("li", { class: "flex items-baseline gap-2 min-w-0" },
    h("span", { class: "swatch fill self-center", style: { background: p.fill } }), h("span", { class: "truncate", title: p.skills.map((s) => s ?? NONE).join(", ") }, p.name),
    h("span", { class: "ml-auto num text-quiet" }, percent(p.share)), h("span", { class: "num w-18 font-medium" }, money(p.cost)))));
}

function drawSkills(total) {
  const rows = data.skills.filter((s) => filters.none === "1" || s.skill !== null), top = Math.max(...rows.map((s) => s.cost), 0.0001);
  const bar = (cost, fill, size) => h("div", { class: `bg-track rounded-r w-full ${size}` },
    h("div", { class: "fill h-full rounded-r", style: { width: `${Math.max(cost / top * 100, cost ? 0.5 : 0)}%`, background: fill } }));
  $("skills").replaceChildren(...rows.map((s) => {
    const name = s.skill ?? NONE, fill = color(s.skill, s.slot);
    const row = h("details", { class: "border-t border-line first:border-0 group", open: open.has(name) },
      h("summary", { class: "list-none py-3 grid grid-cols-[1rem_minmax(0,1fr)_auto] sm:grid-cols-[1rem_14rem_minmax(0,1fr)_4rem_5rem] gap-x-3 gap-y-2 items-center rounded hover:bg-track/50" },
        h("span", { class: "text-quiet text-xs transition-transform group-open:rotate-90", "aria-hidden": "true" }, "▶"),
        h("span", { class: "flex items-center gap-2 min-w-0" }, h("span", { class: "swatch fill", style: { background: fill } }), h("span", { class: "truncate font-medium", title: name }, name)),
        h("span", { class: "col-span-3 row-start-2 sm:col-span-1 sm:row-start-auto" }, bar(s.cost, fill, "h-3")),
        h("span", { class: "num text-quiet hidden sm:block" }, percent(total ? s.cost / total : 0)), h("span", { class: "num font-medium" }, money(s.cost))),
      h("div", { class: "pl-7 pb-4 text-sm" },
        h("p", { class: "text-quiet mb-2" }, `${percent(total ? s.cost / total : 0)} of the total · ${s.requests.toLocaleString("en-US")} requests · last used ${when(s.last_used)}`),
        ...s.computers.map((c) => h("div", { class: "grid grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[14rem_minmax(0,1fr)_4rem_5rem] gap-x-3 items-center py-1" },
          h("span", { class: "truncate" }, c.name), h("span", { class: "hidden sm:block" }, bar(c.cost, fill, "h-2")),
          h("span", { class: "num text-quiet hidden sm:block" }, percent(s.cost ? c.cost / s.cost : 0)), h("span", { class: "num" }, money(c.cost))))));
    row.addEventListener("toggle", () => row.open ? open.add(name) : open.delete(name));
    return row;
  }));
}

function drawDays({ list }) {
  const first = data.since && data.daily.length ? data.since : data.daily[0]?.day, days = [];
  if (first) for (let d = new Date(first + "T12:00Z"); d.toISOString().slice(0, 10) <= data.today; d.setUTCDate(d.getUTCDate() + 1)) days.push(d.toISOString().slice(0, 10));
  const step = Math.ceil(days.length / 92) || 1, groups = [];  // long ranges: several days per column
  for (let i = 0; i < days.length; i += step) groups.push(days.slice(i, i + step));
  const label = (g) => { const f = (d) => new Date(d + "T12:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" }); return g.length > 1 ? `${f(g[0])} – ${f(g.at(-1))}` : f(g[0]); };
  const table = groups.map((g) => list.map((p) => data.daily.filter((d) => g.includes(d.day) && p.skills.includes(d.skill)).reduce((n, d) => n + d.cost, 0)));
  const sums = table.map((row) => row.reduce((a, b) => a + b, 0)), max = Math.max(...sums, 0.01);
  const unit = [1, 2, 2.5, 5, 10].map((m) => m * 10 ** Math.floor(Math.log10(max / 3))).find((u) => max / u <= 4), ticks = [];
  for (let t = 0; t < max + unit; t += unit) ticks.push(t);
  $("days").replaceChildren();  // an old, wider chart would otherwise stop the page from shrinking
  const width = $("days").clientWidth, left = 48, height = 200, foot = 24, peak = ticks.at(-1), slot = (width - left) / (groups.length || 1), wide = Math.min(24, Math.max(slot - 2, 1));
  const y = (v) => 8 + (height - 8) * (1 - v / peak);
  const svg = h("svg", { width, height: height + foot, role: "img", "aria-label": "Cost per day by skill. The same numbers are in the table below." },
    ...ticks.map((t) => h("g", {}, h("line", { x1: left, x2: width, y1: y(t), y2: y(t), style: { stroke: t ? "var(--line)" : "var(--axis)" } }),
      h("text", { x: left - 8, y: y(t) + 4, "text-anchor": "end", class: "text-xs tabular-nums", style: { fill: "var(--quiet)" } }, "$" + t.toFixed(unit < 0.1 ? 3 : unit % 1 ? 2 : 0)))));
  const every = Math.ceil(64 / slot);
  groups.forEach((g, i) => {
    const x = left + slot * i + (slot - wide) / 2, column = h("g", { tabindex: sums[i] ? "0" : null, class: "hover:brightness-110" });
    column.append(h("rect", { x: left + slot * i, y: 0, width: slot, height, fill: "transparent" }));
    const tall = table[i].map((cost, n) => [cost, n]).filter(([cost]) => cost > 0);
    let base = y(0);
    tall.forEach(([cost, n], at) => {
      const size = (height - 8) * cost / peak, last = at === tall.length - 1, drawn = Math.max(size - (last ? 0 : 2), 0.5), r = last ? Math.min(4, wide / 2, drawn) : 0, t = base - drawn;
      column.append(h("path", { class: "fill", d: `M${x},${base}V${t + r}q0,${-r} ${r},${-r}h${wide - 2 * r}q${r},0 ${r},${r}V${base}z`, style: { fill: list[n].fill } }));
      base -= size;
    });
    if (sums[i]) tip(column, () => [[money(sums[i]), label(g)], ...table[i].map((c, n) => [money(c), list[n].name, list[n].fill, c]).filter((r) => r[3]).reverse()]);
    svg.append(column);
    if (i % every === 0 && left + slot * i + 40 < width) svg.append(h("text", { x: left + slot * i + slot / 2, y: height + 18, "text-anchor": "middle", class: "text-xs", style: { fill: "var(--quiet)" } }, label([g[0]])));
  });
  $("days").replaceChildren(svg);
  $("days-table").replaceChildren(h("thead", {}, h("tr", {}, h("th", {}, "Day"), ...list.map((p) => h("th", { class: "num" }, p.name)), h("th", { class: "num" }, "Total"))),
    h("tbody", {}, ...groups.map((g, i) => [g, i]).filter(([, i]) => sums[i]).reverse().map(([g, i]) => h("tr", { class: "border-t border-line" }, h("td", { class: "whitespace-nowrap" }, label(g)),
      ...table[i].map((c) => h("td", { class: "num" }, c ? money(c) : "–")), h("td", { class: "num font-medium" }, money(sums[i]))))));
}

function drawRuns() {
  $("runs-card").hidden = !data.runs.length;
  const head = ["Started", "Task", "Skill", "Computer", "Model"], numbers = ["Cache write", "Cache read", "Output", "Skill label only", "Whole run", "Claude’s total"];
  $("runs").replaceChildren(h("thead", {}, h("tr", {}, ...head.map((t) => h("th", {}, t)), ...numbers.map((t) => h("th", { class: "num" }, t)))),
    h("tbody", {}, ...data.runs.map((r) => h("tr", { class: "border-t border-line" }, ...[when(r.started), r.task, r.skill ?? NONE, r.computer, r.models.map((m) => m.replace("claude-", "")).join(", ")].map((t) => h("td", { class: "whitespace-nowrap" }, t)),
      ...[compact(r.cache_write), compact(r.cache_read), compact(r.output), money(r.labelled)].map((t) => h("td", { class: "num text-quiet" }, t)),
      h("td", { class: "num font-medium" }, money(r.cost)), h("td", { class: "num text-quiet" }, r.claude_total == null ? "–" : money(r.claude_total))))));
}

function options(id, list, value) {
  $(id).replaceChildren(...list.map(([v, text]) => h("option", { value: v, selected: v === value }, text)));
}

function draw() {
  const all = parts(), empty = !all.list.length;
  $("empty").hidden = !empty;
  $("content").hidden = empty;
  options("computer", [["", "All computers"], ...data.computers.map((c) => [c.id, c.name])], filters.computer);
  options("session", [["", "All sessions"], ...data.sessions.map((s) => [s, s])], filters.session);
  $("session").hidden = !data.sessions.length;
  $("updated").textContent = data.updated ? `Updated ${when(data.updated)}` : "No data yet";
  const notes = data.computers.filter(quiet).map((c) => `${c.name} hasn’t reported since ${when(c.last_seen)}.`);
  if (data.unpriced.length) notes.push(`No price for ${data.unpriced.join(", ")}, so its tokens count as $0. Add it to the prices table.`);
  $("notes").replaceChildren(...notes.map((n) => h("p", { class: "card border-l-4 py-3 sm:py-3 text-sm", style: { "border-left-color": "var(--warn)" } }, "⚠ " + n)));
  if (empty) return;
  drawDays(all);
  drawSummary(all);
  drawSkills(all.total);
  drawRuns();
}

async function refresh() {
  localStorage.filters = JSON.stringify(filters);
  $("main").style.opacity = data ? 0.6 : 1;
  try {
    data = await api("/api/usage?" + new URLSearchParams({ ...filters, tz: Intl.DateTimeFormat().resolvedOptions().timeZone }));
    $("failed").hidden = true;
    draw();
  } catch (error) {
    $("failed").hidden = false;
    $("failed").textContent = `Couldn’t load the latest numbers: ${error.message}`;
  }
  $("main").style.opacity = 1;
}

for (const id of ["days-filter", "computer", "session", "mode"]) {
  const key = id === "days-filter" ? "days" : id;
  if (id === "days-filter" || id === "mode") $(id).value = filters[key];
  $(id).addEventListener("change", (event) => { filters[key] = event.target.value; refresh(); });
}
$("none").checked = filters.none === "1";
$("none").addEventListener("change", (event) => { filters.none = event.target.checked ? "1" : "0"; localStorage.filters = JSON.stringify(filters); draw(); });
let timer;
addEventListener("resize", () => { clearTimeout(timer); timer = setTimeout(() => data && draw(), 150); });
setInterval(() => { if (!document.hidden) refresh(); }, 60_000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();
