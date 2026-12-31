"use strict";
(() => {
  const model = /*MODEL*/;
  const byId = id => document.getElementById(id);
  const projects = new Map(model.projects.map(p => [p.id, p]));
  const selected = new Set(model.initial.projects);
  const values = new Map();
  const boxes = new Map();
  const fields = new Map();
  const search = byId("search");
  const scope = byId("scope");
  const preset = byId("preset");
  const flow = byId("flow");
  const inspector = byId("inspector");
  const mobile = window.matchMedia("(max-width: 820px)");
  const preview = byId("preview");
  const tabs = [byId("projects-tab"), byId("study-tab")];
  const compactNames = {rtdip: "RTDIP", sef: "SEF", ores: "ORES", urpx: "URPX"};
  const svg = "http://www.w3.org/2000/svg";

  function node(tag, text, css) {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (css) element.className = css;
    return element;
  }

  function count(attribute, value) {
    for (const span of document.querySelectorAll(attribute)) span.textContent = value;
  }

  function filter() {
    const query = search.value.trim().toLowerCase();
    const visible = [];
    for (const p of model.projects) {
      const match = (!scope.value || p.scope === scope.value) &&
        [p.name, p.id, p.summary, p.operation].some(s => s.toLowerCase().includes(query));
      boxes.get(p.id).closest("li").hidden = !match;
      if (match) visible.push(p.id);
    }
    byId("all").textContent = query || scope.value ? "Select results" : "Select all";
    byId("all").disabled = visible.every(id => selected.has(id));
    byId("nothing").hidden = visible.length > 0;
    count("[data-found]", visible.length);
    return visible;
  }

  function addProject(project) {
    const row = node("li");
    const label = node("label", "", "project");
    const box = node("input");
    box.type = "checkbox";
    box.value = project.id;
    box.setAttribute("aria-label", project.name);
    box.addEventListener("change", () => {
      if (box.checked) selected.add(project.id);
      else selected.delete(project.id);
      refresh();
    });
    boxes.set(project.id, box);
    const detail = node("span");
    detail.append(node("strong", project.name), node("small", project.summary));
    label.title = project.operation;
    label.append(box, detail, node("span", project.scope, "scope"));
    row.append(label);
    byId("catalog").append(row);
  }

  function removeButton(p, index) {
    const button = node("button");
    button.type = "button";
    button.setAttribute("aria-label", "Remove " + p.name);
    const icon = document.createElementNS(svg, "svg");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg, "path");
    path.setAttribute("d", "M5 5 19 19M5 19 19 5");
    icon.append(path);
    button.append(icon);
    button.addEventListener("click", () => {
      selected.delete(p.id);
      refresh();
      const buttons = flow.querySelectorAll("button");
      (buttons[index] || buttons[index - 1] || preset).focus();
    });
    return button;
  }

  function addField(key) {
    const spec = model.fields[key];
    const label = model.labels[key];
    const group = node("fieldset", "", spec.length ? "vector" : "");
    const row = node("div", "", spec.length > 4 ? "samples long" : "samples");
    const inputs = values.get(key).map((value, index) => {
      const input = node("input");
      input.type = "text";
      input.inputMode = spec.low < 0 ? "text" : "numeric";
      input.id = key + "-" + index;
      input.value = value;
      input.autocomplete = "off";
      input.spellcheck = false;
      input.title = range(key);
      input.setAttribute("aria-label", label + (spec.length ? " " + (index + 1) : ""));
      input.addEventListener("input", () => {
        values.get(key)[index] = input.value;
        validate();
      });
      row.append(input);
      return input;
    });
    group.append(node("legend", label), row);
    byId("fields").append(group);
    fields.set(key, inputs);
  }

  function range(key) {
    const spec = model.fields[key];
    return model.labels[key] + " requires integers from " + spec.low + " to " + spec.high +
      (spec.step > 1 ? " in steps of " + spec.step : "") + ".";
  }

  function validate() {
    const params = {};
    let message = "";
    function reject(inputs, error) {
      if (!message) message = error;
      for (const input of inputs) input.setAttribute("aria-invalid", "true");
    }
    for (const [key, inputs] of fields) {
      const spec = model.fields[key];
      const numbers = inputs.map(input => {
        input.removeAttribute("aria-invalid");
        const n = Number(input.value);
        if (!/^-?[0-9]+$/.test(input.value) || !Number.isSafeInteger(n) ||
            n < spec.low || n > spec.high || (n - spec.low) % spec.step) {
          reject([input], range(key));
        }
        return n;
      });
      params[key] = spec.length ? numbers : numbers[0];
    }
    if (params.prices_eur_per_mwh && new Set(params.prices_eur_per_mwh).size !== 6)
      reject(fields.get("prices_eur_per_mwh"), "Use six different hourly prices.");
    if (params.peaks_a && params.peaks_a.some((v, i, samples) => i && v <= samples[i - 1]))
      reject(fields.get("peaks_a"), "Enter four peak currents in strictly increasing order.");
    if (params.first_isp + params.isp_count > 97)
      reject([...fields.get("first_isp"), ...fields.get("isp_count")], "End within the 96 settlement periods.");
    if (params.separation_after >= params.path_vertices)
      reject(fields.get("separation_after"), "Split the path before the last vertex.");
    if ((selected.has("opensynth") || selected.has("smart-hems-benchmark")) &&
        new Set(params.readings_kwh).size < 2)
      reject(fields.get("readings_kwh"), "Use at least two different quarter-hour readings.");
    byId("error").textContent = message;
    byId("error").hidden = !message;
    const invalid = !selected.size || !!message;
    byId("download").disabled = byId("view").disabled = invalid;
    if (invalid) return null;
    return JSON.stringify({
      revision: model.initial.revision, mode: model.initial.mode,
      projects: [...selected].sort(), parameters: params
    }, null, 2) + "\n";
  }

  function previewImages() {
    byId("images").hidden = !selected.size;
    if (!selected.size) return;
    const arch = byId("platform").value;
    if (arch === "both") {
      const sizes = [...selected].flatMap(id => Object.values(projects.get(id).archive_bytes));
      const scratch = Math.ceil(Math.max(...sizes) / 1048576);
      byId("storage").textContent = "ARM64 + AMD64";
      byId("restore-size").textContent = "Pack the selection into a new file, selection.tar. Shared layers travel once. " +
        "Reserve space for both files and " + scratch + " MiB of temporary space for the largest image.";
      byId("restore-command").textContent = 'python3 -B -S -m lfe portable --study "$HOME/mog-study/study.json" ' +
        '--from-media all "$HOME/mog-study/projects.tar" --output "$HOME/mog-study/selection.tar"';
      return;
    }
    const bytes = [...selected].reduce((sum, id) => sum + projects.get(id).archive_bytes[arch], 0);
    byId("storage").textContent = arch.toUpperCase() + " · " + Math.ceil(bytes / 1048576) + " MiB";
    byId("restore-size").textContent = "The selected image files total " + bytes.toLocaleString("en-US") +
      " bytes. Allow extra space for the original archive and for runtime storage.";
    byId("restore-command").textContent = 'python3 -B -S -m lfe verify-portable all --archive "$HOME/mog-study/projects.tar" ' +
      '--arch ' + arch + ' --only-study "$HOME/mog-study/study.json" --output "$HOME/mog-study/images"';
  }

  function previewGroups() {
    const projectsInOrder = model.order.filter(id => selected.has(id)).map(id => projects.get(id));
    const limit = byId("parallelism");
    byId("schedule").hidden = !selected.size;
    if (!selected.size) return;
    if (limit.options.length !== selected.size) {
      const concurrency = Math.min(Number(limit.value || 1), selected.size);
      limit.replaceChildren(...projectsInOrder.map((_, i) => new Option(String(i + 1), String(i + 1))));
      limit.value = String(concurrency);
    }

    const sources = new Map();
    const groups = [];
    for (const project of projectsInOrder) {
      const inputs = [...new Set(project.consumes.map(name => sources.get(name)).filter(Boolean))];
      let group = groups[groups.length - 1];
      if (!group || group.length === Number(limit.value) || group.some(job => inputs.includes(job.project.id))) {
        group = [];
        groups.push(group);
      }
      group.push({project, inputs});
      for (const name of project.produces) sources.set(name, project.id);
    }
    const list = byId("batches");
    list.replaceChildren();
    for (const [i, jobs] of groups.entries()) {
      const group = node("li");
      const memory = jobs.reduce((sum, job) => sum + job.project.memory_mib, 0);
      const heading = node("div", "", "batch-heading");
      heading.append(node("strong", "Group " + (i + 1)), node("span", jobs.length + " CPU · " + memory + " MiB"));
      group.append(heading);
      for (const {project, inputs} of jobs) {
        const line = node("p", compactNames[project.id] || project.name);
        if (inputs.length) {
          const names = inputs.map(id => compactNames[id] || projects.get(id).name);
          line.append(node("span", "Uses " + names.join(", ")));
        }
        group.append(line);
      }
      list.append(group);
    }
    byId("batch-count").textContent = groups.length + (groups.length === 1 ? " group" : " groups");
    byId("batch-command").textContent = 'python3 -B -S -m lfe batches --study "$HOME/mog-study/study.json" --parallelism ' + limit.value;
  }

  function refresh() {
    previewGroups();
    previewImages();
    for (const [id, box] of boxes) box.checked = selected.has(id);
    const match = model.presets.findIndex(p => p.projects.length === selected.size &&
      p.projects.every(id => selected.has(id)));
    preset.value = match < 0 ? "" : String(match);
    const sequence = model.order.filter(id => selected.has(id)).map(id => projects.get(id));
    const required = new Set(sequence.flatMap(p => p.fields));
    flow.replaceChildren();
    sequence.forEach((p, index) => {
      const previous = sequence[index - 1];
      const linked = previous && previous.produces.some(port => p.consumes.includes(port));
      const item = node("li", "", linked ? "linked" : "");
      item.title = p.name + " · " + p.operation;
      item.append(node("span", compactNames[p.id] || p.name), removeButton(p, index));
      flow.append(item);
    });
    fields.clear();
    byId("fields").replaceChildren();
    for (const key of model.field_order) if (required.has(key)) addField(key);
    byId("start").hidden = selected.size > 0;
    byId("editor").hidden = byId("clear").disabled = !selected.size;
    count("[data-selected]", selected.size);
    byId("feedback").textContent = selected.size + (selected.size === 1 ? " project selected" : " projects selected");
    filter();
    validate();
  }

  function reset(initial = {}) {
    for (const [key, spec] of Object.entries(model.fields)) {
      const value = initial[key] ?? spec.standard;
      values.set(key, (spec.length ? value : [value]).map(String));
    }
    refresh();
  }

  function tab(current) {
    for (const item of tabs) {
      const active = item === current;
      item.setAttribute("aria-selected", String(active));
      item.tabIndex = active ? 0 : -1;
      byId(item.getAttribute("aria-controls")).classList.toggle("active", active);
    }
    current.focus({preventScroll: true});
    const top = document.querySelector(".workspace").getBoundingClientRect().top;
    if (top < current.offsetHeight) window.scrollBy(0, top - current.offsetHeight);
  }

  for (const item of tabs) {
    item.addEventListener("click", () => tab(item));
    item.addEventListener("keydown", event => {
      if (["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) {
        event.preventDefault();
        if (event.key === "Home") tab(tabs[0]);
        else if (event.key === "End") tab(tabs[1]);
        else tab(tabs.find(other => other !== item));
      }
    });
  }
  for (const project of model.projects) addProject(project);
  for (const type of [...new Set(model.projects.map(p => p.scope))].sort()) scope.add(new Option(type, type));
  const custom = new Option("Custom selection", "");
  custom.disabled = true;
  preset.add(custom);
  model.presets.forEach((p, i) => preset.add(new Option(p.label, String(i))));
  preset.addEventListener("change", () => {
    selected.clear();
    for (const id of model.presets[Number(preset.value)].projects) selected.add(id);
    search.value = scope.value = "";
    inspector.scrollTop = 0;
    refresh();
    if (mobile.matches) tab(tabs[1]);
  });
  byId("platform").addEventListener("change", previewImages);
  byId("parallelism").addEventListener("change", previewGroups);
  search.addEventListener("input", filter);
  scope.addEventListener("change", filter);
  byId("all").addEventListener("click", () => {
    for (const id of filter()) selected.add(id);
    refresh();
  });
  byId("clear").addEventListener("click", () => {
    selected.clear();
    refresh();
    if (mobile.matches) tab(tabs[0]);
    else search.focus();
  });
  byId("reset").addEventListener("click", () => reset());
  byId("view").addEventListener("click", () => {
    const json = validate();
    if (json) {
      byId("json").textContent = json;
      preview.showModal();
    }
  });
  byId("close").addEventListener("click", () => preview.close());
  byId("download").addEventListener("click", () => {
    const json = validate();
    if (!json) return;
    const url = URL.createObjectURL(new Blob([json], {type: "application/json"}));
    const link = node("a");
    link.href = url;
    link.download = "study.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  });
  reset(model.initial.parameters);
})();
