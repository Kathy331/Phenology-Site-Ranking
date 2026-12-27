const state = {
  source: "empty",
  sites: [],
  annotations: {},
  weights: null,
  defaultWeights: null,
  tags: [],
  selected: null,
  drafts: {},
  saveTimer: null,
  section: "golden",
  golden: null,
  goldenView: "golden",
  rankView: "estimated",
  goldenSelected: null,
  poll: null,
  map: null,
  mapLayer: null,
  layer: "normal",
  overlay: null,
  box: null,
  boxedId: null,
  photoPoll: null,
  zoomPanes: [],
  zoomIndex: 0,
  zoomDrag: null,
  openPhase: null,
  phenology: null,
  flagCount: 0,
  masks: [],
  maskIndex: 0,
  showcase: false,
};

const rankList = document.getElementById("rank-list");
const detail = document.getElementById("detail");
const sliders = document.getElementById("sliders");
const calibration = document.getElementById("calibration");
const statusEl = document.getElementById("save-status");
const crumbCurrent = document.getElementById("crumb-current");
const goldenList = document.getElementById("golden-list");
const goldenLoading = document.getElementById("golden-loading");
const goldenResults = document.getElementById("golden-results");
const goldenPhase = document.getElementById("golden-phase");
const goldenCount = document.getElementById("golden-count");
const goldenBar = document.getElementById("golden-bar");
const goldenSummary = document.getElementById("golden-summary");
const SECTION_LABEL = {
  golden: "Golden",
  ranking: "Ranking",
  site: "Site",
  weights: "Weights",
  // methods: "Methods",
  about: "About",
};

document.querySelectorAll("[data-section]").forEach((button) => {
  button.addEventListener("click", () => showSection(button.dataset.section));
});

function showSection(name) {
  state.section = name;
  document.querySelectorAll("[data-section]").forEach((button) => {
    const on = button.dataset.section === name;
    button.classList.toggle("active", on);
    if (on) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  for (const id of Object.keys(SECTION_LABEL)) {
    document.getElementById("panel-" + id).hidden = id !== name;
  }
  updateCrumb();
  if (name === "golden" && state.map) {
    requestAnimationFrame(() => state.map.invalidateSize());
  }
  if (name === "ranking") render();
}

function updateCrumb() {
  const label = SECTION_LABEL[state.section];
  const site = state.sites.find((item) => item.id === state.selected);
  crumbCurrent.textContent = state.section === "site" && site ? `${label} / ${site.site} ${site.year}` : label;
}

document.getElementById("reset-weights").addEventListener("click", () => {
  if (!state.defaultWeights) return;
  state.weights = structuredClone(state.defaultWeights);
  renderSliders();
  scheduleSaveWeights();
});
document.getElementById("golden-run").addEventListener("click", runGolden);
document.getElementById("golden-download").addEventListener("click", () => downloadSites(visibleGoldenSites(), "golden-sites.csv"));
document.getElementById("show-golden").addEventListener("click", () => setGoldenView("golden"));
document.getElementById("show-passed").addEventListener("click", () => setGoldenView("passed"));
document.getElementById("show-estimated").addEventListener("click", () => setRankView("estimated"));
document.getElementById("show-review").addEventListener("click", () => setRankView("review"));
document.getElementById("import-files").addEventListener("change", importFiles);
document.getElementById("load-golden").addEventListener("click", loadGoldenSites);
document.getElementById("download-sheet").addEventListener("click", downloadRankSheet);
document.getElementById("measure-photos").addEventListener("click", measurePhotos);
document.getElementById("zoom-gallery").addEventListener("wheel", (event) => {
  const pane = paneFromEvent(event);
  if (!pane) return;
  event.preventDefault();
  selectPane(pane.index);
  setZoom(pane.scale * (event.deltaY < 0 ? 1.1 : 0.9));
}, { passive: false });
document.getElementById("zoom-gallery").addEventListener("pointerdown", (event) => {
  const pane = paneFromEvent(event);
  if (!pane) return;
  selectPane(pane.index);
  state.zoomDrag = { index: pane.index, x: event.clientX, y: event.clientY, left: pane.x, top: pane.y };
});
document.getElementById("zoom-gallery").addEventListener("pointermove", (event) => {
  if (!state.zoomDrag) return;
  const pane = state.zoomPanes[state.zoomDrag.index];
  if (!pane) return;
  pane.x = state.zoomDrag.left + (event.clientX - state.zoomDrag.x);
  pane.y = state.zoomDrag.top + (event.clientY - state.zoomDrag.y);
  paintZoom(pane);
});
document.getElementById("zoom-gallery").addEventListener("pointerup", () => {
  state.zoomDrag = null;
});
document.querySelectorAll(".layer").forEach((button) => {
  button.addEventListener("mouseenter", () => showLayerNote(button.dataset.layer, false));
  button.addEventListener("mouseleave", () => showLayerNote(state.layer, false));
  button.addEventListener("focus", () => showLayerNote(button.dataset.layer, false));
  button.addEventListener("blur", () => showLayerNote(state.layer, false));
  button.addEventListener("click", () => selectLayer(button.dataset.layer));
});

async function load() {
  const response = await fetch("/api/state");
  if (!response.ok) {
    statusEl.textContent = "The page data could not be loaded.";
    return;
  }
  const payload = await response.json();
  state.source = payload.source;
  state.sites = payload.sites || [];
  state.annotations = payload.annotations || {};
  state.weights = payload.weights;
  state.defaultWeights = payload.defaults ? structuredClone(payload.defaults) : null;
  state.tags = payload.tags || [];
  state.showcase = Boolean(payload.showcase);
  applyShowcase();
  if (!state.sites.some((site) => site.id === state.selected)) {
    state.selected = state.sites[0] ? state.sites[0].id : null;
  }
  renderSliders();
  render();
}

function applyShowcase() {
  document.body.classList.toggle("showcase", state.showcase);
  const banner = document.getElementById("showcase-banner");
  if (banner) banner.hidden = !state.showcase;
  document.querySelectorAll(".showcase-only").forEach((node) => {
    node.hidden = !state.showcase;
  });
  const about = document.getElementById("about-working");
  if (about && state.showcase) {
    about.textContent = "This page shows the saved golden-site list and ranking. Download the Golden table if you want the CSV.";
  }
}

function rankedRows() {
  const rows = state.sites.map((site) => Object.assign({}, site, {
    note: (state.annotations[site.id] || {}).note || "",
  }));
  rows.sort((a, b) => (b.rank_score ?? -Infinity) - (a.rank_score ?? -Infinity) || a.site.localeCompare(b.site) || a.year - b.year);
  rows.forEach((row, index) => {
    row.rank = index + 1;
  });
  return { ranked: rows };
}

function render() {
  if (state.source !== "golden") {
    calibration.replaceChildren();
    const text = document.createElement("p");
    text.textContent = "Save a golden-site file on the Golden tab. Ranking and Site use that file.";
    calibration.append(text);
    rankList.replaceChildren();
    renderDetail(null);
    updateCrumb();
    return;
  }
  const { ranked } = rankedRows();
  calibration.replaceChildren();
  const text = document.createElement("p");
  const unchecked = state.sites.filter((site) => site.ndvi_spin_up === null || site.ndvi_spin_up === undefined || site.gcc_spin_up === null || site.gcc_spin_up === undefined).length;
  text.textContent = unchecked
    ? `${ranked.length} sites in the rank, best first. ${unchecked} still need Measure photos before NDVI and GCC spin-up are checked.`
    : `${ranked.length} sites in the rank, best first.`;
  calibration.append(text);
  setRankViewButtons();
  rankList.replaceChildren(...ranked.map((row) => siteRow(row)));
  const selected = ranked.find((row) => row.id === state.selected);
  renderDetail(selected || null);
  updateCrumb();
}

function siteRow(row) {
  const tr = document.createElement("tr");
  tr.className = "site-row" + (row.id === state.selected ? " is-selected" : "");
  tr.tabIndex = 0;
  const select = () => {
    state.selected = row.id;
    showSection("site");
    render();
  };
  tr.addEventListener("click", select);
  tr.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      select();
    }
  });
  tr.append(
    cell(String(row.rank)),
    cell(row.site),
    cell(String(row.year)),
    cell(vegLabel(row.site)),
    numCellText(row.blur === null || row.blur === undefined ? "—" : String(row.blur)),
    cell(spinLabel(row.ndvi_spin_up)),
    cell(spinLabel(row.gcc_spin_up)),
    cell(rankSheetValue(row, "distance")),
    cell(rankSheetValue(row, "angle")),
    cell(rankSheetValue(row, "clarity")),
    cell(rankSheetValue(row, "stability")),
    cell("--"),
    numCellText(row.mask_count === null || row.mask_count === undefined ? "—" : String(row.mask_count)),
    cell(rankSheetValue(row, "canopy")),
    cell(rankSheetValue(row, "forest")),
    cell(rankSheetValue(row, "mask_quality")),
  );
  if (state.rankView === "review") tr.append(cell(rankNote(row)));
  return tr;
}

