"use strict";
{
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = n => n.toLocaleString("en-US");
const plural = (n, word) => `${fmt(n)} ${word}${n === 1 ? "" : "s"}`;
const PER_SIDE = 180;     // nearest people considered on each side...
const SHOWN = 6;          // ...of whom the most read are shown
const LATE_SHOWN = 8;     // late starters, spread across the ages ahead
const MAX_REACH = 12;     // never look further than this many years away

// Calendar days, counted in UTC so daylight saving can't shift them.
const parse = s => {const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ""); return m ? {y: +m[1], m: +m[2], d: +m[3]} : null};
const today = () => {const t = new Date(); return {y: t.getFullYear(), m: t.getMonth() + 1, d: t.getDate()}};
const dn = o => Math.round(Date.UTC(o.y, o.m - 1, o.d) / 864e5);
const addYears = (o, n) => ({y: o.y + n, m: o.m, d: Math.min(o.d, new Date(Date.UTC(o.y + n, o.m, 0)).getUTCDate())});
const ageParts = (b, t) => {let y = t.y - b.y; if (dn(t) < dn(addYears(b, y))) y--; return {y, d: dn(t) - dn(addYears(b, y))}};

const store = {
  get(k) {try {return localStorage.getItem(k)} catch (e) {return null}},
  set(k, v) {try {localStorage.setItem(k, v)} catch (e) {}},
};
const getJSON = url => fetch(url).then(r => r.ok ? r.json() : Promise.reject(new Error(url)));
const files = new Map();
const peopleAt = age => {
  if (!files.has(age)) files.set(age, getJSON(`data/age/${age}.json`).then(ps => ps.map(p => ({
    ...p, age, url: "https://en.wikipedia.org/wiki/" + encodeURIComponent((p.w || p.n).replace(/ /g, "_"))}))).catch(e => {files.delete(age); throw e}));
  return files.get(age);
};

let site = null, latest = 0;

function renderStats(b, t, age, lived) {
  const H = Math.max(1, Math.min(120, parseInt($("horizon").value, 10) || 90));
  const end = dn(addYears(b, H)), left = Math.max(0, end - dn(t)), pct = Math.min(100, lived / (end - dn(b)) * 100);
  const saturday = dn(t) + (6 - new Date(Date.UTC(t.y, t.m - 1, t.d)).getUTCDay()) % 7;
  const weekends = Math.max(0, Math.floor((end - saturday + 6) / 7));
  $("stats").innerHTML = [
    `<div class="stat big"><strong>${plural(age.y, "yr")}, ${plural(age.d, "day")}</strong><span>your age today</span><div class="prog" aria-hidden="true"><div style="width:${pct.toFixed(2)}%"></div></div><span>${pct.toFixed(1)}% of the way to ${H}</span></div>`,
    `<div class="stat"><strong>${fmt(lived)}</strong><span>days lived</span></div>`,
    `<div class="stat"><strong>${fmt(left)}</strong><span>days to ${H}</span></div>`,
    `<div class="stat"><strong>${fmt(weekends)}</strong><span>weekends to ${H}</span></div>`,
    `<div class="stat"><strong>${left ? (100 / left).toFixed(4) + "%" : "N/A"}</strong><span>today's share of the days left</span></div>`,
  ].join("");
}

function renderChart(counts, age) {
  const bins = [...counts.slice(0, 100), counts.slice(100).reduce((a, c) => a + c, 0)];
  const top = Math.max(...bins, 1), mine = Math.min(100, age.y);
  $("hist").innerHTML = bins.map((c, i) => `<i class="${i === mine ? "me" : i > mine ? "f" : ""}" style="height:${(c / top * 100).toFixed(1)}%" title="${c} died at ${i}${i === 100 ? "+" : ""}"></i>`).join("")
    + `<div class="you ${mine > 70 ? "r" : ""}" style="left:${((mine + 0.5) / 101 * 100).toFixed(2)}%"><b>You, ${age.y}</b></div>`;
}

