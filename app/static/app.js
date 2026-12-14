"use strict";
const $ = s => document.querySelector(s);
let S = {}, workflows = [], wf = null, run = null, runs = [], sel = null, from = null, tab = "editor", csrf = "", dirty = false;

// All dynamic text goes through textContent; never innerHTML.
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) e[k] = v; else if (k === "class") e.className = v;
    else if (v !== false && v != null) { if (k in e) e[k] = v; else e.setAttribute(k, v); }
  }
  e.append(...kids.flat().filter(x => x != null && x !== false));
  return e;
}
function toast(msg) {
  $("#toast")?.remove();
  document.body.append(h("div", { id: "toast" }, msg));
  setTimeout(() => $("#toast")?.remove(), 5000);
}
async function api(path, method = "GET", body) {
  const r = await fetch(path, { method, headers: { "Content-Type": "application/json", "X-CSRF": csrf },
                                body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({ error: "respons tidak valid" }));
  if (r.status === 401 && path !== "/api/login") login();
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
}
const act = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };

function login() {
  const pw = h("input", { type: "password", class: "full", placeholder: "Password admin" });
  const go = act(async () => { await api("/api/login", "POST", { password: pw.value }); await boot(); });
  pw.onkeydown = e => e.key === "Enter" && go();
  $("#app").replaceChildren(h("div", { class: "card login" }, h("h3", {}, "IVTECH AUTOTUBE"), pw,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: go }, "Masuk"))));
}

async function load() {
  S = await api("/api/state"); csrf = S.csrf;
  workflows = await api("/api/workflows"); runs = await api("/api/runs");
  wf = workflows.find(w => w.id === wf?.id) || workflows[0];
}
async function boot() { await load(); render(); }

// While a run is open the canvas shows that run's snapshot; otherwise the editable workflow.
const graph = () => run ? run.graph : wf.graph;
const nodeRun = id => run?.nodes.find(n => n.node_id === id);

function edgePath(a, b) {
  const x1 = a.x + 160, y1 = a.y + 33, x2 = b.x, y2 = b.y + 33, m = Math.max(40, Math.abs(x2 - x1) / 2);
  return `M${x1} ${y1} C${x1 + m} ${y1} ${x2 - m} ${y2} ${x2} ${y2}`;
}

function canvas() {
  const g = graph(), stage = h("div", { id: "stage" });
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "edges");
  const byId = Object.fromEntries(g.nodes.map(n => [n.id, n]));
  const draw = () => svg.replaceChildren(...g.edges.map(([a, b], i) => {
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", edgePath(byId[a], byId[b]));
    p.onclick = () => { if (!run && confirm(`Hapus koneksi ${a} → ${b}?`)) { g.edges.splice(i, 1); dirty = true; render(); } };
    return p;
  }));
  draw();
  stage.append(svg);
  for (const n of g.nodes) {
    const r = nodeRun(n.id);
    const el = h("div", { class: `node ${r?.status || ""} ${sel === n.id ? "sel" : ""}` },
      S.types[n.type].label, h("small", {}, r ? r.status + (r.attempts > 1 ? ` ×${r.attempts}` : "") : n.type));
    el.style.left = n.x + "px"; el.style.top = n.y + "px";
    el.onpointerdown = e => {
      if (e.target.classList.contains("port")) return;
      const sx = e.clientX, sy = e.clientY, ox = n.x, oy = n.y; let moved = false;
      el.setPointerCapture(e.pointerId);
      el.onpointermove = m => {
        if (run || (Math.abs(m.clientX - sx) < 4 && Math.abs(m.clientY - sy) < 4)) return;
        moved = dirty = true;
        n.x = Math.max(10, ox + m.clientX - sx); n.y = Math.max(10, oy + m.clientY - sy);
        el.style.left = n.x + "px"; el.style.top = n.y + "px"; draw();
      };
      el.onpointerup = () => { el.onpointermove = el.onpointerup = null; if (!moved) { sel = n.id; render(); } };
    };
    el.append(
      h("div", { class: "port in", title: "input", onclick: () => {
        if (run || !from || from === n.id) return;
        if (!g.edges.some(([a, b]) => a === from && b === n.id)) { g.edges.push([from, n.id]); dirty = true; }
        from = null; render(); } }),
      h("div", { class: `port out ${from === n.id ? "armed" : ""}`, title: "output", onclick: () => {
        if (run) return; from = from === n.id ? null : n.id; render(); } }));
    stage.append(el);
  }
  return h("div", { id: "canvas" }, stage);
}

