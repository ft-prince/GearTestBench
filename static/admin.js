/* Gearbox bench test: Admin view (#/admin). Loaded after app.js and uses its shared helpers
   (el, card, api, sendJson, toast, guarded, setView). */
"use strict";

const SCAN_GROUP = "Scanning";

/* Breadcrumb entries for a Windows ("D:\a\b") or POSIX ("/a/b") path. */
function pathCrumbs(path) {
  if (!path) return [];
  const sep = path.includes("\\") ? "\\" : "/";
  const parts = path.split(sep).filter(Boolean);
  const root = sep === "/" ? "/" : `${parts[0]}\\`;
  const rest = sep === "/" ? parts : parts.slice(1);
  return [{ name: root, path: root }].concat(rest.map((name, i) => ({ name, path: root + rest.slice(0, i + 1).join(sep) })));
}

function plural(count, word, many = `${word}s`) {
  return `${count} ${count === 1 ? word : many}`;
}

function draftOf(settings) {
  return Object.fromEntries(settings.fields.map((f) => [f.key, String(f.value)]));
}

function savedValues(settings) {
  return Object.fromEntries(settings.fields.map((f) => [f.key, f.value]));
}

function groupFields(fields) {
  const groups = new Map();
  fields.forEach((f) => groups.set(f.group, (groups.get(f.group) || []).concat(f)));
  return groups;
}

function loginCard(session, onSignedIn) {
  if (!session.password_required) {
    return card("Admin", el("p", { class: "notice", text: "Admin is only available on the bench PC itself (http://127.0.0.1:8000)." }));
  }
  const input = el("input", { type: "password", id: "admin-pw", autocomplete: "current-password", required: true });
  const button = el("button", { type: "submit", class: "btn btn-primary", text: "Sign in" });
  const message = el("p", { class: "form-msg nok", role: "alert" });
  async function submit(event) {
    event.preventDefault();
    button.disabled = true;
    message.textContent = "";
    try {
      await sendJson("/api/admin/login", "POST", { password: input.value });
      await loadSession();
      onSignedIn();
    } catch (err) {
      setMessage(message, "nok", err.message);
      input.select();
    } finally {
      button.disabled = false;
    }
  }
  setTimeout(() => input.focus());
  return card("Admin sign-in", el("form", { class: "login", onsubmit: submit }, [
    el("label", { for: "admin-pw", text: "Admin password" }), el("div", { class: "qr-row" }, [input, button]), message,
  ]), "login-card");
}

function fieldRow(field, value, onChange) {
  const id = `f-${field.key}`;
  const input = el("input", {
    id, type: "number", step: field.step, min: field.min, max: field.max, value, inputmode: "decimal", "aria-describedby": `${id}-err`,
  });
  const error = el("span", { id: `${id}-err`, class: "field-err", role: "alert" });
  input.addEventListener("input", () => {
    error.textContent = "";
    input.removeAttribute("aria-invalid");
    onChange(field.key, input.value);
  });
  const node = el("div", { class: "field" }, [
    el("label", { for: id, text: field.label }),
    el("div", { class: "input-unit" }, [input, el("span", { class: "unit", text: field.unit || "" })]),
    error,
  ]);
  return { node, input, error };
}