function renderLate(age, field, fieldName) {
  const ahead = site.late.filter(x => x.a >= age.y && (!field || x.f === field));
  const k = Math.min(LATE_SHOWN, ahead.length);
  const show = k < 2 ? ahead : Array.from({length: k}, (_, j) => ahead[Math.round(j * (ahead.length - 1) / (k - 1))]);
  const top = Math.max(100, ...ahead.map(x => x.a)), pos = a => Math.min(100, a / top * 100);
  const within = field ? ` in ${fieldName}` : "";
  $("lbTitle").textContent = ahead.length
    ? `${ahead.length} ${ahead.length === 1 ? "person" : "people"}${within} on our list got going at ${age.y} or later.`
    : `No one${within} on our list started at ${age.y} or later.`;
  $("bloom").innerHTML = show.map(x => {
    const ahead = x.a - age.y;
    return `<div class="row"><div class="who"><a href="${esc(x.src)}">${esc(x.n)}</a><span>${esc(x.w)}, ${x.y}</span></div><div class="track"><div class="past" style="width:${pos(age.y)}%"></div><div class="bar" style="left:${pos(age.y)}%;width:${pos(x.a) - pos(age.y)}%"></div><span class="lab" style="left:calc(${pos(x.a)}% + 8px)">${x.a} <em>${ahead ? "+" + plural(ahead, "yr") : "your age"}</em></span></div></div>`;
  }).join("")
    + (ahead.length > show.length ? `<p class="note">A spread of ${show.length} of the ${ahead.length}. <a href="late-starters/">See them all</a>.</p>` : "")
    + (ahead.length ? "" : `<p class="empty">${field ? "Try another field, or all fields." : "Everyone on our list started younger than you are now. Time to be the example."}</p>`);
}

function card(p, lived) {
  const gap = Math.abs(p.days - lived);
  const rel = gap === 0 ? "your age today" : `${plural(gap, "day")} ${p.days < lived ? "fewer" : "more"} than you`;
  return `<li class="pp"><span class="nm"><a href="${esc(p.url)}">${esc(p.n)}</a>${p.tag ? `<span class="tag">${esc(p.tag)}</span>` : ""}</span><span class="ds">${p.d ? esc(p.d) + " · " : ""}<span class="yr">${esc(p.b.slice(0, 4))}–${esc(p.x.slice(0, 4))}</span></span><span class="ag"><strong>${p.e ? "about " : ""}${p.age} yrs, ${p.extra} d</strong><span>${rel}</span></span></li>`;
}

async function renderPeople(run, age, lived, field, fieldName) {
  const counts = site.counts[field || "all"], last = counts.length - 1, include = $("sens").checked;
  const ok = p => (!field || p.f === field) && (include || !p.tag);
  const near = [], load = async ages => {near.push(...(await Promise.all(ages.map(peopleAt))).flat())};
  // Fetch a year at a time on whichever side still needs people.
  let lo = Math.min(age.y, last), hi = lo;
  await load([lo]);
  const own = [...near];
  const has = side => near.filter(p => ok(p) && (side < 0 ? p.days < lived : p.days >= lived)).length;
  for (;;) {
    const next = [];
    if (has(-1) < PER_SIDE && lo > 0 && age.y - lo < MAX_REACH) next.push(--lo);
    if (has(1) < PER_SIDE && hi < last && hi - age.y < MAX_REACH) next.push(++hi);
    if (!next.length) break;
    await load(next);
    if (run !== latest) return;
  }
  if (run !== latest) return;
  const total = counts.reduce((a, c) => a + c, 0);
  const outlived = counts.slice(0, age.y).reduce((a, c) => a + c, 0)
    + (age.y <= last ? own.filter(p => (!field || p.f === field) && p.days < lived).length : 0);
  $("histcap").innerHTML = `Age at death of the ${fmt(total)} well-known people${field ? " in " + esc(fieldName) : ""} on our list. You have already outlived <strong>${fmt(outlived)}</strong> of them (${Math.round(outlived / total * 100)}%).`;
  const byGap = (a, b) => Math.abs(a.days - lived) - Math.abs(b.days - lived);
  const pick = side => near.filter(p => ok(p) && (side < 0 ? p.days < lived : p.days >= lived))
    .sort(byGap).slice(0, PER_SIDE).sort((a, b) => b.p - a.p).slice(0, SHOWN).sort(byGap);
  const list = (side, none) => pick(side).map(p => card(p, lived)).join("") || `<li class="empty">${none}</li>`;
  const scope = field ? ` in ${esc(fieldName)}` : "";
  $("younger").innerHTML = list(-1, `No one${scope} on our list died in the ${MAX_REACH} years before your age.`);
  $("older").innerHTML = list(1, `No one${scope} on our list died in the ${MAX_REACH} years after your age.`);
}

