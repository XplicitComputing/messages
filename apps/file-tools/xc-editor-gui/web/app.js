"use strict";

/* xc-editor-gui front-end.
 *
 * A deliberately dumb view over the JSON API: the server computes every
 * schema-derived fact (field kinds, previews, bulk summaries, reference
 * inspections) and this file only renders snapshots and issues commands.
 * No protobuf knowledge lives here -- that is editor_core's job.
 */

// ---------------------------------------------------------------------------
// View state. `view` mirrors the last server snapshot; `cursor` holds the
// per-field widget positions (selected repeated item, typed index) that must
// survive re-renders, exactly as the Tkinter original kept its Listbox and
// Entry variables alive across refreshes.
// ---------------------------------------------------------------------------

const view = { state: null, editor: null };
const cursor = { field: null, repIndex: 0, rmIndex: -1 };
let renderGeneration = 0;          // invalidates stale async file-info fetches

const $ = (sel) => document.querySelector(sel);

// ---------------------------------------------------------------------------
// Tiny DOM builder: attributes are set safely (textContent, never innerHTML),
// so server-supplied strings can never inject markup.
// ---------------------------------------------------------------------------

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [key, val] of Object.entries(props)) {
    if (val == null) continue;
    if (key === "class") el.className = val;
    else if (key === "text") el.textContent = val;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2).toLowerCase(), val);
    else if (key === "dataset") Object.assign(el.dataset, val);
    else el.setAttribute(key, val);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid != null && kid !== false) el.append(kid);
  }
  return el;
}

function btn(label, onclick, title) {
  return h("button", { type: "button", text: label, title, onclick });
}

// ---------------------------------------------------------------------------
// Toast (the messagebox replacement): one line of feedback at a time.
// ---------------------------------------------------------------------------

let toastTimer = null;

function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = String(message);
  el.classList.toggle("error", Boolean(isError));
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, isError ? 9000 : 4500);
}

// ---------------------------------------------------------------------------
// API layer. Network failures become coded envelopes so every call site can
// treat "server gone" like any other error.
// ---------------------------------------------------------------------------

async function apiState() {
  try {
    const response = await fetch("/api/state");
    return await response.json();
  } catch (exc) {
    return { ok: false, code: "error", error: `cannot reach editor server: ${exc}` };
  }
}

async function apiCommand(op, params = {}) {
  try {
    const response = await fetch("/api/command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ op, ...params }),
    });
    return await response.json();
  } catch (exc) {
    return { ok: false, code: "error", error: `cannot reach editor server: ${exc}` };
  }
}

function apply(envelope) {
  view.state = envelope.state;
  view.editor = envelope.editor ?? null;
  renderAll();
}

/* Run one command; on success the UI re-renders from the fresh snapshot.
   On failure, coded errors route to the dialog they belong to (type picker,
   Save As) and everything else becomes a toast. */
async function run(op, params = {}) {
  const envelope = await apiCommand(op, params);
  if (!envelope.ok) handleFailure(envelope, op, params);
  else apply(envelope);
  return envelope;
}

function handleFailure(envelope, op, params) {
  if (envelope.code === "parse_failed" && op === "open") {
    typePickerModal({
      message: `${envelope.error}\n\nChoose a different root message type:`,
      types: view.state ? view.state.registry : [],
      initial: params.type || "System",
      onPick: (type) => run("open", { ...params, type }),
    });
    return;
  }
  if (envelope.code === "need_path" && op === "save") {
    saveAsModal(envelope.suggestion);
    return;
  }
  toast(envelope.error || `command failed (${envelope.code})`, true);
}

// ---------------------------------------------------------------------------
// Confirmations mirror the Tkinter original's askyesno guards.
// ---------------------------------------------------------------------------

function confirmDiscard(actionText) {
  const dirty = view.state && view.state.doc.dirty;
  return !dirty || window.confirm(`Discard unsaved changes and ${actionText}?`);
}

// ---------------------------------------------------------------------------
// Modal system: stacked dialogs over one dimmed backdrop (like Tk Toplevels).
// Esc closes the topmost; only explicit buttons/× close them.
// ---------------------------------------------------------------------------

const modalStack = [];

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && modalStack.length) {
    event.preventDefault();
    modalStack[modalStack.length - 1].close();
  }
});