function setRankView(view) {
  state.rankView = view;
  render();
}

function setRankViewButtons() {
  const estimated = document.getElementById("show-estimated");
  const review = document.getElementById("show-review");
  const noteHead = document.getElementById("rank-note-head");
  if (estimated) estimated.className = state.rankView === "estimated" ? "primary" : "secondary";
  if (review) review.className = state.rankView === "review" ? "primary" : "secondary";
  if (noteHead) noteHead.hidden = state.rankView !== "review";
}

function rankSheetValue(row, key) {
  if (state.rankView !== "review") return "--";
  const value = (state.annotations[row.id] || {})[key];
  if (!value) return "--";
  const group = REVIEW_GROUPS.find((item) => item.key === key);
  const option = group && group.options.find(([saved]) => saved === value);
  return option ? option[1] : value;
}

function rankNote(row) {
  const note = ((state.annotations[row.id] || {}).note || "").trim();
  return note || "--";
}

function spinLabel(value) {
  if (value === true) return "yes";
  if (value === false) return "no";
  return "not checked";
}

const VEG_NAMES = {
  AG: "Agriculture",
  DB: "Deciduous broadleaf",
  DN: "Deciduous needleleaf",
  EB: "Evergreen broadleaf",
  EN: "Evergreen needleleaf",
  GR: "Grassland",
  MX: "Mixed vegetation",
  NV: "Non-vegetated",
  RF: "Reference panel",
  SH: "Shrub",
  TN: "Tundra",
  UN: "Understory",
  WL: "Wetland",
  WT: "Wetland",
  XX: "Unspecified",
};

function vegLabel(site) {
  const parts = String(site || "").split("_");
  if (parts.length < 3) return "—";
  const code = parts[parts.length - 2];
  return VEG_NAMES[code] || code;
}

function renderDetail(row) {
  detail.replaceChildren();
  const siteHead = document.getElementById("site-head");
  const siteTop = document.getElementById("site-top");
  const notes = document.getElementById("site-notes");
  siteHead.replaceChildren();
  notes.replaceChildren();
  const curves = document.getElementById("site-curves");
  if (curves) curves.replaceChildren();
  const curveNote = document.getElementById("curve-note");
  if (curveNote) {
    curveNote.hidden = true;
    curveNote.textContent = "";
  }
  clearPhotos();
  clearMasks();
  state.phenology = null;
  if (!row) {
    siteTop.hidden = true;
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = state.source === "golden"
      ? "Select a camera-year from the ranking."
      : "Import a site file on Ranking.";
    detail.append(empty);
    return;
  }
  siteTop.hidden = false;
  notes.append(noteEditor(row));
  const head = document.createElement("div");
  head.className = "detail-head";
  const titles = document.createElement("div");
  const h = document.createElement("h2");
  h.textContent = row.rank ? `${row.rank}. ${row.site} ${row.year}` : `${row.site} ${row.year}`;
  const meta = document.createElement("p");
  meta.className = "meta";
  meta.textContent = `${formatCoord(row.lat)}, ${formatCoord(row.lon)}`;
  titles.append(h, meta);
  const veg = document.createElement("p");
  veg.className = "score-lg";
  veg.textContent = vegLabel(row.site);
  head.append(titles, veg);
  siteHead.append(head);

  const waiting = document.createElement("p");
  waiting.className = "hint";
  waiting.textContent = row.phases ? "Loading the GCC and NDVI curves." : "Measure photos on Ranking to draw the curves and pull the phase photos.";
  if (curves) curves.append(waiting);
  if (row.photo_error) {
    const missing = document.createElement("p");
    missing.className = "hint";
    missing.textContent = row.photo_error;
    detail.append(missing);
  }
  loadPhenology(row);

  const scroll = document.createElement("div");
  scroll.className = "table-scroll";
  const table = document.createElement("table");
  const headRow = document.createElement("tr");
  for (const label of ["Measure", "Value"]) {
    const th = document.createElement("th");
    th.textContent = label;
    headRow.append(th);
  }
  table.append(headRow);
  const measures = [
    ["NDVI CV", formatCv(row.cv_ndvi)],
    ["Water %", formatPercent(row.water_pct)],
    ["Urban %", formatPercent(row.urban_pct)],
    ["Blur", row.blur === null || row.blur === undefined ? "—" : String(row.blur)],
    ["Blur compared with the same phase", row.blur_rel === null || row.blur_rel === undefined ? "—" : String(row.blur_rel)],
    ["Mask count", row.mask_count === null || row.mask_count === undefined ? "—" : String(row.mask_count)],
    ["Canopy blobs", row.blobs === null || row.blobs === undefined ? "—" : String(row.blobs)],
    ["Distance estimate", row.distance || "not measured"],
    ["NDVI spin-up", spinLabel(row.ndvi_spin_up)],
    ["GCC spin-up", spinLabel(row.gcc_spin_up)],
  ];
  for (const [label, value] of measures) {
    const tr = document.createElement("tr");
    tr.append(cell(label), cell(value));
    table.append(tr);
  }
  scroll.append(table);
  detail.append(scroll);
}