function render() {
  const run = ++latest, b = parse($("birth").value), t = today();
  if (!b || b.y < 1900 || dn(b) > dn(t)) {
    $("stats").innerHTML = '<p class="empty">Enter a birth date between 1900 and today.</p>';
    return;
  }
  const age = ageParts(b, t), lived = dn(t) - dn(b);
  renderStats(b, t, age, lived);
  if (!site) return;
  const field = $("field").value;
  const fieldName = field ? $("field").selectedOptions[0].textContent.replace(/^\w/, c => c.toLowerCase()) : "";
  $("nbTitle").textContent = `Your lifespan neighbors at ${age.y}`;
  renderChart(site.counts[field || "all"], age);
  renderLate(age, field, fieldName);
  const hasPage = site.pages.includes(age.y);
  $("agelink").href = hasPage ? `died-at/${age.y}/` : "#ages";
  $("agelink").textContent = hasPage ? `See everyone who died at ${age.y}` : "Browse by age";
  $("share").hidden = !hasPage;
  $("shared").textContent = "";
  renderPeople(run, age, lived, field, fieldName).catch(() => {
    if (run === latest) $("histcap").textContent = "Couldn't load the people near your age. Reload the page to try again.";
  });
}

const known = () => {$("sample").textContent = "Saved in this browser only. It is never sent anywhere."};
const saved = store.get("ln.birth");
if (parse(saved)) {$("birth").value = saved; known()}
if (store.get("ln.horizon")) $("horizon").value = store.get("ln.horizon");
if ([...$("field").options].some(o => o.value === store.get("ln.field"))) $("field").value = store.get("ln.field");
$("sens").checked = store.get("ln.sens") === "1";
{const t = today(); $("birth").max = `${t.y}-${String(t.m).padStart(2, "0")}-${String(t.d).padStart(2, "0")}`}

$("f").addEventListener("submit", e => e.preventDefault());
$("birth").addEventListener("input", () => {
  if (parse($("birth").value)) {store.set("ln.birth", $("birth").value); known()}
  render();
});
$("horizon").addEventListener("input", () => {store.set("ln.horizon", $("horizon").value); render()});
$("field").addEventListener("change", () => {store.set("ln.field", $("field").value); render()});
$("sens").addEventListener("change", () => {store.set("ln.sens", $("sens").checked ? "1" : "0"); render()});
// The shared link carries only the age, never the birth date.
$("share").addEventListener("click", async () => {
  const url = $("agelink").href;
  try {await navigator.clipboard.writeText(url); $("shared").textContent = "Link copied. It shows the age, not your birth date."}
  catch (e) {$("shared").textContent = url}
});

// One of three lists at a time. Always opens on the late starters.
const TABS = ["late", "younger", "older"];
const showTab = (name, focus) => {
  for (const t of TABS) {
    const on = t === name, tab = $(`tab-${t}`);
    tab.setAttribute("aria-selected", on);
    tab.tabIndex = on ? 0 : -1;
    $(`panel-${t}`).hidden = !on;
    if (on && focus) tab.focus();
  }
  $("sensrow").hidden = name === "late";
};
TABS.forEach((t, i) => {
  $(`tab-${t}`).addEventListener("click", () => showTab(t));
  $(`tab-${t}`).addEventListener("keydown", e => {
    const to = {ArrowRight: (i + 1) % 3, ArrowLeft: (i + 2) % 3, Home: 0, End: 2}[e.key];
    if (to !== undefined) {e.preventDefault(); showTab(TABS[to], true)}
  });
});

render();
getJSON("data/site.json").then(d => {site = d; render()})
  .catch(() => {$("histcap").textContent = "Couldn't load the data. Reload the page to try again."});
}