function openModal({ title, body, buttons = [] }) {
  const root = $("#modal-root");
  root.hidden = false;

  const entry = {};
  const box = h("div", { class: "modal" },
    h("div", { class: "modal-head" },
      h("span", { text: title }),
      btn("×", () => entry.close(), "Close")),
    h("div", { class: "modal-body" }, body),
    buttons.length
      ? h("div", { class: "modal-foot" }, ...buttons.map((b) => btn(b.label, b.action)))
      : null);

  entry.close = () => {
    box.remove();
    const index = modalStack.indexOf(entry);
    if (index >= 0) modalStack.splice(index, 1);
    if (!modalStack.length) root.hidden = true;
  };

  modalStack.push(entry);
  root.append(box);
  return { box, close: entry.close };
}

// ---------------------------------------------------------------------------
// Path picker + directory browser (the filedialog replacement). The server
// lists directories; picking a path never leaves the machine.
// ---------------------------------------------------------------------------

function pathPickerModal({ title, startPath, initialText = "", onPick }) {
  const input = h("input", { type: "text", class: "wide", value: initialText,
                             placeholder: "/absolute/path or relative to the document" });

  const browse = btn("Browse…", () => {
    dirBrowserModal({
      startPath: input.value.trim() || startPath || "",
      onPickFile: (picked) => { input.value = picked; },
    });
  });

  const accept = () => {
    const path = input.value.trim();
    if (!path) { toast("Enter a path first.", true); return; }
    modal.close();
    onPick(path);
  };

  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); accept(); }
  });

  const modal = openModal({
    title,
    body: h("div", {},
      h("div", { class: "input-row" }, h("label", { text: "Path:" }), input, browse)),
    buttons: [ { label: "OK", action: accept }, { label: "Cancel", action: () => modal.close() } ],
  });
  // `modal` is referenced by accept/browse before assignment completes; the
  // closures only run after openModal returns, so this late binding is safe.
  input.focus();
}

function dirBrowserModal({ startPath, onPickFile }) {
  const pathLabel = h("div", { class: "dir-path" });
  const list = h("div", { class: "dir-list" });

  const modal = openModal({ title: "Choose a location", body: h("div", {}, pathLabel, list),
                            buttons: [ { label: "Cancel", action: () => modal.close() } ] });

  async function show(path) {
    let listing = await apiCommand("list_dir", { path });
    if (!listing.ok && path) listing = await apiCommand("list_dir", { path: "" });  // fall back to base dir
    if (!listing.ok) { toast(listing.error, true); modal.close(); return; }

    const { dir, entries } = listing;
    pathLabel.textContent = dir.path;

    const rows = [];
    if (dir.parent) {
      rows.push(h("div", { class: "entry is-dir", text: "..", title: "up one level",
                           onclick: () => show(dir.parent) }));
    }
    for (const entry of entries) {
      const full = `${dir.path}/${entry.name}`;
      rows.push(entry.is_dir
        ? h("div", { class: "entry is-dir", text: `${entry.name}/`, title: full,
                     onclick: () => show(full) })
        : h("div", { class: "entry", text: entry.name, title: full,
                     onclick: () => { modal.close(); onPickFile(full); } }));
    }
    list.replaceChildren(...rows);
  }

  show(startPath || "");
}

// ---------------------------------------------------------------------------
// Root-type picker (the _ask_type_dialog replacement): used for New and for
// retrying an open that failed to parse.
// ---------------------------------------------------------------------------

function typePickerModal({ message, types, initial, onPick }) {
  let selected = types.includes(initial) ? initial : (types[0] || "System");

  const list = h("div", { class: "type-list" });
  function renderList() {
    list.replaceChildren(...types.map((name) => h(
      "div",
      { class: `type-item${name === selected ? " selected" : ""}`, text: name,
        onclick: () => { selected = name; renderList(); },
        ondblclick: () => accept() })));
  }

  function accept() {
    modal.close();
    onPick(selected);
  }

  const modal = openModal({
    title: "Choose message type",
    body: h("div", {}, h("div", { text: message, style: "white-space:pre-line" }), list),
    buttons: [ { label: "OK", action: accept }, { label: "Cancel", action: () => modal.close() } ],
  });

  renderList();
  const chosen = [...list.children].find((el) => el.classList.contains("selected"));
  if (chosen) chosen.scrollIntoView({ block: "center" });
}