function inspector() {
  const n = graph().nodes.find(x => x.id === sel);
  if (!n) return h("div", { class: "card dim" }, "Klik node untuk melihat konfigurasi, input, output, dan log.");
  const t = S.types[n.type], r = nodeRun(n.id);
  const parents = graph().edges.filter(e => e[1] === n.id).map(e => e[0]);
  const box = h("div", { class: "card" }, h("h3", {}, t.label), h("div", { class: "dim" }, `Input: ${t.in} · Output: ${t.out}`));
  if (!run) {
    const fields = { ...t.config, max_attempts: "3", retry_delay: "5" };
    for (const [k, def] of Object.entries(fields)) {
      const val = n.config[k] ?? (Array.isArray(def) ? def[0] : def);
      const set = e => { n.config[k] = e.target.value; dirty = true; };
      const input = Array.isArray(def)
        ? h("select", { class: "full", onchange: set }, def.map(o => h("option", { value: o, selected: o === val }, o || "(acak)")))
        : h("input", { class: "full", value: val, onchange: set });
      box.append(h("label", { class: "dim" }, k), input);
    }
    if (n.type === "voiceover") box.append(h("div", { class: "row" },
      h("button", { onclick: act(() => preview(n.config.voice, n.config.style)) }, "▶ Coba suara")));
    box.append(h("div", { class: "row" }, h("button", { onclick: () => {
      wf.graph.nodes = wf.graph.nodes.filter(x => x !== n);
      wf.graph.edges = wf.graph.edges.filter(e => !e.includes(n.id));
      sel = null; dirty = true; render(); } }, "Hapus node")));
  } else if (r) {
    box.append(h("div", { class: "row" }, h("span", { class: `badge ${r.status}` }, r.status), `percobaan ${r.attempts}`,
      h("button", { onclick: act(async () => { await api(`/api/runs/${run.id}/retry`, "POST", { node: n.id }); await openRun(run.id); }) },
        "Jalankan ulang dari sini")));
    if (r.error) box.append(h("pre", {}, r.error));
    const input = Object.fromEntries(parents.map(p => [p, nodeRun(p)?.output]));
    box.append(h("div", { class: "dim" }, "Input"), h("pre", {}, JSON.stringify(input, null, 1)),
      h("div", { class: "dim" }, "Output"), h("pre", {}, JSON.stringify(r.output, null, 1)),
      h("div", { class: "dim" }, "Riwayat & log"), h("pre", {}, [
        ...run.history.filter(x => x.node_id === n.id).map(x => `#${x.attempt} ${x.status}`),
        ...run.logs.filter(x => x.node_id === n.id).map(x => `${new Date(x.ts * 1000).toLocaleTimeString("id-ID")} ${x.message}`)].join("\n")));
  }
  return box;
}

async function preview(voice, style) {
  const r = await fetch("/api/tts/preview", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF": csrf },
                                              body: JSON.stringify({ voice, style }) });
  if (!r.ok) throw new Error((await r.json()).error);
  await new Audio(URL.createObjectURL(await r.blob())).play();
}

function dubCard() {
  const script = run?.nodes.find(n => n.type === "script")?.output;
  if (!script || run.status === "running" || run.status === "queued") return null;
  const file = h("input", { type: "file", accept: "audio/*", class: "full" });
  return h("details", { class: "card" }, h("summary", {}, "🎙️ Dubbing pakai suara sendiri"),
    h("div", { class: "dim" }, "Rekam naskah ini (5-90 detik; 30-60 untuk lolos QC), lalu unggah. Video dirender ulang."),
    h("pre", {}, script.scenes.map(s => s.narration).join("\n")), file,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: act(async () => {
      if (!file.files[0]) return toast("Pilih file rekaman dulu");
      const form = new FormData(); form.append("audio", file.files[0]);
      const r = await fetch(`/api/runs/${run.id}/dub`, { method: "POST", headers: { "X-CSRF": csrf }, body: form });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "gagal unggah");
      await openRun(run.id);
    }) }, "Pakai rekaman ini")));
}