const REVIEW_GROUPS = [
  {
    key: "angle",
    label: "Angle",
    prompt: "Which way is the camera looking?",
    layout: "pair",
    options: [
      ["top to down", "Top to down"],
      ["down to top", "Down to top"],
      ["side", "Side"],
    ],
  },
  {
    key: "distance",
    label: "Distance",
    prompt: "How far is the canopy?",
    layout: "pair",
    options: [
      ["farther", "Farther"],
      ["too close", "Too close"],
    ],
  },
  {
    key: "clarity",
    label: "Image clarity",
    prompt: "How clear is the photo?",
    layout: "pair",
    options: [
      ["sharp", "Sharp"],
      ["blurry", "Blurry"],
    ],
  },
  {
    key: "stability",
    label: "Camera stability",
    prompt: "Did the camera stay in place?",
    layout: "pair",
    options: [
      ["fixed", "Fixed view"],
      ["moved", "Moved or rotated"],
    ],
  },
  {
    key: "canopy",
    label: "Canopy amount",
    prompt: "How much canopy is in the mask?",
    layout: "pair",
    options: [
      ["many crowns", "Many crowns"],
      ["few crowns", "Few crowns"],
    ],
  },
  {
    key: "forest",
    label: "Forest type",
    prompt: "What forest type is around the camera?",
    layout: "pair",
    options: [
      ["deciduous", "Deciduous"],
      ["evergreen", "Evergreen"],
      ["mixed", "Mixed"],
      ["shrub", "Shrub"],
      ["grass", "Grass"],
    ],
  },
  {
    key: "mask_quality",
    label: "Mask quality",
    prompt: "Is the mask usable?",
    layout: "pair",
    options: [
      ["good", "Good"],
      ["fair", "Fair"],
      ["bad", "Bad"],
    ],
  },
];

function reviewState(siteId) {
  const saved = state.annotations[siteId] || {};
  return {
    tags: saved.tags || [],
    note: state.drafts[siteId] !== undefined ? state.drafts[siteId] : saved.note || "",
    angle: saved.angle || null,
    distance: saved.distance || null,
    clarity: saved.clarity || null,
    stability: saved.stability || null,
    canopy: saved.canopy || null,
    forest: saved.forest || null,
    mask_quality: saved.mask_quality || null,
  };
}

function noteEditor(row) {
  const wrap = document.createElement("div");
  const title = document.createElement("h3");
  title.textContent = "Review";
  const hint = document.createElement("p");
  hint.className = "hint review-hint";
  hint.textContent = state.showcase
    ? "These review choices are the saved notes for this camera-year."
    : "Click one choice in each group. Click the same choice again to clear it.";
  wrap.append(title, hint);
  const current = reviewState(row.id);
  for (const group of REVIEW_GROUPS) {
    const block = document.createElement("div");
    block.className = "review-group";
    const label = document.createElement("p");
    label.className = "review-label";
    label.id = `review-${group.key}`;
    label.textContent = group.label;
    const prompt = document.createElement("p");
    prompt.className = "review-prompt";
    prompt.id = `review-${group.key}-prompt`;
    prompt.textContent = group.prompt;
    const toggles = document.createElement("div");
    toggles.className = "toggles " + group.layout;
    toggles.setAttribute("role", "group");
    toggles.setAttribute("aria-labelledby", `${label.id} ${prompt.id}`);
    for (const [value, text] of group.options) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "toggle" + (current[group.key] === value ? " on" : "");
      button.dataset.group = group.key;
      button.dataset.value = value;
      button.setAttribute("aria-pressed", current[group.key] === value ? "true" : "false");
      button.textContent = text;
      button.disabled = state.showcase;
      button.addEventListener("click", () => {
        if (state.showcase) return;
        const next = reviewState(row.id);
        next[group.key] = next[group.key] === value ? null : value;
        state.annotations[row.id] = next;
        markReviewToggles(wrap, next);
        saveAnnotation(row.id);
      });
      toggles.append(button);
    }
    block.append(label, prompt, toggles);
    wrap.append(block);
  }
  markReviewToggles(wrap, current);
  const noteLabel = document.createElement("label");
  noteLabel.className = "review-label";
  noteLabel.htmlFor = "review-note";
  noteLabel.textContent = "Note";
  const area = document.createElement("textarea");
  area.id = "review-note";
  area.value = current.note;
  area.readOnly = state.showcase;
  markNoteField(area, current.note, current.note);
  area.addEventListener("input", () => {
    if (state.showcase) return;
    state.drafts[row.id] = area.value;
    markNoteField(area, (state.annotations[row.id] || {}).note || "", area.value);
  });
  wrap.append(noteLabel, area);
  if (!state.showcase) {
    const save = document.createElement("button");
    save.type = "button";
    save.className = "save-note primary";
    save.textContent = "Save note";
    save.addEventListener("click", () => {
      const next = reviewState(row.id);
      next.note = area.value;
      state.annotations[row.id] = next;
      delete state.drafts[row.id];
      markNoteField(area, next.note, next.note);
      saveAnnotation(row.id);
    });
    wrap.append(save);
  }
  return wrap;
}

function markNoteField(area, savedNote, currentNote) {
  const previous = Boolean(String(savedNote || "").trim());
  const changed = String(currentNote || "") !== String(savedNote || "");
  const filled = Boolean(String(currentNote || "").trim());
  area.classList.toggle("noted", previous || changed || filled);
}

function markReviewToggles(wrap, current) {
  wrap.querySelectorAll(".toggle").forEach((button) => {
    const on = current[button.dataset.group] === button.dataset.value;
    button.classList.toggle("on", on);
    button.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

function renderSliders() {
  sliders.replaceChildren();
  if (!state.weights) return;
  const traits = state.weights.traits;
  let lastGroup = "";
  for (const [key, spec] of Object.entries(traits)) {
    if (spec.group !== lastGroup) {
      lastGroup = spec.group;
      const label = document.createElement("p");
      label.className = "group-label";
      label.textContent = spec.group === "measured" ? "Measured on the photos" : "From the notes";
      sliders.append(label);
    }
    const block = document.createElement("div");
    block.className = "slider";
    const label = document.createElement("label");
    const name = document.createElement("span");
    name.textContent = spec.label;
    const value = document.createElement("span");
    value.textContent = spec.kind === "bonus" ? `+${spec.max_points}` : String(spec.max_points);
    label.append(name, value);
    const input = document.createElement("input");
    input.type = "range";
    input.min = "0";
    input.max = "20";
    input.step = "1";
    input.value = String(spec.max_points);
    input.disabled = spec.kind === "flag" || state.showcase;
    input.addEventListener("input", () => {
      spec.max_points = Number(input.value);
      value.textContent = spec.kind === "bonus" ? `+${spec.max_points}` : String(spec.max_points);
      scheduleSaveWeights();
    });
    block.append(label, input);
    sliders.append(block);
  }
}

function cell(text) {
  const td = document.createElement("td");
  td.textContent = text;
  return td;
}

function numCellText(text) {
  const td = document.createElement("td");
  td.className = "num";
  td.textContent = text;
  return td;
}

function formatCv(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toFixed(3);
}

function formatPercent(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return (Number(value) * 100).toFixed(1);
}

function formatCoord(value) {
  if (value === null || value === undefined) return "—";
  return Number(value).toFixed(4);
}

function scheduleSaveWeights() {
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(saveWeights, 300);
}

async function saveWeights() {
  statusEl.textContent = "Saving weights…";
  const response = await fetch("/api/weights", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(state.weights),
  });
  statusEl.textContent = response.ok ? "Weights saved." : "Weights could not be saved.";
}

let reviewSave = Promise.resolve();

function saveAnnotation(siteId) {
  reviewSave = reviewSave.then(() => writeAnnotation(siteId), () => writeAnnotation(siteId));
  return reviewSave;
}

let noticeTimer = null;

function showNotice(message) {
  const notice = document.getElementById("notice");
  if (!notice) return;
  notice.hidden = false;
  notice.textContent = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    notice.hidden = true;
  }, 2500);
}