// ---------------------------------------------------------------------------
// Dependency scan report (colored by the tags the server assigns).
// ---------------------------------------------------------------------------

function scanModal(sections) {
  const body = h("div", {});
  for (const section of sections) {
    body.append(h("div", { class: "scan-section" },
      h("h3", { text: section.title }),
      ...section.lines.map((line) => h(
        "div",
        { class: `scan-line tag-${line.tag || "plain"}`, text: line.text }))));
  }
  // The Close action runs long after this binding completes, so referring to
  // `modal` inside the closure is safe.
  const modal = openModal({ title: "File Dependencies", body,
                            buttons: [ { label: "Close", action: () => modal.close() } ] });
}

function aboutModal() {
  const text =
    "XCMessages Editor\n\n"
    + "Open, navigate, edit, and save Xplicit Computing MESSAGES protobuf files "
    + "(.xcs System, .xcg Topology, .xcm Meta, .xco Vector64, raw .pb, JSON).\n\n"
    + "Python back-end (editor_core + editor_server), browser front-end. The schema "
    + "is the application: every Messages.* type in the registry is editable "
    + "without touching editor code.\n\n"
    + "Local-first and network-free: file references are inspected, never handed "
    + "to other applications; XC-file references open inside the editor.";
  const modal = openModal({
    title: "About",
    body: h("div", { style: "white-space:pre-line; max-width:64ch", text }),
    buttons: [ { label: "Close", action: () => modal.close() } ],
  });
}

// ---------------------------------------------------------------------------
// Rendering: breadcrumb, field table, editor panel, status bar.
// ---------------------------------------------------------------------------

function renderAll() {
  if (!view.state) return;
  renderBreadcrumb(view.state);
  renderTree(view.state);
  renderEditor();
  renderStatus(view.state);
}

function renderBreadcrumb(state) {
  const nav = $("#breadcrumb");
  const chips = [];
  state.breadcrumb.forEach((label, level) => {
    if (level > 0) chips.push(h("span", { class: "crumb-sep", text: "›" }));
    chips.push(btn(label, () => run("jump", { level }), `go to ${label}`));
  });
  nav.replaceChildren(...chips);
}

function renderTree(state) {
  const tbody = $("#field-rows");
  const fields = state.message.fields;

  if (!fields.length) {
    tbody.replaceChildren(h("tr", {},
      h("td", { class: "fname", text: "No fields" }),
      h("td", { class: "ftype", text: "empty" }),
      h("td", { class: "fprev" })));
    return;
  }

  const selectedName = view.editor ? view.editor.field : null;
  tbody.replaceChildren(...fields.map((field) => {
    const row = h("tr",
      { class: field.name === selectedName ? "selected" : "",
        title: `${field.type_text} — ${field.preview}`,
        onclick: () => selectField(field),
        ondblclick: () => activateField(field) },
      h("td", { class: "fname" }, field.file_like ? h("span", { class: "ref-dot", title: "file reference" }) : null, field.name),
      h("td", { class: "ftype", text: field.type_text }),
      h("td", { class: "fprev", text: field.preview }));
    return row;
  }));
}

function renderStatus(state) {
  const doc = state.doc;
  const dirtyMark = doc.dirty ? " modified" : "";
  $("#status-text").textContent =
    `${doc.path ?? "no file"}  |  format=${doc.format ?? "new"}${dirtyMark}`;
  $("#base-dir").textContent = `base: ${doc.base_dir}`;
  $("#format-badge").textContent = `format: ${doc.format ?? "new"}`;

  const name = doc.path ? doc.path.split("/").pop() : `new ${doc.root_type}`;
  document.title = `${doc.dirty ? "*" : ""}XCMessages Editor - ${name}`;
}

/* The editor panel: hint text when nothing is selected, otherwise the
   context-sensitive controls for the selected field. */