function adminView() {
  const ctx = { mode: null, settings: null, draft: {}, browse: null, refs: new Map(), benches: [], picking: null };
  const ui = {};

  async function safely(task) {
    try {
      return await task();
    } catch (err) {
      if (err.status !== 401) throw err;
      showLogin({ password_required: true });
      return null;
    }
  }
  const act = (task) => () => guarded(() => safely(task));

  function showLogin(session) {
    ctx.mode = "login";
    ctx.settings = null;
    setView(el("h1", { class: "page-title", text: "Admin" }), loginCard(session, act(load)));
  }

  function showError(err) {
    const ref = err.field && ctx.refs.get(err.field);
    const bench = (err.field || "").match(/^benches\.(\d+)(?:\.(name|log_dir))?$/);
    if (bench || err.field === "benches") {
      const row = bench && ui.rows[Number(bench[1])];
      setMessage(row ? row.error : ui.benchMsg, "nok", err.message);
      const input = row && (bench[2] === "name" ? row.name : row.folder);
      if (input) { input.setAttribute("aria-invalid", "true"); input.focus(); }
    } else if (ref) {
      setMessage(ref.error, "nok", err.message);
      ref.input.setAttribute("aria-invalid", "true");
      ref.input.focus();
    } else {
      setMessage(ui.barMsg, "nok", err.message);
    }
  }

  function updateDirty() {
    const saved = draftOf(ctx.settings);
    const dirty = Object.keys(ctx.draft).some((k) => ctx.draft[k] !== saved[k]);
    ui.save.disabled = !dirty;
    ui.discard.disabled = !dirty;
  }

  function onFieldChange(key, value) {
    ctx.draft = { ...ctx.draft, [key]: value };
    ui.barMsg.textContent = "";
    updateDirty();
  }

  /* Saved benches keep their id; a new row has none and gets the next id from the server. */
  function benchDraft(settings) {
    return settings.benches.map(({ id, name, log_dir: logDir }) => ({ id, name, log_dir: logDir }));
  }

  function savedBenches() {
    return benchDraft(ctx.settings);
  }

  function statusLine(bench) {
    const saved = ctx.settings.benches.find((b) => b.id && b.id === bench.id);
    if (!saved || saved.log_dir !== bench.log_dir) return el("span", { class: "muted", text: "Not saved yet" });
    const w = saved.watch || {};
    if (w.online) {
      return el("span", { class: "status-ok" }, [icon("check"),
        ` Connected · ${plural(w.runs_in_folder || 0, "kit")} in folder · last scan ${(w.last_scan || "—").replace("T", " ")}`
        + (w.importing ? ` · importing history ${w.importing.done.toLocaleString()} / ${w.importing.total.toLocaleString()}` : "")]);
    }
    return el("span", { class: "status-nok" }, [icon("cross"), ` Offline · ${w.error || "folder not reached yet"}`]);
  }

  function renderBenches() {
    ui.rows = ctx.benches.map((bench, i) => {
      const name = el("input", { value: bench.name, maxlength: "40", "aria-label": `Bench ${i + 1} name`, placeholder: "e.g. Bench 3" });
      const folder = el("input", {
        value: bench.log_dir, maxlength: "300", spellcheck: "false", "aria-label": `${bench.name || `Bench ${i + 1}`} log folder`,
        placeholder: "\\\\LAPTOP-NAME\\MMARTE logs",
      });
      const error = el("p", { class: "field-err", role: "alert" });
      const status = el("p", { class: "bench-status" }, statusLine(bench));
      const edit = (key, input) => input.addEventListener("input", () => {
        ctx.benches = ctx.benches.map((b, j) => (j === i ? { ...b, [key]: input.value } : b));
        input.removeAttribute("aria-invalid");
        error.textContent = "";
        ui.benchMsg.textContent = "";
      });
      edit("name", name);
      edit("log_dir", folder);
      const browse = el("button", { type: "button", class: "btn btn-secondary", onclick: act(() => pickFor(i)) }, [icon("folder"), " Browse"]);
      const remove = el("button", {
        type: "button", class: "btn btn-secondary", text: "Remove", disabled: ctx.benches.length === 1,
        onclick: () => { ctx.benches = ctx.benches.filter((_, j) => j !== i); ctx.picking = null; ui.picker.hidden = true; renderBenches(); },
      });
      const node = el("li", { class: `bench-row${ctx.picking === i ? " picking" : ""}` }, [name, folder, browse, remove, status, error]);
      return { node, name, folder, error, status };
    });
    ui.benchList.replaceChildren(...ui.rows.map((r) => r.node));
  }

  function renderWatch() {
    ctx.benches.forEach((bench, i) => ui.rows[i] && ui.rows[i].status.replaceChildren(statusLine(bench)));
  }

  function addBench() {
    ctx.benches = ctx.benches.concat({ id: "", name: `Bench ${ctx.benches.length + 1}`, log_dir: "" });
    renderBenches();
    ui.rows[ui.rows.length - 1].folder.focus();
  }

  async function pickFor(i) {
    ctx.picking = i;
    ui.picker.hidden = false;
    ui.pickerTitle.textContent = `Choose the log folder for ${ctx.benches[i].name || `bench ${i + 1}`}`;
    renderBenches();
    await browseTo(ctx.benches[i].log_dir || "");
    if (!ctx.browse) await browseTo("");
    ui.picker.scrollIntoView({ block: "nearest" });
  }

  function useFolder() {
    const i = ctx.picking;
    if (i === null || !ctx.browse || !ctx.browse.path) return;
    ctx.benches = ctx.benches.map((b, j) => (j === i ? { ...b, log_dir: ctx.browse.path } : b));
    ctx.picking = null;
    ui.picker.hidden = true;
    renderBenches();
  }

  async function saveBenches() {
    ui.benchMsg.textContent = "Saving…";
    try {
      ctx.settings = await sendJson("/api/admin/settings", "PUT", { benches: ctx.benches, values: savedValues(ctx.settings) });
      ctx.benches = benchDraft(ctx.settings);
      renderBenches();
      ui.benchMsg.textContent = "";
      state.benches = [];          // register filter re-reads the list
      toast(`Saved ${plural(ctx.benches.length, "bench", "benches")}. New tests appear automatically.`);
    } catch (err) {
      if (err.status === 401) throw err;
      ui.benchMsg.textContent = "";
      showError(err);
    }
  }

  async function browseTo(path) {
    ui.folderErr.textContent = "";
    try {
      ctx.browse = await api(`/api/admin/browse?path=${encodeURIComponent(path)}`);
      renderPicker();
    } catch (err) {
      if (err.status === 401) throw err;
      setMessage(ui.folderErr, "nok", err.message);
    }
  }

  function renderPicker() {
    const b = ctx.browse;
    const crumbs = [{ name: "Computer", path: "" }].concat(pathCrumbs(b.path));
    ui.crumbs.replaceChildren(...crumbs.map((c, i) => el("li", {}, el("button", {
      type: "button", class: "crumb", text: c.name, "aria-current": i === crumbs.length - 1 ? "location" : null,
      onclick: act(() => browseTo(c.path)),
    }))));
    ui.up.disabled = !b.path;
    ui.dirs.replaceChildren(...(b.dirs.length ? b.dirs.map((d) => el("li", {}, el("button", {
      type: "button", class: "dir", onclick: act(() => browseTo(d.path)),
    }, [icon("folder"), d.name]))) : [el("li", { class: "muted dir-empty", text: "No sub-folders" })]));
    ui.found.textContent = b.path ? (b.runs ? `${plural(b.runs, "test")} here · ` : "") + `${plural(b.kits || 0, "folder")} inside` : "Choose a drive";
    if (document.activeElement !== ui.pathInput) ui.pathInput.value = b.path;
    ui.useBtn.disabled = !b.path;
  }

  function benchesCard() {
    ui.benchList = el("ul", { class: "bench-rows", "aria-label": "Benches" });
    ui.benchMsg = el("span", { class: "form-msg nok", role: "status", "aria-live": "polite" });
    ui.folderErr = el("p", { class: "field-err", role: "alert" });
    ui.crumbs = el("ol", { class: "crumbs", "aria-label": "Browse path" });
    ui.up = el("button", { type: "button", class: "btn btn-secondary", onclick: act(() => browseTo(ctx.browse.parent ?? "")) }, [icon("up"), " Up"]);
    ui.dirs = el("ul", { class: "dirs", "aria-label": "Sub-folders" });
    ui.found = el("p", { class: "found" });
    ui.pathInput = el("input", { type: "text", class: "path-input", "aria-label": "Folder path", placeholder: "Type a folder path, e.g. \\\\LAPTOP-3\\MMARTE logs", spellcheck: "false" });
    ui.useBtn = el("button", { type: "button", class: "btn btn-primary", text: "Use this folder", disabled: true, onclick: useFolder });
    ui.pickerTitle = el("h3", {});
    const close = el("button", { type: "button", class: "btn btn-secondary", text: "Cancel",
      onclick: () => { ctx.picking = null; ui.picker.hidden = true; renderBenches(); } });
    const go = (event) => { event.preventDefault(); act(() => browseTo(ui.pathInput.value.trim()))(); };
    ui.picker = el("div", { class: "picker", hidden: true }, [
      ui.pickerTitle,
      el("div", { class: "picker-head" }, [ui.up, ui.crumbs]),
      ui.dirs,
      el("form", { class: "path-form", onsubmit: go }, [ui.pathInput, el("button", { type: "submit", class: "btn btn-secondary", text: "Go" })]),
      el("div", { class: "picker-foot" }, [ui.found, close, ui.useBtn]),
      ui.folderErr,
    ]);
    return el("section", { class: "card" }, [
      el("h2", { text: "Benches" }),
      el("p", { class: "muted", text: "One row per bench laptop: a name for the wall and the folder its MMARTE saves logs to (usually a shared folder on that laptop, e.g. \\\\LAPTOP-3\\MMARTE logs). A laptop that is off can still be added; it shows as offline." }),
      ui.benchList,
      ui.picker,
      el("div", { class: "save-actions bench-actions" }, [
        ui.benchMsg,
        el("button", { type: "button", class: "btn btn-secondary", text: "Add bench", onclick: addBench }),
        el("button", { type: "button", class: "btn btn-primary", text: "Save benches", onclick: act(saveBenches) }),
      ]),
    ]);
  }

  function fieldsCard(title, groups) {
    const sections = [...groups].map(([group, fields]) => el("fieldset", { class: "field-group" }, [
      group === title ? null : el("legend", { text: group }),
      el("div", { class: "fields" }, fields.map((f) => {
        const ref = fieldRow(f, ctx.draft[f.key], onFieldChange);
        ctx.refs.set(f.key, ref);
        return ref.node;
      })),
    ]));
    return el("section", { class: "card" }, [el("h2", { text: title }), ...sections]);
  }

  function discard() {
    ctx.draft = draftOf(ctx.settings);
    ctx.refs.forEach((ref, key) => {
      ref.input.value = ctx.draft[key];
      ref.error.textContent = "";
      ref.input.removeAttribute("aria-invalid");
    });
    ui.barMsg.textContent = "";
    updateDirty();
  }

  async function saveLimits() {
    const invalid = Object.keys(ctx.draft).find((k) => ctx.draft[k].trim() === "" || !Number.isFinite(Number(ctx.draft[k])));
    if (invalid) return showError({ field: invalid, message: "Enter a number" });
    const values = Object.fromEntries(Object.entries(ctx.draft).map(([k, v]) => [k, Number(v)]));
    ui.save.disabled = true;
    ui.barMsg.textContent = "Saving…";
    try {
      ctx.settings = await sendJson("/api/admin/settings", "PUT", { benches: savedBenches(), values });
      discard();
      renderWatch();
      toast("Saved. Tests in the log folder are being re-checked with the new limits.");
    } catch (err) {
      if (err.status === 401) throw err;
      ui.barMsg.textContent = "";
      showError(err);
      updateDirty();
    }
    return null;
  }

  async function scanNow() {
    await sendJson("/api/admin/scan", "POST", {});
    toast("Scan started. Results update automatically.");
  }

  async function signOut() {
    await sendJson("/api/admin/logout", "POST", {});
    await loadSession();
    showLogin({ password_required: true });
  }

  function saveBar() {
    ui.save = el("button", { type: "button", class: "btn btn-primary", text: "Save changes", disabled: true, onclick: act(saveLimits) });
    ui.discard = el("button", { type: "button", class: "btn btn-secondary", text: "Discard", disabled: true, onclick: discard });
    ui.barMsg = el("span", { class: "form-msg nok", role: "status", "aria-live": "polite" });
    return el("div", { class: "save-bar" }, [
      el("p", { class: "save-note", text: "Saving re-checks every test still in the benches' log folders with the new limits." }),
      ui.barMsg,
      el("div", { class: "save-actions" }, [
        el("button", { type: "button", class: "btn btn-secondary", text: "Scan now", onclick: act(scanNow) }),
        ui.discard, ui.save,
      ]),
    ]);
  }

  function renderAdmin() {
    ctx.mode = "admin";
    ctx.refs = new Map();
    const groups = groupFields(ctx.settings.fields);
    const scanning = new Map([[SCAN_GROUP, groups.get(SCAN_GROUP) || []]]);
    groups.delete(SCAN_GROUP);
    setView(
      el("div", { class: "admin-head" }, [
        el("h1", { class: "page-title", text: "Admin" }),
        el("button", { type: "button", class: "btn btn-secondary", text: "Sign out", onclick: act(signOut) }),
      ]),
      benchesCard(),
      fieldsCard("Pass / fail limits", groups),
      fieldsCard("Scanning", scanning),
      saveBar(),
    );
    renderBenches();
  }

  async function load() {
    const session = await api("/api/admin/session");
    if (!session.authenticated) return showLogin(session);
    ctx.settings = await api("/api/admin/settings");
    ctx.draft = draftOf(ctx.settings);
    ctx.benches = benchDraft(ctx.settings);
    renderAdmin();
    return null;
  }

  /* Live updates only refresh the watcher status; never clobber edits or the login form. */
  async function updateWatch() {
    const latest = await api("/api/admin/settings");
    ctx.settings = { ...ctx.settings, benches: latest.benches };
    renderWatch();
  }

  function refresh() {
    if (ctx.mode === "login") return null;
    return safely(ctx.mode === "admin" ? updateWatch : load);
  }
  return { name: "admin", refresh };
}