async function writeAnnotation(siteId) {
  const response = await fetch(`/api/annotations/${encodeURIComponent(siteId)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(state.annotations[siteId]),
  });
  if (response.ok) state.annotations[siteId] = await response.json();
  const message = response.ok ? "Review saved." : "Review could not be saved.";
  statusEl.textContent = "";
  showNotice(message);
}

function setGoldenView(view) {
  state.goldenView = view;
  document.getElementById("show-golden").className = view === "golden" ? "primary" : "secondary";
  document.getElementById("show-passed").className = view === "passed" ? "primary" : "secondary";
  renderGolden();
}

function visibleGoldenSites() {
  const sites = (state.golden && state.golden.sites) || [];
  if (state.goldenView === "passed") return sites.filter((site) => site.passed);
  return sites.filter((site) => site.golden);
}

function renderGolden() {
  if (!state.golden) {
    goldenResults.hidden = true;
    return;
  }
  const allSites = state.golden.sites || [];
  const years = [...new Set(allSites.map((site) => site.year))].sort();
  goldenSummary.textContent = years.map((year) => {
    const rows = allSites.filter((site) => site.year === year);
    const both = rows.filter((site) => site.passed).length;
    const golden = rows.filter((site) => site.golden).length;
    return `${year}: ${rows.length} cameras with NDVI, ${both} passed both screens, ${golden} golden.`;
  }).join(" ");
  renderBreakdown(allSites);
  const sites = visibleGoldenSites();
  goldenList.replaceChildren(...sites.map((site) => goldenRow(site)));
  goldenResults.hidden = false;
  renderMap(sites);
  showToolkit();
}

const CV_MAX = 0.2;
const COVER_MAX = 0.1;
const BOX_RADIUS_M = 2000;

function renderBreakdown(sites) {
  const host = document.getElementById("golden-breakdown");
  host.replaceChildren();
  const years = [...new Set(sites.map((site) => site.year))].sort();
  years.forEach((year) => host.append(breakdownYear(sites.filter((site) => site.year === year), year)));
}

function breakdownYear(sites, year) {
  const block = document.createElement("section");
  const num = (site, key) => (typeof site[key] === "number" ? site[key] : null);
  const measured = sites.filter((site) => num(site, "cv_ndvi") !== null && num(site, "water_pct") !== null && num(site, "nonveg_pct") !== null);
  const water = measured.filter((site) => site.water_pct >= COVER_MAX).length;
  const urban = measured.filter((site) => site.urban_pct >= COVER_MAX).length;
  const bare = measured.filter((site) => site.bare_pct >= COVER_MAX).length;
  const nonveg = measured.filter((site) => site.nonveg_pct >= COVER_MAX).length;
  const cv = measured.filter((site) => site.cv_ndvi >= CV_MAX).length;
  const gcc = sites.filter((site) => num(site, "divergence") !== null).length;
  const noSatellite = sites.length - measured.length;

  const heading = document.createElement("p");
  heading.textContent = `${year}`;
  const table = document.createElement("table");
  const head = document.createElement("tr");
  ["Check", "Cameras", "What failed"].forEach((label, index) => {
    const cell = document.createElement("th");
    if (index === 1) cell.className = "num";
    cell.textContent = label;
    head.append(cell);
  });
  const thead = document.createElement("thead");
  thead.append(head);
  const body = document.createElement("tbody");
  [
    ["NDVI CV 0.2 or higher", cv, "Summer greenness inside the box is uneven"],
    ["Water 10% or more", water, "ESA WorldCover water inside the box"],
    ["Urban 10% or more", urban, "ESA WorldCover built up land inside the box"],
    ["Bare ground 10% or more", bare, "ESA WorldCover bare ground. Added to urban for the screen"],
    ["Urban + bare 10% or more", nonveg, "The non-vegetated fraction the screen actually uses"],
    ["No Earth Engine measurement", noSatellite, "The summer satellite box returned no NDVI"],
    ["No GCC score", sites.length - gcc, "NDVI and GCC could not be compared for that year"],
  ].forEach(([check, count, why]) => {
    const row = document.createElement("tr");
    const name = document.createElement("td");
    name.textContent = check;
    const value = document.createElement("td");
    value.className = "num";
    value.textContent = String(count);
    const reason = document.createElement("td");
    reason.textContent = why;
    row.append(name, value, reason);
    body.append(row);
  });
  table.append(thead, body);
  block.append(heading, table);
  return block;
}

function goldenRow(site) {
  const tr = document.createElement("tr");
  tr.className = site.id === state.goldenSelected ? "is-selected" : "";
  tr.tabIndex = 0;
  const select = () => {
    state.goldenSelected = site.id;
    renderGolden();
  };
  tr.addEventListener("click", select);
  tr.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      select();
    }
  });
  tr.append(
    cell(site.site),
    cell(String(site.year)),
    numCellText(formatCoord(site.lat)),
    numCellText(formatCoord(site.lon)),
    numCellText(formatCv(site.cv_ndvi)),
    numCellText(formatPercent(site.water_pct)),
    numCellText(formatPercent(site.urban_pct)),
    numCellText(formatCv(site.divergence)),
    cell(site.golden ? "yes" : "no"),
  );
  return tr;
}

function markerColor(site) {
  if (site.same_place) return "#1f5fa8";
  if (site.golden) return "#0a1f3d";
  return "#b4701c";
}

function renderMap(sites) {
  const host = document.getElementById("golden-map");
  if (typeof L === "undefined") {
    host.textContent = "The map library did not load.";
    return;
  }
  if (!state.map) {
    state.map = L.map(host, { preferCanvas: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 18,
    }).addTo(state.map);
    state.mapLayer = L.layerGroup().addTo(state.map);
  }
  const key = sites.map((site) => site.id).join("\n");
  const refit = state.mapKey !== key;
  state.mapKey = key;
  state.mapLayer.clearLayers();
  const points = sites.filter((site) => site.lat !== null && site.lon !== null);
  for (const site of points) {
    const color = markerColor(site);
    const marker = L.circleMarker([site.lat, site.lon], {
      radius: site.id === state.goldenSelected ? 8 : 5,
      color,
      fillColor: color,
      fillOpacity: 0.9,
      weight: site.id === state.goldenSelected ? 2 : 1,
    });
    marker.bindPopup(popupText(site));
    marker.on("click", () => {
      state.goldenSelected = site.id;
      renderGolden();
    });
    if (site.id === state.goldenSelected && !refit) marker.openPopup();
    state.mapLayer.addLayer(marker);
  }
  if (refit && points.length && !state.goldenSelected) {
    state.map.fitBounds(points.map((site) => [site.lat, site.lon]), { padding: [24, 24] });
  }
  requestAnimationFrame(() => state.map.invalidateSize());
}

function popupText(site) {
  const lines = [
    site.site,
    `Year: ${site.year}`,
    `Divergence: ${formatCv(site.divergence)}`,
    `NDVI CV: ${formatCv(site.cv_ndvi)}`,
    `Water %: ${formatPercent(site.water_pct)}`,
    `Urban %: ${formatPercent(site.urban_pct)}`,
    `Golden: ${site.golden ? "yes" : "no"}`,
  ];
  return lines.map(escapeHtml).join("<br>");
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#39;",
  }[ch]));
}

function showLoading(payload) {
  goldenLoading.hidden = false;
  const cached = payload.cached && payload.cached.length
    ? ` Loaded ${payload.cached.join(", ")} from the saved file.`
    : "";
  goldenPhase.textContent = `${payload.message || "Running."}${cached}`;
  const total = Number(payload.total) || 0;
  const done = Number(payload.done) || 0;
  goldenBar.style.width = total ? `${Math.round((100 * done) / total)}%` : "0%";
  goldenCount.textContent = total ? `${done} of ${total}` : "";
}

function selectedYears() {
  return [...document.querySelectorAll("input[name='golden-year']:checked")].map((box) => Number(box.value));
}

async function runGolden() {
  const years = selectedYears();
  if (!years.length) {
    goldenLoading.hidden = false;
    goldenPhase.textContent = "Choose at least one year.";
    goldenBar.style.width = "0%";
    goldenCount.textContent = "";
    return;
  }
  const response = await fetch("/api/golden/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ years }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok && response.status !== 409) {
    goldenLoading.hidden = false;
    goldenPhase.textContent = payload.detail || "The run could not start.";
    goldenBar.style.width = "0%";
    goldenCount.textContent = "";
    return;
  }
  if (!payload.running && payload.phase === "done") {
    showLoading(payload);
    await loadGoldenYears(payload.years || years);
    goldenLoading.hidden = true;
    return;
  }
  goldenResults.hidden = true;
  showLoading(payload);
  pollGolden();
}

function pollGolden() {
  clearTimeout(state.poll);
  const tick = async () => {
    const response = await fetch("/api/golden/status");
    if (!response.ok) return;
    const payload = await response.json();
    showLoading(payload);
    if (payload.running) {
      state.poll = setTimeout(tick, 1500);
      return;
    }
    if (payload.phase === "error") {
      goldenPhase.textContent = payload.message || "The run stopped.";
      return;
    }
    goldenLoading.hidden = payload.phase !== "done";
    if (payload.phase === "done") {
      const years = payload.years && payload.years.length ? payload.years : payload.available;
      await loadGoldenYears(years || []);
      goldenLoading.hidden = true;
    }
  };
  state.poll = setTimeout(tick, 400);
}

async function loadGoldenYears(years) {
  const loaded = [];
  for (const year of years) {
    const response = await fetch(`/api/golden/results?year=${year}`);
    if (!response.ok) continue;
    const payload = await response.json();
    loaded.push(payload);
  }
  const loadedYears = new Set(loaded.map((payload) => String(payload.year)));
  document.querySelectorAll("input[name='golden-year']").forEach((box) => {
    box.checked = loadedYears.has(box.value);
  });
  if (!loaded.length) {
    state.golden = null;
    goldenResults.hidden = true;
    return;
  }
  const sites = loaded.flatMap((payload) => payload.sites || []);
  const counts = loaded.reduce((sum, payload) => {
    const item = payload.counts || {};
    sum.with_year += item.with_year || 0;
    sum.both_passed += item.both_passed || 0;
    sum.golden += item.golden || 0;
    return sum;
  }, { with_year: 0, both_passed: 0, golden: 0 });
  state.golden = {
    year: loaded.map((payload) => payload.year).join(", "),
    counts,
    sites,
  };
  state.goldenSelected = null;
  state.layer = "normal";
  renderGolden();
}

const LAYER_NOTES = {
  normal: "Normal is the plain map. Pins are the cameras. Nothing measured is drawn on top.",
  water: "Water is ESA WorldCover class 80, drawn from Google Earth Engine. It is a 2020–2021 map, not a photo from this year. Blue pixels inside the rectangle are water. A camera fails when water is 10% or more of that box.",
  urban: "Urban is ESA WorldCover class 50, built-up land, also from Google Earth Engine. Amber pixels inside the rectangle are built-up. With bare ground, this is the non-vegetated fraction. A camera fails when that fraction is 10% or more.",
  ndvi: "NDVI CV is summer Sentinel-2 greenness inside the rectangle, from Google Earth Engine. Darker green is higher NDVI. CV is how uneven that greenness is, and a camera fails when CV is 0.2 or higher. The color is the NDVI itself. The CV is the number in the table.",
  divergence: "Divergence is how far the camera NDVI curve sits from the GCC curve for that year. Lower means the two curves agree. It is one number for the camera, not a color on the map.",
};

function showLayerNote(layer, persist) {
  document.getElementById("layer-note").textContent = LAYER_NOTES[layer] || "";
  if (!persist) return;
  state.layer = layer;
}

function selectLayer(layer) {
  state.layer = layer;
  document.querySelectorAll(".layer").forEach((button) => {
    button.className = "layer " + (button.dataset.layer === layer ? "primary" : "secondary");
  });
  showLayerNote(layer, true);
  applyLayer();
}

function showToolkit() {
  const toolkit = document.getElementById("toolkit");
  const site = state.golden && (state.golden.sites || []).find((item) => item.id === state.goldenSelected);
  toolkit.hidden = !site;
  if (!site) {
    if (state.overlay && state.map) state.map.removeLayer(state.overlay);
    state.overlay = null;
    showCheckBox(null);
    return;
  }
  document.querySelectorAll(".layer").forEach((button) => {
    button.className = "layer " + (button.dataset.layer === state.layer ? "primary" : "secondary");
  });
  showLayerNote(state.layer, true);
  showCheckBox(site);
  applyLayer();
}

function checkBounds(lat, lon) {
  const dLat = BOX_RADIUS_M / 111320;
  const dLon = BOX_RADIUS_M / (111320 * Math.cos(lat * Math.PI / 180));
  return [[lat - dLat, lon - dLon], [lat + dLat, lon + dLon]];
}

function showCheckBox(site) {
  if (!state.map) return;
  if (state.box) {
    state.map.removeLayer(state.box);
    state.box = null;
  }
  if (!site || site.lat === null || site.lon === null) {
    state.boxedId = null;
    return;
  }
  const bounds = checkBounds(site.lat, site.lon);
  state.box = L.rectangle(bounds, {
    color: "#0a1f3d",
    weight: 2,
    fillColor: "#1f5fa8",
    fillOpacity: 0.12,
    interactive: false,
  }).addTo(state.map);
  if (state.boxedId !== site.id) {
    state.boxedId = site.id;
    state.map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
  }
}

async function applyLayer() {
  const status = document.getElementById("layer-status");
  if (state.overlay) {
    state.map.removeLayer(state.overlay);
    state.overlay = null;
  }
  const site = (state.golden && state.golden.sites || []).find((item) => item.id === state.goldenSelected);
  if (!site || !state.map) return;
  if (state.layer === "normal") {
    status.textContent = "";
    return;
  }
  if (state.layer === "divergence") {
    status.textContent = `${site.site} ${site.year}: divergence ${formatCv(site.divergence)}.`;
    return;
  }
  status.textContent = "Loading the satellite layer…";
  const response = await fetch(`/api/golden/layers?lat=${site.lat}&lon=${site.lon}&year=${site.year}`);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    status.textContent = payload.detail || "The layer could not be drawn.";
    return;
  }
  const url = payload[state.layer === "ndvi" ? "ndvi" : state.layer];
  if (!url) {
    status.textContent = "This layer has no tiles.";
    return;
  }
  state.overlay = L.tileLayer(url, { opacity: 0.75, maxZoom: 18 }).addTo(state.map);
  const windowText = payload.summer_window ? ` Summer window ${payload.summer_window[0]} to ${payload.summer_window[1]}.` : "";
  status.textContent = `Showing ${state.layer} for ${site.site} ${site.year}.${windowText}`;
}

function downloadRankSheet() {
  const { ranked } = rankedRows();
  const review = state.rankView === "review";
  const header = [
    "rank", "site", "year", "vegetation", "blur", "ndvi_spin_up", "gcc_spin_up",
    "distance", "view_angle", "image_clarity", "camera_stability",
    "surrounding_forest", "mask_count", "canopy_amount", "forest_type", "mask_quality",
  ];
  if (review) header.push("note");
  const lines = [header.join(",")];
  for (const row of ranked) {
    const values = [
      row.rank,
      csvCell(row.site),
      row.year,
      csvCell(vegLabel(row.site)),
      row.blur === null || row.blur === undefined ? "" : row.blur,
      csvCell(spinLabel(row.ndvi_spin_up)),
      csvCell(spinLabel(row.gcc_spin_up)),
      csvCell(rankSheetValue(row, "distance")),
      csvCell(rankSheetValue(row, "angle")),
      csvCell(rankSheetValue(row, "clarity")),
      csvCell(rankSheetValue(row, "stability")),
      "--",
      row.mask_count === null || row.mask_count === undefined ? "" : row.mask_count,
      csvCell(rankSheetValue(row, "canopy")),
      csvCell(rankSheetValue(row, "forest")),
      csvCell(rankSheetValue(row, "mask_quality")),
    ];
    if (review) values.push(csvCell(rankNote(row)));
    lines.push(values.join(","));
  }
  const filename = review ? "your-review.csv" : "estimated-ranking.csv";
  const blob = new Blob([lines.join("\n") + "\n"], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

function downloadSites(sites, filename) {
  const header = ["site", "year", "lat", "lon", "ndvi_cv", "water_pct", "urban_pct"];
  const lines = [header.join(",")];
  for (const site of sites) {
    lines.push([
      csvCell(site.site),
      site.year,
      formatCoord(site.lat),
      formatCoord(site.lon),
      csvNumber(site.cv_ndvi, 3, 1),
      csvNumber(site.water_pct, 1, 100),
      csvNumber(site.urban_pct, 1, 100),
    ].join(","));
  }
  const blob = new Blob([lines.join("\n") + "\n"], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

function csvNumber(value, digits, scale) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "";
  return (Number(value) * scale).toFixed(digits);
}

function csvCell(value) {
  const text = String(value ?? "");
  return /[",\n]/.test(text) ? `"${text.replaceAll("\"", "\"\"")}"` : text;
}