function renderEditor() {
  const hintEl = $("#editor-hint");
  const bodyEl = $("#editor-body");
  renderGeneration += 1;

  const ed = view.editor;
  if (!ed || !view.state) {
    bodyEl.hidden = true;
    bodyEl.replaceChildren();
    hintEl.hidden = false;
    hintEl.textContent = editorHintText();
    return;
  }

  // Widget cursors belong to a field; switching fields resets them.
  if (cursor.field !== ed.field) {
    cursor.field = ed.field;
    cursor.repIndex = 0;
    cursor.rmIndex = -1;
  }
  const count = ed.count ?? 0;
  cursor.repIndex = Math.min(Math.max(cursor.repIndex, 0), Math.max(count - 1, 0));
  if (ed.kind === "repeated_message") cursor.rmIndex = Math.min(cursor.rmIndex, count - 1);

  hintEl.hidden = true;
  bodyEl.hidden = false;

  const head = h("div", {},
    h("div", { class: "ed-head", text: `${view.state.message.type_full}::${ed.field}` }),
    h("div", { class: "ed-sub",
               text: ed.file_like ? `${ed.type_text} · file reference` : ed.type_text }));

  const builders = {
    message: buildMessageEditor,
    bool: buildBoolEditor,
    bytes: buildBytesEditor,
    string: buildStringEditor,
    scalar: buildScalarEditor,
    repeated_message: buildRepeatedMessageEditor,
    repeated_scalar: buildRepeatedScalarEditor,
  };

  bodyEl.replaceChildren(head, (builders[ed.kind] || buildScalarEditor)(ed));
}

function editorHintText() {
  if (!view.state) return "Connecting to the editor server…";
  const message = view.state.message;
  const lines = [`Current message: ${message.type_name}`];
  if (!message.fields.length) {
    lines.push("", "This message has no fields.");
  } else {
    lines.push("", "Select a field from the list to inspect or edit it.",
      "Double-click a message field to open it.",
      "Double-click file-like string fields to open referenced files.");
  }
  return lines.join("\n");
}

// ---------------------------------------------------------------------------
// Field activation (double-click in the tree): descend into messages, or act
// on a string value as a reference.
// ---------------------------------------------------------------------------

async function selectField(field) {
  await run("select", { name: field.name });
}

async function activateField(field) {
  if (field.kind === "message") {
    await run("descend", { name: field.name });
    return;
  }
  if (field.kind === "repeated_message") {
    // Descend into the first item; an empty list answers index_out_of_range,
    // which becomes the friendly "no items yet" hint below.
    const envelope = await run("descend", { name: field.name, index: 0 });
    if (!envelope.ok && envelope.code === "index_out_of_range") {
      toast("No embedded items yet.\n\nSelect this field and click Add.");
    }
    return;
  }
  if (field.kind === "string" || field.kind === "repeated_scalar") {
    const index = view.editor && view.editor.field === field.name
      ? cursor.repIndex : undefined;
    const envelope = await run("open_reference", { name: field.name, ...(index == null ? {} : { index }) });
    if (envelope.ok) toast(`Opened ${envelope.opened}`);   // the document swapped underneath
  }
}

// ---------------------------------------------------------------------------
// Editor builders, one per field kind. Each reads only from the server
// payload and issues commands; widget-local state lives in `cursor`.
// ---------------------------------------------------------------------------

function buildMessageEditor(ed) {
  const name = ed.field;
  return h("div", {},
    h("div", { class: "hint", style: "padding:6px 0" },
      `Populated: ${ed.populated ? "yes" : "no"}\nFields set: ${ed.fields_set}`),
    h("div", { class: "hint", style: "padding:0 0 8px" },
      "Double-click this field in the list or click Open to edit it."),
    h("div", { class: "btn-row" },
      btn("Open", () => run("descend", { name })),
      btn("Clear", async () => {
        if (!window.confirm(`Clear message field ${name}?`)) return;
        await run("clear_field", { name });
      })));
}

function buildBoolEditor(ed) {
  const name = ed.field;
  const checkbox = h("input", { type: "checkbox" });
  checkbox.checked = ed.value === "true";
  checkbox.addEventListener("change", () => {
    run("set_field", { name, value: checkbox.checked ? "true" : "false" });
  });
  return h("div", {},
    h("div", { class: "bool-row" }, checkbox, h("label", { text: "true" })),
    h("div", { class: "btn-row" },
      btn("Clear", () => run("set_field", { name, value: "false" }))));
}