function approvalCard() {
  if (!run) return null;
  const file = f => `/api/runs/${run.id}/files/${f}`;
  const qc = nodeRun("qc")?.output || run.nodes.find(n => n.type === "qc")?.output;
  if (!run.files.includes("final.mp4")) return null;
  const card = h("div", { class: "card" }, h("h3", {}, "Hasil video"), h("video", { src: file("final.mp4"), controls: true, playsInline: true }),
    qc && h("div", {}, qc.checks.map(c => h("div", {}, `${c.ok ? "✅" : c.critical ? "❌" : "⚠️"} ${c.check}`)),
      qc.unsupported_claims.length ? h("pre", {}, "Klaim tanpa sumber:\n" + qc.unsupported_claims.join("\n")) : null));
  if (run.status === "waiting_approval") {
    const when = h("input", { type: "datetime-local", class: "full" }), over = h("input", { type: "checkbox" });
    const note = h("input", { class: "full", placeholder: "Catatan (opsional)" });
    const send = ok => act(async () => {
      await api(`/api/runs/${run.id}/approve`, "POST", { approve: ok, note: note.value, publish_at: when.value || null, override_qc: over.checked });
      await openRun(run.id);
    });
    card.append(h("div", { class: "dim" }, "Jadwal publikasi (WIB). Kosong = tetap private."), when, note,
      qc && !qc.passed ? h("label", { class: "row" }, over, "Override QC: saya sudah menonton dan setuju") : null,
      h("div", { class: "row" }, h("button", { class: "primary", onclick: send(true) }, "Setujui & unggah"),
        h("button", { onclick: send(false) }, "Tolak")));
  }
  return card;
}

async function openRun(id) {
  run = await api(`/api/runs/${id}`); runs = await api("/api/runs"); tab = "editor"; render();
}

function runForm() {
  const topic = h("input", { class: "full", placeholder: "Topik (opsional)" });
  const cat = h("select", { class: "full" }, h("option", { value: "" }, "Kategori acak"), S.categories.map(c => h("option", { value: c }, c)));
  const look = h("select", { class: "full" }, [["", "Latar otomatis"], ["stickman", "Gaya stickman"]].map(([v, l]) => h("option", { value: v }, l)));
  const hook = h("input", { class: "full", placeholder: "Hook 3 detik pertama (opsional)" });
  const script = h("textarea", { rows: 4, placeholder: "Naskah manual (opsional; wajib bila LLM belum diatur). Isi 80-120 kata." });
  return h("details", { class: "card" }, h("summary", {}, "Jalankan workflow ini"), topic, cat, look, hook, script,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: act(async () => {
      if (dirty) return toast("Simpan workflow dulu");
      const r = await api("/api/runs", "POST", { workflow_id: wf.id, topic: topic.value, category: cat.value, script: script.value, hook: hook.value, style: look.value });
      await openRun(r.id);
    }) }, "▶ Jalankan")));
}

function editor() {
  const toolbar = h("div", { class: "row" });
  if (run) {
    const control = a => act(async () => { await api(`/api/runs/${run.id}/${a}`, "POST", {}); await openRun(run.id); });
    toolbar.append(h("button", { onclick: () => { run = null; sel = null; render(); } }, "← Editor"),
      `Run #${run.id}`, h("span", { class: `badge ${run.status}` }, run.status),
      `${run.nodes.filter(n => n.status === "success").length}/${run.nodes.length} node`,
      h("button", { onclick: control("pause") }, "Pause"), h("button", { onclick: control("resume") }, "Resume"),
      h("button", { onclick: control("cancel") }, "Batalkan"));
  } else {
    const add = h("select", { onchange: () => {
      const t = add.value; if (!t) return;
      if (wf.graph.nodes.some(n => n.type === t)) return toast("Node tipe ini sudah ada");
      wf.graph.nodes.push({ id: t, type: t, x: $("#canvas").scrollLeft + 40, y: $("#canvas").scrollTop + 40, config: {} });
      sel = t; dirty = true; render();
    } }, h("option", { value: "" }, "+ Tambah node"), Object.entries(S.types).map(([k, v]) => h("option", { value: k }, v.label)));
    toolbar.append(h("select", { onchange: e => { wf = workflows.find(w => w.id === +e.target.value); sel = from = null; dirty = false; render(); } },
      workflows.map(w => h("option", { value: w.id, selected: w.id === wf.id }, w.name))), add,
      h("button", { onclick: act(async () => { await api(`/api/workflows/${wf.id}`, "PUT", wf); dirty = false; toast("Tersimpan"); }) }, "Simpan"));
  }
  return h("main", {}, h("section", {}, toolbar, canvas(), !run && runForm(), dubCard(), approvalCard()), h("aside", {}, inspector()));
}