async function loadGoldenSites() {
  const sites = visibleGoldenSites();
  if (!sites.length) {
    statusEl.textContent = "Load golden sites on the Golden tab first.";
    return;
  }
  statusEl.textContent = `Loading ${sites.length} golden sites…`;
  const response = await fetch("/api/catalog/golden", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sites }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    statusEl.textContent = payload.detail || "The golden sites could not be loaded.";
    return;
  }
  const loaded = payload.loaded ? ` Loaded ${payload.loaded} from the saved file.` : "";
  statusEl.textContent = `Loaded ${payload.sites.length} golden sites.${loaded}`;
  await load();
  showSection("ranking");
}

async function importFiles(event) {
  const files = [...event.target.files];
  if (!files.length) return;
  const sites = [];
  try {
    for (const file of files) {
      const text = await file.text();
      sites.push(...parseSiteCsv(text));
    }
  } catch (error) {
    statusEl.textContent = error.message;
    return;
  }
  statusEl.textContent = `Importing ${sites.length} rows…`;
  const response = await fetch("/api/catalog", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sites }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    statusEl.textContent = payload.detail || "The file could not be imported.";
    return;
  }
  const loaded = payload.loaded ? ` Loaded ${payload.loaded} from the saved file.` : "";
  statusEl.textContent = `Imported ${payload.sites.length} sites.${loaded}`;
  event.target.value = "";
  await load();
  showSection("ranking");
}