function buildScalarEditor(ed) {
  const name = ed.field;
  const input = h("input", { type: "text", class: "wide", value: ed.value ?? "" });

  const commit = () => run("set_field", { name, value: input.value });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); commit(); }
  });

  return h("div", {},
    h("div", { class: "input-row" }, h("label", { text: "Value:" }), input),
    h("div", { class: "btn-row" },
      btn("Set", commit),
      btn("Clear", () => run("set_field", { name, value: ed.clear_value ?? "0" }))));
  // Clear applies the field's type default (parity with the Tkinter editor).
}

function buildStringEditor(ed) {
  const name = ed.field;
  const baseDir = view.state.doc.base_dir;
  const multiline = (ed.value ?? "").length > 200 || (ed.value ?? "").includes("\n");

  const input = multiline
    ? h("textarea", {})
    : h("input", { type: "text", class: "wide" });
  input.value = ed.value ?? "";

  const current = () => input.value;
  const commit = () => run("set_field", { name, value: current() });

  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    // Single-line: Enter commits. Multi-line: Ctrl/Cmd+Enter commits, plain
    // Enter inserts a newline (parity with the Tkinter text widget binding).
    if (!multiline || event.ctrlKey || event.metaKey) { event.preventDefault(); commit(); }
  });

  const buttons = [
    btn(multiline ? "Apply" : "Set", commit),
    btn("Clear", () => { input.value = ""; run("set_field", { name, value: "" }); }),
  ];

  if (ed.file_like) {
    buttons.push(btn("Browse…", () => {
      pathPickerModal({
        title: "Select referenced file",
        startPath: baseDir,
        onPick: (picked) => { input.value = picked; commit(); },
      });
    }));
    buttons.push(btn("Open", async () => {
      const value = current().trim();
      if (!value) { toast("No value to open."); return; }
      await run("set_field", { name, value: current() });   // commit first, as the Tkinter editor did
      await run("open_reference", { name });
    }));
  }

  return h("div", {},
    input,
    h("div", { class: "btn-row" }, ...buttons),
    ed.file_like && ed.file_info ? h("pre", { class: "block", text: ed.file_info }) : null);
}

function buildBytesEditor(ed) {
  const name = ed.field;
  const baseDir = view.state.doc.base_dir;
  const loadInput = h("input", { type: "text", class: "wide",
                                 placeholder: "path to load from (relative to the document dir)" });

  return h("div", {},
    h("pre", { class: "block", text: ed.bytes_text ?? "" }),
    h("div", { class: "input-row" },
      h("label", { text: "Load from file:" }), loadInput,
      btn("Load", () => {
        const path = loadInput.value.trim();
        if (!path) { toast("Enter a path first.", true); return; }
        run("bytes_load", { name, path });
      })),
    h("div", { class: "btn-row" },
      btn("Save…", () => {
        pathPickerModal({
          title: "Save bytes",
          startPath: baseDir,
          initialText: `${name}.bin`,
          onPick: (picked) => run("bytes_save", { name, path: picked }),
        });
      }),
      btn("Clear", async () => {
        if (!window.confirm(`Clear bytes field ${name}?`)) return;
        await run("clear_field", { name });
      })));
}

function buildRepeatedMessageEditor(ed) {
  const name = ed.field;
  const items = ed.items ?? [];

  function markSelection() {
    [...list.children].forEach((row, index) =>
      row.classList.toggle("selected", index === cursor.rmIndex));
  }

  const list = h("div", { class: "value-list" },
    ...(items.length
      ? items.map((text, index) => h("div", {
          class: `item${index === cursor.rmIndex ? " selected" : ""}`,
          text: `[${index}] ${text}`,
          onclick: () => { cursor.rmIndex = index; markSelection(); },
          ondblclick: () => run("descend", { name, index }),
        }))
      : [h("div", { class: "empty",
                    text: "No items yet. Click Add to create an embedded message item." })]));

  const requireSelection = (what) => {
    if (cursor.rmIndex < 0 || cursor.rmIndex >= items.length) {
      toast(`Select an item to ${what}.`);
      return null;
    }
    return cursor.rmIndex;
  };

  return h("div", {},
    h("div", { class: "btn-row" },
      btn("Add", () => {
        cursor.rmIndex = items.length;          // the new item will be last
        run("repeated_add", { name });
      }),
      btn("Remove", async () => {
        const index = requireSelection("remove");
        if (index == null) return;
        if (!window.confirm(`Remove ${name}[${index}]?`)) return;
        await run("repeated_remove", { name, index });
      }),
      btn("Move Up", () => {
        const index = requireSelection("move up");
        if (index == null || index === 0) return;          // silent no-op at the top
        cursor.rmIndex = index - 1;
        run("repeated_move", { name, index, delta: -1 });
      }),
      btn("Move Down", () => {
        const index = requireSelection("move down");
        if (index == null || index >= items.length - 1) return;   // silent at the bottom
        cursor.rmIndex = index + 1;
        run("repeated_move", { name, index, delta: +1 });
      }),
      btn("Open selected", () => {
        const index = requireSelection("open");
        if (index == null) return;
        run("descend", { name, index });
      })),
    list);
}