function history() {
  return h("main", {}, h("section", {}, runs.length ? runs.map(r => h("div", { class: "card row" },
    h("b", {}, `#${r.id}`), r.name, h("span", { class: `badge ${r.status}` }, r.status), `${r.done}/${r.total}`,
    h("span", { class: "dim" }, new Date(r.created * 1000).toLocaleString("id-ID")),
    h("button", { onclick: act(() => openRun(r.id)) }, "Buka"))) : h("div", { class: "card dim" }, "Belum ada run.")));
}

function settings() {
  const rows = Object.entries(S.integrations).map(([k, v]) => h("div", {}, `${v ? "✅" : "⬜"} ${k}: `,
    h("span", { class: "dim" }, v ? (v.title || (v === true ? "diatur" : v)) : "belum tersedia")));
  const times = h("input", { class: "full", value: S.autopilot.times.join(", ") });
  const on = h("input", { type: "checkbox", checked: S.autopilot.enabled });
  const yt = a => act(async () => { await api(`/api/youtube/${a}`, "POST", {}); await boot(); toast("Selesai"); });
  return h("main", {}, h("section", {},
    h("div", { class: "card" }, h("h3", {}, "Status integrasi"), rows, h("div", { class: "row" },
      h("a", { class: "btn", href: "/oauth/start" }, "Hubungkan YouTube"),
      h("button", { onclick: yt("verify") }, "Verifikasi"), h("button", { onclick: yt("disconnect") }, "Putuskan"))),
    h("div", { class: "card" }, h("h3", {}, "Autopilot (WIB)"), times, h("label", { class: "row" }, on, "Aktif"),
      h("div", { class: "dim" }, "Tiap jam membuat satu run. Upload tetap menunggu persetujuan Anda."),
      h("div", { class: "row" }, h("button", { class: "primary", onclick: act(async () => {
        await api("/api/autopilot", "PUT", { enabled: on.checked, times: times.value.split(",") }); await boot(); toast("Tersimpan");
      }) }, "Simpan"))),
    h("div", { class: "card" }, h("h3", {}, "Evaluasi performa"), S.insight || "Belum ada data.")));
}

function render() {
  const scroll = $("#canvas") && [$("#canvas").scrollLeft, $("#canvas").scrollTop];
  const open = $("details")?.open;
  const fields = [...document.querySelectorAll("#app input,#app textarea,#app select")];
  const keep = open ? fields.map(f => f.value) : null;
  const nav = (id, label) => h("button", { class: tab === id ? "on" : "", onclick: act(async () => { tab = id; await load(); render(); }) }, label);
  $("#app").replaceChildren(h("header", {}, h("b", {}, "IVTECH ", h("span", {}, "AUTOTUBE")),
    nav("editor", "Workflow"), nav("history", "Riwayat"), nav("settings", "Pengaturan")),
    tab === "editor" ? editor() : tab === "history" ? history() : settings());
  if (scroll && $("#canvas")) [$("#canvas").scrollLeft, $("#canvas").scrollTop] = scroll;
  if (keep && $("details")) {
    $("details").open = true;
    [...document.querySelectorAll("#app input,#app textarea,#app select")].forEach((f, i) => { if (keep[i] != null) f.value = keep[i]; });
  }
}

setInterval(async () => {
  // Refresh a live run, but never wipe what the user is typing or a playing video.
  if (tab !== "editor" || !run || !["queued", "running"].includes(run.status)) return;
  try { run = await api(`/api/runs/${run.id}`); render(); } catch (e) { toast(e.message); }
}, 2000);

boot().catch(() => login());