function parseSiteCsv(text) {
  const lines = text.trim().split(/\r?\n/).filter((line) => line.trim());
  if (lines.length < 2) return [];
  const header = splitCsv(lines[0]).map((item) => item.trim().toLowerCase());
  const index = (names) => header.findIndex((item) => names.includes(item));
  const columns = {
    site: index(["site", "site name", "name"]),
    year: index(["year", "yr"]),
    lat: index(["lat", "latitude"]),
    lon: index(["lon", "long", "longitude"]),
    ndvi_cv: index(["ndvi_cv", "ndvi cv", "cv"]),
    water_pct: index(["water_pct", "water %", "water"]),
    urban_pct: index(["urban_pct", "urban %", "urban"]),
  };
  if (Object.values(columns).some((value) => value < 0)) {
    throw new Error("The file needs site, year, lat, lon, ndvi_cv, water_pct, and urban_pct.");
  }
  return lines.slice(1).map((line) => {
    const cells = splitCsv(line);
    const row = {};
    for (const [key, at] of Object.entries(columns)) row[key] = cells[at];
    return row;
  });
}

function splitCsv(line) {
  const cells = [];
  let current = "";
  let quoted = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === "\"" && line[i + 1] === "\"") {
      current += "\"";
      i += 1;
    } else if (ch === "\"") quoted = !quoted;
    else if (ch === "," && !quoted) {
      cells.push(current);
      current = "";
    } else current += ch;
  }
  cells.push(current);
  return cells;
}

async function measurePhotos() {
  const response = await fetch("/api/photos/measure", { method: "POST" });
  const payload = await response.json().catch(() => ({}));
  const loading = document.getElementById("photo-loading");
  if (!response.ok && response.status !== 409) {
    loading.hidden = false;
    document.getElementById("photo-phase").textContent = payload.detail || "Photos could not be measured.";
    document.getElementById("photo-bar").style.width = "0%";
    document.getElementById("photo-count").textContent = "";
    return;
  }
  pollPhotos();
}

function showPhotoLoading(payload) {
  const loading = document.getElementById("photo-loading");
  loading.hidden = false;
  document.getElementById("photo-phase").textContent = payload.message || "Measuring photos.";
  const total = Number(payload.total) || 0;
  const done = Number(payload.done) || 0;
  document.getElementById("photo-bar").style.width = total ? `${Math.round((100 * done) / total)}%` : "0%";
  document.getElementById("photo-count").textContent = total ? `${done} of ${total}` : "";
}

function pollPhotos() {
  clearTimeout(state.photoPoll);
  const tick = async () => {
    const response = await fetch("/api/photos/status");
    if (!response.ok) return;
    const payload = await response.json();
    showPhotoLoading(payload);
    if (payload.running) {
      state.photoPoll = setTimeout(tick, 1000);
      return;
    }
    document.getElementById("photo-loading").hidden = payload.phase !== "error";
    document.getElementById("photo-status").textContent = payload.phase === "done" ? payload.message : "";
    await load();
  };
  state.photoPoll = setTimeout(tick, 300);
}

async function bootGolden() {
  const response = await fetch("/api/golden/status");
  if (!response.ok) return;
  const payload = await response.json();
  if (payload.running) {
    showLoading(payload);
    pollGolden();
    return;
  }
  if (payload.available && payload.available.length) await loadGoldenYears(payload.available);
}