function buildRepeatedScalarEditor(ed) {
  const name = ed.field;
  const baseDir = view.state.doc.base_dir;
  const values = ed.values_preview ?? [];
  const count = ed.count ?? 0;

  const indexInput = h("input", { type: "text", class: "narrow",
                                  value: String(Math.min(cursor.repIndex, Math.max(count - 1, 0))) });
  const valueInput = h("input", { type: "text", class: "wide",
                                  value: values[cursor.repIndex] ?? "" });
  const fileInfoEl = ed.file_like ? h("pre", { class: "block", hidden: true }) : null;

  const readIndex = () => {
    const parsed = parseInt(indexInput.value, 10);
    return Number.isFinite(parsed) ? parsed : cursor.repIndex;
  };

  function syncValueToIndex() {
    const index = readIndex();
    valueInput.value = values[index] ?? "";
    if (fileInfoEl) refreshFileInfo(name, index, fileInfoEl);
  }

  function doSet() {
    cursor.repIndex = readIndex();
    run("repeated_set", { name, index: cursor.repIndex, value: valueInput.value });
  }

  valueInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); doSet(); }
  });
  indexInput.addEventListener("change", syncValueToIndex);

  const controls = h("div", { class: "input-row" },
    h("label", { text: "Index:" }), indexInput,
    h("label", { text: "Value:" }), valueInput,
    btn("Set", doSet));

  if (ed.file_like) {
    controls.append(btn("Browse file…", () => {
      pathPickerModal({
        title: "Select file",
        startPath: baseDir,
        onPick: (picked) => { valueInput.value = picked; doSet(); },
      });
    }));
  }

  const listOrSummary = ed.large
    ? h("pre", { class: "block", text: ed.summary ?? "" })
    : h("div", { class: "value-list" },
        ...(values.length
          ? values.map((text, index) => h("div", {
              class: `item${index === cursor.repIndex ? " selected" : ""}`,
              text,
              onclick: () => {
                cursor.repIndex = index;
                [...listOrSummary.children].forEach((row, i) =>
                  row.classList.toggle("selected", i === index));
                valueInput.value = text;
                if (fileInfoEl) refreshFileInfo(name, index, fileInfoEl);
              },
              ondblclick: () => run("open_reference", { name, index }),
            }))
          : [h("div", { class: "empty",
                        text: "No values yet. Click Add or Import to add values." })]));

  return h("div", {},
    controls,
    fileInfoEl,
    h("div", { class: "btn-row" },
      btn("Add", () => run("repeated_add", { name })),
      btn("Remove", async () => {
        const index = readIndex();
        if (!(0 <= index && index < count)) { toast("Select or set a valid index to remove."); return; }
        if (!window.confirm(`Remove index ${index}?`)) return;
        await run("repeated_remove", { name, index });
      }),
      btn("Move Up", () => {
        const index = readIndex();
        if (!(0 <= index && index < count) || index === 0) return;
        cursor.repIndex = index - 1;
        run("repeated_move", { name, index, delta: -1 });
      }),
      btn("Move Down", () => {
        const index = readIndex();
        if (!(0 <= index && index < count) || index >= count - 1) return;
        cursor.repIndex = index + 1;
        run("repeated_move", { name, index, delta: +1 });
      }),
      btn("Import…", () => {
        pathPickerModal({
          title: "Import repeated values",
          startPath: baseDir,
          onPick: (picked) => run("repeated_import", { name, path: picked }),
        });
      }),
      btn("Export…", () => {
        pathPickerModal({
          title: "Export repeated values",
          startPath: baseDir,
          initialText: `${name}.txt`,
          onPick: (picked) => run("repeated_export", { name, path: picked }),
        });
      }),
      btn("Clear", async () => {
        if (!window.confirm("Clear all values in this repeated field?")) return;
        await run("repeated_clear", { name });
      }),
      btn("Refresh", () => run("select", { name }))),
    listOrSummary);

  // Prime the reference inspector for file-like string fields.
  if (fileInfoEl && ed.file_like) refreshFileInfo(name, cursor.repIndex, fileInfoEl);
}