async function loadPhenology(row) {
  const host = document.getElementById("site-curves");
  if (!host) return;
  const response = await fetch(`/api/sites/${encodeURIComponent(row.id)}/phenology`);
  if (!response.ok || state.selected !== row.id) return;
  const payload = await response.json();
  state.phenology = payload;
  state.flagCount = payload.flag_count || 0;
  host.replaceChildren();
  host.className = "site-curves";
  showMasks(payload.masks || [], payload.mask_count);
  if (!(payload.curves.gcc || []).length && !(payload.curves.ndvi || []).length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "Measure photos on Ranking to draw the curves and pull the phase photos.";
    host.append(empty);
    return;
  }
  host.append(curveBlock("GCC", payload.curves.gcc || [], payload.phases || [], "gcc"));
  host.append(curveBlock("NDVI", payload.curves.ndvi || [], payload.phases || [], "ndvi"));
  const why = document.getElementById("curve-note");
  if (why) {
    const missing = (payload.phases || []).filter((item) => item.error).length;
    why.hidden = false;
    why.textContent = `Distance is an estimate from the ROI mask, not a measured range. ${missing} phase photos are missing.`;
  }
}

function curveBlock(label, points, phases, series) {
  const wrap = document.createElement("div");
  const title = document.createElement("h3");
  title.textContent = `${label} curve`;
  wrap.append(title, drawCurve(points, phases.filter((item) => item.series === series), series));
  return wrap;
}

function drawCurve(points, phases, series) {
  const width = 640;
  const height = 240;
  const padX = 36;
  const padTop = 28;
  const padBottom = 48;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "curve");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `${series.toUpperCase()} curve with day of year`);
  if (!points.length) return svg;
  const doys = points.map((point) => point.doy);
  const values = points.map((point) => point.value);
  const minDoy = Math.min(...doys);
  const maxDoy = Math.max(...doys);
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const x = (doy) => padX + ((doy - minDoy) / Math.max(1, maxDoy - minDoy)) * (width - padX * 2);
  const y = (value) => height - padBottom - ((value - minVal) / Math.max(0.0001, maxVal - minVal)) * (height - padTop - padBottom);
  const axis = document.createElementNS("http://www.w3.org/2000/svg", "line");
  axis.setAttribute("class", "axis");
  axis.setAttribute("x1", String(padX));
  axis.setAttribute("y1", String(height - padBottom));
  axis.setAttribute("x2", String(width - padX));
  axis.setAttribute("y2", String(height - padBottom));
  svg.append(axis);
  const ticks = [1, 60, 120, 180, 240, 300, 365].filter((doy) => doy >= minDoy && doy <= maxDoy);
  if (!ticks.includes(minDoy)) ticks.unshift(minDoy);
  if (!ticks.includes(maxDoy)) ticks.push(maxDoy);
  for (const doy of ticks) {
    const tick = document.createElementNS("http://www.w3.org/2000/svg", "line");
    tick.setAttribute("class", "axis");
    tick.setAttribute("x1", String(x(doy)));
    tick.setAttribute("y1", String(height - padBottom));
    tick.setAttribute("x2", String(x(doy)));
    tick.setAttribute("y2", String(height - padBottom + 6));
    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
    label.setAttribute("x", String(x(doy)));
    label.setAttribute("y", String(height - padBottom + 20));
    label.setAttribute("text-anchor", "middle");
    label.textContent = String(doy);
    svg.append(tick, label);
  }
  const axisTitle = document.createElementNS("http://www.w3.org/2000/svg", "text");
  axisTitle.setAttribute("x", String(width / 2));
  axisTitle.setAttribute("y", String(height - 8));
  axisTitle.setAttribute("text-anchor", "middle");
  axisTitle.textContent = "Day of year";
  svg.append(axisTitle);
  const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  line.setAttribute("fill", "none");
  line.setAttribute("stroke", series === "gcc" ? "#2f7a3f" : "#1f5fa8");
  line.setAttribute("stroke-width", "2");
  line.setAttribute("points", points.map((point) => `${x(point.doy)},${y(point.value)}`).join(" "));
  svg.append(line);
  for (const point of points) {
    const hit = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    hit.setAttribute("class", "point");
    hit.setAttribute("cx", String(x(point.doy)));
    hit.setAttribute("cy", String(y(point.value)));
    hit.setAttribute("r", "6");
    hit.setAttribute("fill", "transparent");
    hit.setAttribute("aria-label", `${series.toUpperCase()} day of year ${point.doy}`);
    hit.addEventListener("click", () => openPoint(point, series));
    svg.append(hit);
  }
  for (const phase of phases) {
    if (phase.doy === null || phase.doy === undefined) continue;
    const nearest = points.reduce((best, point) => Math.abs(point.doy - phase.doy) < Math.abs(best.doy - phase.doy) ? point : best, points[0]);
    const mark = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    mark.setAttribute("class", "mark");
    mark.setAttribute("cx", String(x(phase.doy)));
    mark.setAttribute("cy", String(y(nearest.value)));
    mark.setAttribute("r", "5");
    mark.setAttribute("fill", "currentColor");
    mark.setAttribute("tabindex", "0");
    mark.setAttribute("role", "button");
    mark.setAttribute("aria-label", `${series.toUpperCase()} ${phase.phase} day of year ${phase.doy}`);
    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
    label.setAttribute("x", String(x(phase.doy)));
    label.setAttribute("y", String(y(nearest.value) - 8));
    label.setAttribute("text-anchor", "middle");
    label.textContent = `${phase.phase} ${Math.round(phase.doy)}`;
    const open = (event) => {
      event.stopPropagation();
      openPoint({ doy: phase.doy, date: phase.date, value: nearest.value }, series, phase);
    };
    mark.addEventListener("click", open);
    mark.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open(event);
      }
    });
    svg.append(mark, label);
  }
  return svg;
}

function photosForPoint(point, series, phase) {
  const phases = (state.phenology && state.phenology.phases) || [];
  const chosen = [];
  for (const name of ["gcc", "ndvi"]) {
    const candidates = phases.filter((item) => item.series === name && item.doy !== null && item.doy !== undefined);
    if (!candidates.length) continue;
    let match = null;
    if (phase && phase.series === name) match = phase;
    else if (phase) match = candidates.find((item) => item.phase === phase.phase) || null;
    if (!match) {
      match = candidates.reduce((best, item) => Math.abs(item.doy - point.doy) < Math.abs(best.doy - point.doy) ? item : best, candidates[0]);
    }
    chosen.push(match);
  }
  if (!chosen.length && phase) chosen.push(phase);
  return chosen;
}

function openPoint(point, series, phase) {
  const photos = photosForPoint(point, series, phase);
  showPhotos(photos, point, series);
}

function clearMasks() {
  const box = document.getElementById("mask-box");
  if (!box) return;
  box.replaceChildren();
  const empty = document.createElement("p");
  empty.className = "hint";
  empty.textContent = "Masks for this year appear here after Measure photos.";
  box.append(empty);
  state.masks = [];
  state.maskIndex = 0;
}

function showMasks(masks, count) {
  const box = document.getElementById("mask-box");
  if (!box) return;
  box.replaceChildren();
  state.masks = masks || [];
  state.maskIndex = 0;
  const title = document.createElement("p");
  title.className = "review-label";
  title.textContent = count === null || count === undefined
    ? "Year masks"
    : `Year masks (${count})`;
  box.append(title);
  if (!state.masks.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = count === 0
      ? "This camera-year has no ROI mask."
      : "Masks for this year appear here after Measure photos.";
    box.append(empty);
    paintMaskOverlay();
    return;
  }
  const gallery = document.createElement("div");
  gallery.className = "mask-gallery";
  gallery.setAttribute("role", "list");
  const none = document.createElement("button");
  none.type = "button";
  none.className = "mask-card mask-none";
  none.setAttribute("role", "listitem");
  none.dataset.maskIndex = "-1";
  const blank = document.createElement("span");
  blank.className = "mask-blank";
  blank.setAttribute("aria-hidden", "true");
  const noneNote = document.createElement("span");
  noneNote.textContent = "No mask";
  none.append(blank, noneNote);
  none.addEventListener("click", () => selectMask(-1));
  gallery.append(none);
  state.masks.forEach((mask, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "mask-card" + (index === 0 ? " selected" : "");
    button.setAttribute("role", "listitem");
    button.dataset.maskIndex = String(index);
    const image = document.createElement("img");
    image.alt = `Mask ${index + 1} from ${mask.start || "unknown"} to ${mask.end || "unknown"}`;
    if (mask.image) image.src = `/media/${mask.image}`;
    const note = document.createElement("span");
    note.textContent = `${mask.start || "—"} to ${mask.end || "—"}`;
    button.append(image, note);
    button.addEventListener("click", () => selectMask(index));
    gallery.append(button);
  });
  box.append(gallery);
  paintMaskOverlay();
}

function selectMask(index) {
  state.maskIndex = index;
  document.querySelectorAll("#mask-box .mask-card").forEach((card) => {
    card.classList.toggle("selected", Number(card.dataset.maskIndex) === index);
  });
  paintMaskOverlay();
}

function paintMaskOverlay() {
  const mask = state.maskIndex < 0 ? null : state.masks[state.maskIndex];
  state.zoomPanes.forEach((pane) => {
    let canvas = pane.stage.querySelector("canvas.mask-overlay");
    if (!mask || !mask.image || !pane.image.src) {
      if (canvas) canvas.remove();
      return;
    }
    if (!canvas) {
      canvas = document.createElement("canvas");
      canvas.className = "mask-overlay";
      pane.stage.append(canvas);
    }
    const draw = () => {
      const width = pane.image.naturalWidth || pane.image.clientWidth;
      const height = pane.image.naturalHeight || pane.image.clientHeight;
      if (!width || !height) return;
      canvas.width = width;
      canvas.height = height;
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const ctx = canvas.getContext("2d");
      const overlay = new Image();
      overlay.onload = () => {
        ctx.clearRect(0, 0, width, height);
        ctx.drawImage(overlay, 0, 0, width, height);
        const pixels = ctx.getImageData(0, 0, width, height);
        for (let i = 0; i < pixels.data.length; i += 4) {
          const inside = pixels.data[i] < 128;
          pixels.data[i] = 31;
          pixels.data[i + 1] = 95;
          pixels.data[i + 2] = 168;
          pixels.data[i + 3] = inside ? 110 : 0;
        }
        ctx.putImageData(pixels, 0, 0);
        canvas.style.transform = pane.image.style.transform;
      };
      overlay.src = `/media/${mask.image}`;
    };
    if (pane.image.complete) draw();
    else pane.image.addEventListener("load", draw, { once: true });
  });
}

function clearPhotos() {
  const gallery = document.getElementById("zoom-gallery");
  const caption = document.getElementById("zoom-caption");
  gallery.replaceChildren();
  const empty = document.createElement("p");
  empty.className = "hint";
  empty.textContent = "Click a point on a curve to open the GCC and NDVI photos for that day of the year.";
  gallery.append(empty);
  caption.textContent = "";
  state.zoomPanes = [];
  state.zoomIndex = 0;
  state.openPhase = null;
}

function showPhotos(photos, point, series) {
  const gallery = document.getElementById("zoom-gallery");
  const caption = document.getElementById("zoom-caption");
  gallery.replaceChildren();
  state.zoomPanes = [];
  state.zoomIndex = 0;
  const doy = point && point.doy !== undefined ? Math.round(point.doy) : "—";
  const date = point && point.date ? point.date : "";
  const shown = photos
    .filter((phase) => phase.date)
    .map((phase) => `${phase.series.toUpperCase()} ${phase.date}`)
    .join("; ");
  caption.textContent = date
    ? `Day of year ${doy} (${date}), from the ${series.toUpperCase()} curve.${shown ? ` Photos: ${shown}.` : ""}`
    : `Day of year ${doy}, from the ${series.toUpperCase()} curve.${shown ? ` Photos: ${shown}.` : ""}`;
  if (!photos.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "No photo is saved for this day.";
    gallery.append(empty);
    state.openPhase = null;
    return;
  }
  photos.forEach((phase, index) => {
    const pane = document.createElement("div");
    pane.className = "zoom-pane" + (index === 0 ? " selected" : "");
    pane.dataset.index = String(index);
    const label = document.createElement("span");
    label.className = "series-label";
    label.textContent = phase.series.toUpperCase();
    const stage = document.createElement("div");
    stage.className = "zoom-stage";
    const image = document.createElement("img");
    image.alt = `${phase.series.toUpperCase()} ${phase.phase || ""} ${phase.date || ""}`.trim();
    stage.append(image);
    const note = document.createElement("p");
    note.className = "hint";
    if (!phase.image) {
      note.textContent = phase.error || `No ${phase.series.toUpperCase()} photo for this day.`;
    } else {
      const blur = phase.blur === null || phase.blur === undefined ? "not measured" : String(phase.blur);
      note.textContent = `${phase.phase || "Photo"} on ${phase.date || "unknown date"}, day of year ${phase.doy === null || phase.doy === undefined ? "—" : Math.round(phase.doy)}. Blur ${blur}.`;
      image.src = `/media/${phase.image}`;
    }
    pane.append(label, stage, note);
    gallery.append(pane);
    const record = { index, pane, stage, image, phase, scale: 1, x: 0, y: 0 };
    state.zoomPanes.push(record);
    image.onload = () => {
      const fit = Math.min(stage.clientWidth / image.naturalWidth, stage.clientHeight / image.naturalHeight, 1);
      record.scale = fit || 1;
      paintZoom(record);
      paintMaskOverlay();
    };
  });
  state.openPhase = photos[0];
  paintMaskOverlay();
}

function paneFromEvent(event) {
  const paneEl = event.target.closest(".zoom-pane");
  if (!paneEl) return null;
  return state.zoomPanes[Number(paneEl.dataset.index)] || null;
}

function selectPane(index) {
  state.zoomIndex = index;
  state.openPhase = state.zoomPanes[index] ? state.zoomPanes[index].phase : null;
  state.zoomPanes.forEach((pane) => {
    pane.pane.classList.toggle("selected", pane.index === index);
  });
}

function setZoom(scale) {
  const pane = state.zoomPanes[state.zoomIndex];
  if (!pane) return;
  pane.scale = Math.min(6, Math.max(0.2, scale));
  paintZoom(pane);
}

function paintZoom(pane) {
  const target = pane || state.zoomPanes[state.zoomIndex];
  if (!target) return;
  const transform = `translate(${target.x}px, ${target.y}px) scale(${target.scale})`;
  target.image.style.transform = transform;
  const overlay = target.stage.querySelector("canvas.mask-overlay");
  if (overlay) overlay.style.transform = transform;
}

showSection("golden");
load();
bootGolden();