/* Fetch inspection text for one repeated-scalar item; a generation counter
   discards answers that arrive after the panel has moved on. */
async function refreshFileInfo(name, index, element) {
  const generation = renderGeneration;
  const envelope = await apiCommand("inspect_reference", { name, index });
  if (generation !== renderGeneration || !element.isConnected) return;
  if (envelope.ok) {
    element.textContent = envelope.info;
    element.hidden = false;
  }
}

// ---------------------------------------------------------------------------
// Toolbar actions.
// ---------------------------------------------------------------------------

function wireToolbar() {
  $("#btn-new").addEventListener("click", () => {
    if (!confirmDiscard("start a new blank message")) return;
    typePickerModal({
      message: "Create a blank message of root type:",
      types: view.state ? view.state.registry : [],
      initial: view.state ? view.state.doc.root_type : "System",
      onPick: (type) => run("new", { type }),
    });
  });

  $("#btn-open").addEventListener("click", () => {
    if (!confirmDiscard("open another file")) return;
    pathPickerModal({
      title: "Open XCMessages file",
      startPath: view.state ? view.state.doc.base_dir : "",
      onPick: (path) => run("open", { path }),
    });
  });

  $("#btn-save").addEventListener("click", () => run("save", {}));

  $("#btn-saveas").addEventListener("click", async () => {
    const envelope = await apiCommand("suggest_save", {});
    if (!envelope.ok) { toast(envelope.error, true); return; }
    saveAsModal(envelope.suggestion);
  });

  $("#btn-scan").addEventListener("click", async () => {
    const envelope = await run("scan", {});
    if (envelope.ok) scanModal(envelope.sections);
  });

  $("#btn-about").addEventListener("click", aboutModal);

  $("#btn-quit").addEventListener("click", async () => {
    if (!confirmDiscard("stop the editor server")) return;
    await apiCommand("shutdown", {});
    toast("Editor server stopping — you can close this tab.");
  });
}

function saveAsModal(suggestion) {
  pathPickerModal({
    title: "Save XCMessages file",
    startPath: view.state ? view.state.doc.base_dir : "",
    initialText: suggestion ? suggestion.name : "",
    onPick: (path) => run("save", { path }),   // format is guessed from the suffix
  });
}

// ---------------------------------------------------------------------------
// Global interactions: Ctrl+S saves, the splitter drags, unsaved changes guard.
// ---------------------------------------------------------------------------

function wireGlobalKeys() {
  document.addEventListener("keydown", (event) => {
    if (!event.key) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      run("save", {});
    }
  });
}

function wireSplitter() {
  const splitter = $("#splitter");
  const split = $("#split");

  splitter.addEventListener("mousedown", (event) => {
    event.preventDefault();
    document.body.classList.add("dragging");

    const onMove = (moveEvent) => {
      const rect = split.getBoundingClientRect();
      const percent = Math.min(Math.max(((moveEvent.clientX - rect.left) / rect.width) * 100, 15), 85);
      document.documentElement.style.setProperty("--tree-col", `${percent}%`);
    };
    const onUp = () => {
      document.body.classList.remove("dragging");
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  });
}

function wireUnloadGuard() {
  window.addEventListener("beforeunload", (event) => {
    if (view.state && view.state.doc.dirty) {
      event.preventDefault();          // browser shows its own discard prompt
      event.returnValue = "";
    }
  });
}

// ---------------------------------------------------------------------------
// Boot.
// ---------------------------------------------------------------------------

async function init() {
  wireToolbar();
  wireGlobalKeys();
  wireSplitter();
  wireUnloadGuard();

  const envelope = await apiState();
  if (!envelope.ok) {
    $("#status-text").textContent = envelope.error;
    toast(envelope.error, true);
    return;
  }
  apply(envelope);
}

init();
