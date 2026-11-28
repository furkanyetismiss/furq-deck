/* Furq! deck phone client (Obsidian OLED Hardware Console + Nebula Icons). */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const TOKEN_KEY = "pcdeck.token", PAGE_KEY = "pcdeck.page";
  const HOLD_MS = 1200, SWIPE_PX = 70, DAY_START = 7, DAY_END = 19;
  const IMG_RE = /\.(png|jpe?g|webp|gif|svg)$/i;
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
    del(k) { try { localStorage.removeItem(k); } catch { /* storage unavailable */ } },
  };
  const params = new URLSearchParams(location.search);
  if (params.get("token")) store.set(TOKEN_KEY, params.get("token"));

  const S = { ws: null, retry: 0, ui: null, pages: [], theme: {}, settings: {}, page: 0, view: "grid",
    audio: null, media: null, perf: null, dragging: false, dragTimer: null, lastSent: 0 };

  const haptic = (ms = 12) => { try { navigator.vibrate && navigator.vibrate(ms); } catch { /* no vibrator */ } };
  function toast(msg, err = false) {
    const t = $("toast"); t.textContent = msg; t.className = "toast show" + (err ? " err" : "");
    clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 2400);
  }
  const send = (obj) => { if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify(obj)); };
  const iconUrl = (name) => "/icons/" + encodeURIComponent(name);
  function setMask(node, name) { node.style.setProperty("--icon", `url("${iconUrl(name)}")`); node.dataset.icon = name; }
  const maskEl = (name, cls = "mask") => { const m = el("span", { className: cls }); setMask(m, name); return m; };
  document.querySelectorAll(".mask[data-icon]").forEach((m) => setMask(m, m.dataset.icon));

  // ------------------------------------------------------------ Nebula ring colour palette
  // Gives non-Nebula keys (system SVGs, extracted app logos, sliders, live, folders)
  // the exact same vivid Nebula ring vocabulary so mixed pages feel made in one studio.
  const APP_RING = [
    [/prime/i, "#00a8e1"], [/netflix/i, "#e50914"], [/disney/i, "#1e63ff"],
    [/brave/i, "#fb542b"], [/opera/i, "#fa1e4e"], [/chrome/i, "#38bdf8"], [/firefox/i, "#f97316"],
    [/claude/i, "#e0815b"], [/code|vscode/i, "#0098ff"], [/cursor/i, "#a855f7"],
    [/antigravity/i, "#40e0d0"], [/terminal/i, "#94a3b8"], [/github/i, "#c084fc"],
    [/epic/i, "#cbd5e1"], [/steam/i, "#3b82f6"], [/xbox/i, "#22c55e"],
    [/discord/i, "#879dff"], [/spotify/i, "#56ba62"], [/whatsapp/i, "#25d366"], [/youtube/i, "#db0505"],
  ];

  function tileRing(t) {
    if (t.color) return t.color;
    if (t.kind === "power") {
      return { shutdown: "#ef233c", restart: "#faaf3a", sleep: "#879dff", lock: "#40e0d0" }[t.op] || "#ef233c";
    }
    if (t.kind === "mic_toggle") return "#faaf3a";
    if (t.kind === "mute_toggle") return "#16a8e8";
    if (t.kind === "media") return "#0088e8";
    if (t.kind === "windows") return "#38bdf8";
    if (t.kind === "macro") return "#c084fc";
    if (t.kind === "folder") return "#879dff";
    if (t.kind === "live") {
      return { cpu: "#38bdf8", gpu: "#c084fc", ram: "#faaf3a", media: "#56ba62" }[t.source] || (S.theme.accent || "#40e0d0");
    }
    if (t.kind === "slider") {
      if (t.target === "mic") return "#faaf3a";
      if ((t.target || "").startsWith("brightness:")) return "#facc15";
      if ((t.target || "").startsWith("app:")) return "#879dff";
      return "#16a8e8";
    }
    if (t.kind === "launch") {
      const hay = `${t.id} ${t.label} ${t.target || ""}`;
      const match = APP_RING.find(([re]) => re.test(hay));
      if (match) return match[1];
      return S.theme.accent || "#40e0d0";
    }
    if (t.kind === "hotkey") {
      const id = `${t.id} ${t.label}`.toLowerCase();
      if (/discord/.test(id)) return "#879dff";
      if (/klip|clip|shot|ekran/.test(id)) return "#00bb54";
      if (/masaüstü|desktop|pencere|tab/.test(id)) return "#38bdf8";
      if (/görev|task/.test(id)) return "#faaf3a";
      return "#00bb54";
    }
    return S.theme.accent || "#40e0d0";
  }

  // ------------------------------------------------------------ connection
  function connect() {
    const token = store.get(TOKEN_KEY);
    if (!token) { $("pair").classList.add("show"); return; }
    S.ws = new WebSocket(`ws://${location.host}/ws?token=${encodeURIComponent(token)}`);
    S.ws.onopen = () => {
      S.retry = 0; $("offline").classList.remove("show"); $("pair").classList.remove("show");
      $("liveDot")?.classList.remove("off");
    };
    S.ws.onmessage = (e) => handle(JSON.parse(e.data));
    S.ws.onclose = (e) => {
      $("liveDot")?.classList.add("off");
      if (e.code === 4001) { store.del(TOKEN_KEY); $("pair").classList.add("show"); toast("Kod geçersiz", true); return; }
      if (e.code === 4029) $("offlineMsg").textContent = "Çok fazla hatalı kod. 5 dk bekle.";
      $("offline").classList.add("show");
      setTimeout(connect, Math.min(1000 * 2 ** S.retry++, 10000));
    };
  }

  function handle(msg) {
    switch (msg.type) {
      case "layout": applyLayout(msg); break;
      case "state":
        S.audio = msg.audio; S.media = msg.media; S.perf = msg.perf;
        renderAudio(); renderMedia(); renderToggles(); renderPerf(); renderSliders(); renderLive(); refreshOpenSheets(); break;
      case "meter": $("meterBar").style.transform = `scaleX(${Math.min(1, msg.level * 1.4)})`; break;
      case "monitors": S.monitors = msg.monitors; renderMonitors(msg.monitors); renderSliders(); break;
      case "windows": renderWindows(msg.windows); break;
      case "goto": autoGoto(msg.page); break;
      case "ack": finishRun(msg.id); break;
      case "error": toast(msg.message, true); document.querySelectorAll(".tile.running").forEach((t) => t.classList.remove("running")); break;
      default: break;
    }
  }

  // ------------------------------------------------------------ theme
  function luminance(hex) {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function applyTheme() {
    const accent = S.theme.accent || "#40e0d0";
    const root = document.documentElement;
    root.style.setProperty("--accent", accent);
    root.style.setProperty("--on-accent", luminance(accent) > 0.38 ? "#071616" : "#ffffff");
    root.style.setProperty("--cols", String(S.settings.columns || 4));
    const h = new Date().getHours();
    const mode = S.theme.mode === "auto" || !S.theme.mode ? (h >= DAY_START && h < DAY_END ? "light" : "dark") : S.theme.mode;
    root.dataset.mode = mode;
  }
  setInterval(applyTheme, 60_000);

  // ------------------------------------------------------------ pages + rail
  function applyLayout(msg) {
    if (msg.ui && S.ui && S.ui !== msg.ui) { location.reload(); return; }
    if (msg.ui) S.ui = msg.ui;
    S.pages = msg.pages || []; S.theme = msg.theme || {}; S.settings = msg.settings || {};
    applyTheme();
    const saved = S.pages.findIndex((p) => p.id === store.get(PAGE_KEY));
    S.page = saved >= 0 ? saved : Math.min(S.page, Math.max(0, S.pages.length - 1));
    renderRail(); renderTiles(); resetIdle();
  }

  function renderRail() {
    const box = $("railPages"); box.textContent = "";
    S.pages.forEach((p, i) => {
      const b = el("button", { className: "rail-btn" + (S.view === "grid" && i === S.page ? " on" : ""), ariaLabel: p.name },
        maskEl(p.icon && p.icon.startsWith("ph_") ? p.icon : "ph_squares-four.svg"), el("small", { textContent: p.name }));
      b.addEventListener("click", () => goPage(i));
      box.append(b);
    });
    $("railMedia").classList.toggle("on", S.view === "media");
    $("pageTitle").textContent = S.view === "media" ? "Medya" : (S.pages[S.page]?.name || "Furq! deck");
  }

  function setView(view) {
    S.view = view;
    $("grid").hidden = view !== "grid";
    $("media").hidden = view !== "media";
    renderRail();
    if (view === "media") { renderMedia(); renderSources(); }
    else requestAnimationFrame(fitGrid);
  }

  function goPage(i, auto = false) {
    if (i < 0 || i >= S.pages.length) return;
    const dir = i >= S.page ? "slide-u" : "slide-d";
    const changed = i !== S.page || S.view !== "grid" || S.folder;
    S.page = i; S.folder = null; if (!auto) store.set(PAGE_KEY, S.pages[i].id);
    setView("grid"); renderTiles();
    if (changed) { haptic(6); const g = $("grid"); g.classList.remove("slide-u", "slide-d"); void g.offsetWidth; g.classList.add(dir); }
  }

  function autoGoto(pageId) {
    const i = S.pages.findIndex((p) => p.id === pageId);
    if (i >= 0 && S.view === "grid" && !document.querySelector(".sheet.open")) goPage(i, true);
  }

  $("railMedia").addEventListener("click", () => { haptic(6); setView(S.view === "media" ? "grid" : "media"); });
  $("npChip").addEventListener("click", () => { haptic(6); setView("media"); });

  // horizontal swipe on the grid moves to the next/previous page
  (() => {
    let sx = 0, sy = 0, tracking = false;
    const grid = $("grid");
    grid.addEventListener("touchstart", (e) => { if (e.touches.length === 1) { sx = e.touches[0].clientX; sy = e.touches[0].clientY; tracking = true; } }, { passive: true });
    grid.addEventListener("touchend", (e) => {
      if (!tracking) return; tracking = false;
      const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
      if (Math.abs(dx) > SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.5) {
        document.querySelectorAll(".tile.holding").forEach((t) => t.dispatchEvent(new Event("pointercancel")));
        goPage(S.page + (dx < 0 ? 1 : -1));
      }
    }, { passive: true });
  })();

  // ------------------------------------------------------------ tiles (Nebula OLED Keycaps)
  function tileContent(t, b) {
    const icon = t.icon || "";
    const cap = el("div", { className: "keycap" });
    if (t.kind === "power") cap.append(el("div", { className: "hold" }));
    if (t.kind === "mic_toggle" || t.kind === "mute_toggle") cap.append(el("span", { className: "led" }));

    if (icon.startsWith("nebula_")) {
      cap.classList.add("nebula");
      cap.append(el("img", { src: iconUrl(icon), alt: "" }));
    } else if (icon.startsWith("steam_")) {
      cap.classList.add("cover");
      cap.append(el("img", { src: iconUrl(icon), alt: "" }));
    } else if (icon.startsWith("ph_")) {
      cap.classList.add("framed");
      cap.append(el("div", { className: "art" }, maskEl(icon)));
    } else if (IMG_RE.test(icon)) {
      cap.classList.add("app-framed");
      cap.append(el("div", { className: "art" }, el("img", { src: iconUrl(icon), alt: "" })));
    } else if (icon) {
      cap.classList.add("framed");
      cap.append(el("div", { className: "art" }, el("div", { className: "emoji", textContent: icon })));
    } else {
      cap.classList.add("framed");
    }
    b.append(cap, el("span", { className: "label", textContent: t.label }));
  }

  function bindHold(b, onFire) {
    let timer = null;
    const start = (e) => {
      e.preventDefault(); b.classList.add("holding"); haptic(8);
      timer = setTimeout(() => { b.classList.remove("holding"); haptic(40); timer = null; onFire(); }, HOLD_MS);
    };
    const cancel = (e) => {
      if (timer) {
        clearTimeout(timer); timer = null; b.classList.remove("holding");
        if (e.type === "pointerup") toast("Onay için basılı tut");
      }
    };
    b.addEventListener("pointerdown", start);
    ["pointerup", "pointerleave", "pointercancel"].forEach((ev) => b.addEventListener(ev, cancel));
  }

  /**
   * Stream-deck fit: keep keycaps strictly square + caption beneath, fitting all keys
   * without scrolling up to 6 columns; compute --cap-sz and --ring-w proportionally.
   */
  const GAP = 8, PAD = 12, LABEL_H = 19, MAX_COLS = 6, MIN_CAP = 56;
  function fitGrid() {
    const grid = $("grid");
    if (grid.hidden) return;
    const tiles = [...grid.children].filter((c) => c.classList.contains("tile"));
    const recent = grid.querySelector(".recent");
    grid.classList.toggle("has-recent", !!recent);
    grid.scrollTop = 0;
    if (!tiles.length) { grid.classList.remove("fitted"); return; }
    const units = tiles.reduce((n, t) => n + (t.classList.contains("wide") ? 2 : 1), 0);
    const width = Math.max(0, grid.clientWidth - PAD);
    const height = Math.max(0, grid.clientHeight - PAD - (recent ? recent.offsetHeight + GAP : 0));
    const base = Math.min(MAX_COLS, S.settings.columns || 4);
    for (let cols = base; cols <= MAX_COLS; cols++) {
      const rows = Math.ceil(units / cols);
      const cellW = (width - GAP * (cols - 1)) / cols;
      const cellH = (height - GAP * (rows - 1)) / rows;
      const capSz = Math.floor(Math.min(cellW, cellH - LABEL_H));
      if (capSz >= MIN_CAP || cols === MAX_COLS) {
        const finalCap = Math.max(MIN_CAP, capSz);
        const tileH = finalCap + LABEL_H;
        const ringW = Math.max(3, Math.round(finalCap * 0.052)); // matches real Nebula 15/288 ratio
        grid.style.setProperty("--cols", String(cols));
        grid.style.setProperty("--tile-h", `${tileH}px`);
        grid.style.setProperty("--cap-sz", `${finalCap}px`);
        grid.style.setProperty("--ring-w", `${ringW}px`);
        grid.classList.add("fitted");
        grid.style.overflowY = (tileH * rows + GAP * (rows - 1)) <= height + 2 ? "hidden" : "auto";
        requestAnimationFrame(() => { grid.scrollTop = 0; });
        return;
      }
    }
  }
  window.addEventListener("resize", () => fitGrid());

  const allTiles = () => S.pages.flatMap((p) => p.tiles.flatMap((t) => (t.kind === "folder" ? [t, ...t.tiles] : [t])));
  const findTile = (id) => allTiles().find((t) => t.id === id);
  const PASSIVE = new Set(["slider", "live", "folder"]);

  // ---- recent strip
  const RECENT_KEY = "furqdeck.recent";
  const recent = (() => { try { return JSON.parse(store.get(RECENT_KEY) || "{}"); } catch { return {}; } })();
  function countPress(id) { recent[id] = (recent[id] || 0) + 1; store.set(RECENT_KEY, JSON.stringify(recent)); }
  function renderRecent(grid) {
    const top = Object.entries(recent).sort((a, b) => b[1] - a[1]).map(([id]) => findTile(id))
      .filter((t) => t && !PASSIVE.has(t.kind) && t.kind !== "power").slice(0, 5);
    if (top.length < 2) return;
    const strip = el("div", { className: "recent" });
    for (const t of top) {
      const chip = el("button", { className: "recent-chip" });
      const icon = t.icon || "";
      if (icon.startsWith("ph_")) chip.append(maskEl(icon));
      else if (IMG_RE.test(icon)) chip.append(el("img", { src: iconUrl(icon), alt: "" }));
      chip.append(el("span", { textContent: t.label }));
      chip.addEventListener("click", () => { haptic(); runTile(t, chip); });
      strip.append(chip);
    }
    grid.append(strip);
  }

  function flash(b) {
    b.classList.remove("flash"); void b.offsetWidth; b.classList.add("flash");
    setTimeout(() => b.classList.remove("flash"), 380);
  }

  function runTile(t, b) {
    if (t.kind === "windows") { openSheet("winSheet"); return; }
    if (t.kind === "folder") { S.folder = t.id; renderTiles(); return; }
    if (t.kind === "macro") b.classList.add("running");
    flash(b);
    countPress(t.id);
    send({ cmd: "press", id: t.id });
  }

  function makeTile(t) {
    if (t.kind === "slider") return makeSlider(t);
    if (t.kind === "live") return makeLive(t);
    const b = el("button", { className: "tile" });
    b.dataset.id = t.id;
    b.style.setProperty("--ring", tileRing(t));
    if (t.kind === "power") {
      if (t.op === "shutdown" || t.op === "restart") b.classList.add("danger");
      bindHold(b, () => runTile(t, b));
    } else {
      b.addEventListener("click", () => { haptic(); runTile(t, b); });
    }
    if (t.kind === "folder") {
      const cap = el("div", { className: "keycap framed" });
      const mini = el("div", { className: "folder-mini" });
      for (const inner of t.tiles.slice(0, 4)) {
        const cell = el("span");
        const icon = inner.icon || "";
        if (icon.startsWith("ph_")) cell.append(maskEl(icon));
        else if (IMG_RE.test(icon)) cell.append(el("img", { src: iconUrl(icon), alt: "" }));
        mini.append(cell);
      }
      cap.append(mini, el("span", { className: "folder-badge", textContent: String(t.tiles.length) }));
      b.classList.add("folder");
      b.append(cap, el("span", { className: "label", textContent: t.label }));
      return b;
    }
    tileContent(t, b);
    return b;
  }

  // ---- slider tiles (2 columns OLED fader module)
  function sliderValue(target) {
    const a = S.audio;
    if (target === "master") return a?.volume;
    if (target === "mic") return a?.mic_volume;
    if (target.startsWith("app:")) {
      const name = target.slice(4).toLowerCase();
      return a?.apps.find((x) => x.name.toLowerCase() === name)?.volume;
    }
    if (target.startsWith("brightness:")) return S.monitors?.find((m) => m.index === +target.slice(11))?.brightness ?? undefined;
    return undefined;
  }
  function sliderCommand(target, value) {
    if (target === "master") return { cmd: "volume", value };
    if (target === "mic") return { cmd: "mic_volume", value };
    if (target.startsWith("app:")) return { cmd: "app_volume", name: target.slice(4), value };
    return { cmd: "brightness", index: +target.slice(11), value };
  }
  function makeSlider(t) {
    const box = el("div", { className: "tile wide slider-tile" });
    box.dataset.id = t.id; box.dataset.target = t.target;
    box.style.setProperty("--ring", tileRing(t));
    const cap = el("div", { className: "keycap wide-cap framed" });
    const head = el("div", { className: "st-head" });
    if ((t.icon || "").startsWith("ph_")) head.append(maskEl(t.icon));
    head.append(el("span", { className: "st-label", textContent: t.label }), el("b", { className: "st-val", textContent: "--" }));
    const r = el("input", { type: "range", min: 0, max: 100 }); setSlider(r, 0);
    r.addEventListener("pointerdown", () => { S.dragging = true; });
    r.addEventListener("input", () => {
      setSlider(r, r.value); cap.querySelector(".st-val").textContent = r.value;
      throttled(sliderCommand(t.target, +r.value));
    });
    cap.append(head, r);
    box.append(cap, el("span", { className: "label", textContent: t.label }));
    return box;
  }
  function renderSliders() {
    if (S.dragging) return;
    document.querySelectorAll(".slider-tile").forEach((box) => {
      const v = sliderValue(box.dataset.target);
      const r = box.querySelector("input");
      box.classList.toggle("idle-slider", v === undefined);
      r.disabled = v === undefined;
      if (v !== undefined) { setSlider(r, v); box.querySelector(".st-val").textContent = v; }
      else box.querySelector(".st-val").textContent = box.dataset.target.startsWith("app:") ? "OFF" : "--";
    });
  }

  // ---- live telemetry OLED keys
  function liveData(source) {
    const now = new Date(), p = S.perf || {};
    switch (source) {
      case "clock": return { text: now.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" }), frac: null };
      case "date": return { text: now.toLocaleDateString("tr-TR", { day: "numeric", month: "short" }), frac: null };
      case "cpu": return { text: p.cpu == null ? "--" : p.cpu + "%", frac: p.cpu == null ? 0 : p.cpu / 100 };
      case "gpu": return { text: p.gpu == null ? "--" : p.gpu + "%", frac: p.gpu == null ? 0 : p.gpu / 100 };
      case "ram": return { text: p.ram == null ? "--" : p.ram + "%", frac: p.ram == null ? 0 : p.ram / 100 };
      case "media": return { text: S.media?.title || "—", frac: null };
      default: return { text: "--", frac: null };
    }
  }
  function makeLive(t) {
    const b = el("div", { className: "tile live-tile" + (t.source === "media" || t.source === "date" ? " live-text" : "") });
    b.dataset.id = t.id; b.dataset.source = t.source;
    b.style.setProperty("--ring", tileRing(t));
    const cap = el("div", { className: "keycap framed" });
    const head = el("div", { className: "lt-head" });
    if ((t.icon || "").startsWith("ph_")) head.append(maskEl(t.icon));
    head.append(el("span", { textContent: t.label }));
    const info = liveData(t.source);
    cap.append(head, el("div", { className: "lt-val", textContent: info.text }));
    if (info.frac !== null) {
      const fill = el("i"); fill.style.transform = `scaleX(${info.frac})`;
      cap.append(el("div", { className: "lt-gauge" }, fill));
    }
    b.append(cap, el("span", { className: "label", textContent: t.label }));
    return b;
  }
  function renderLive() {
    document.querySelectorAll(".live-tile").forEach((b) => {
      const info = liveData(b.dataset.source);
      b.querySelector(".lt-val").textContent = info.text;
      const g = b.querySelector(".lt-gauge > i");
      if (g && info.frac !== null) g.style.transform = `scaleX(${Math.max(0, Math.min(1, info.frac))})`;
    });
  }
  setInterval(renderLive, 15_000);

  function renderTiles() {
    const grid = $("grid"); grid.textContent = "";
    const folder = S.folder ? findTile(S.folder) : null;
    if (S.folder && !folder) S.folder = null;
    const tiles = folder ? folder.tiles : (S.pages[S.page]?.tiles || []);
    if (folder) {
      const cap = el("div", { className: "keycap framed" }, el("div", { className: "art" }, el("div", { className: "emoji", textContent: "←" })));
      const back = el("button", { className: "tile back-tile" }, cap, el("span", { className: "label", textContent: "Geri" }));
      back.addEventListener("click", () => { haptic(); S.folder = null; renderTiles(); });
      grid.append(back);
    } else {
      renderRecent(grid);
    }
    if (!tiles.length) {
      grid.append(el("p", { className: "empty", textContent: "Bu sayfada tuş yok. PC'deki Furq! deck'ten ekleyebilirsin." }));
      return;
    }
    for (const t of tiles) grid.append(makeTile(t));
    $("pageTitle").textContent = folder ? `${S.pages[S.page]?.name || ""} › ${folder.label}` : (S.pages[S.page]?.name || "Furq! deck");
    renderToggles(); renderSliders(); renderLive();
    fitGrid();
    if (tiles.some((t) => t.kind === "slider" && t.target.startsWith("brightness:")) && !S.monitors) send({ cmd: "monitors" });
  }

  const finishRun = (id) => document.querySelector(`.tile.running[data-id="${CSS.escape(String(id))}"]`)?.classList.remove("running");

  function renderToggles() {
    if (!S.audio) return;
    document.querySelectorAll(".tile").forEach((b) => {
      const t = b.dataset.id ? findTile(b.dataset.id) : null;
      if (!t || (t.kind !== "mic_toggle" && t.kind !== "mute_toggle")) return;
      const off = !!(t.kind === "mic_toggle" ? S.audio.mic_muted : S.audio.muted);
      b.classList.toggle("off", off);
      const img = b.querySelector(".keycap.nebula > img");
      if (img) {
        const wanted = t.kind === "mic_toggle"
          ? (off ? "nebula_mic-off.jpg" : "nebula_mic-on.jpg")
          : (off ? "nebula_audio-mute.jpg" : "nebula_audio-mixer-audio-on.jpg");
        const url = iconUrl(wanted);
        if (img.getAttribute("src") !== url) img.src = url;
        return;
      }
      const m = b.querySelector(".art .mask");
      if (m && (t.icon || "").startsWith("ph_")) {
        const name = t.kind === "mic_toggle" ? (off ? "ph_microphone-slash.svg" : "ph_microphone.svg")
                                             : (off ? "ph_speaker-x.svg" : "ph_speaker-high.svg");
        if (m.dataset.icon !== name) setMask(m, name);
      }
    });
  }

  // ------------------------------------------------------------ audio
  function setSlider(node, v) { node.value = v; node.style.setProperty("--p", v + "%"); }
  function throttled(obj) {
    const now = Date.now(); clearTimeout(S.dragTimer);
    if (now - S.lastSent > 80) { S.lastSent = now; send(obj); }
    else S.dragTimer = setTimeout(() => { S.lastSent = Date.now(); send(obj); }, 90);
  }

  function renderAudio() {
    const a = S.audio; if (!a) return;
    if (!S.dragging) { setSlider($("vol"), a.volume); $("volVal").textContent = a.volume; }
    setMask($("muteIcon"), a.muted ? "ph_speaker-x.svg" : "ph_speaker-high.svg");
    $("muteBtn").classList.toggle("muted-btn", !!a.muted);
    const out = (a.outputs || []).find((o) => o.default);
    $("outName").textContent = out ? out.name : "Ses çıkışı";
  }

  function deviceChoices(box, devices, cmd) {
    box.textContent = "";
    if (!devices.length) { box.append(el("p", { className: "muted", textContent: "Cihaz bulunamadı." })); return; }
    for (const d of devices) {
      const icon = cmd === "input" ? "ph_microphone.svg"
        : /kulak|head|fuxi|h3|buds|airpods/i.test(d.name) ? "ph_headphones.svg" : "ph_speaker-high.svg";
      const b = el("button", { className: d.default ? "on" : "" }, maskEl(icon), el("span", { textContent: d.name }));
      b.addEventListener("click", () => { haptic(); if (!d.default) send({ cmd, device: d.id }); });
      box.append(b);
    }
  }

  function renderApps() {
    const box = $("apps"); box.textContent = "";
    if (!S.audio.apps.length) { box.append(el("p", { className: "muted", textContent: "Ses çalan uygulama yok." })); return; }
    for (const a of S.audio.apps) {
      const r = el("input", { type: "range", min: 0, max: 100 }); setSlider(r, a.volume);
      r.addEventListener("pointerdown", () => { S.dragging = true; });
      r.addEventListener("input", () => { setSlider(r, r.value); throttled({ cmd: "app_volume", name: a.name, value: +r.value }); });
      box.append(el("div", { className: "row" }, el("span", { className: "name", textContent: a.name }), r));
    }
  }

  // ------------------------------------------------------------ system sheet + topline
  function perfCell(k, v, frac, sub) {
    const bar = el("div"); bar.style.transform = `scaleX(${frac ?? 0})`;
    const cell = el("div", { className: "perf-cell" }, el("div", { className: "k", textContent: k }),
      el("div", { className: "v", textContent: v }), el("div", { className: "b" }, bar));
    if (sub) cell.append(el("div", { className: "k", textContent: sub }));
    return cell;
  }

  function renderPerf() {
    const p = S.perf; if (!p) return;
    const strip = $("perfStrip"); strip.textContent = "";
    [["CPU", p.cpu], ["GPU", p.gpu], ["RAM", p.ram]].filter(([, v]) => v !== null && v !== undefined)
      .forEach(([k, v], i) => { if (i) strip.append(" · "); strip.append(k + " ", el("b", { textContent: v + "%" })); });
    if (!$("sysSheet").classList.contains("open")) return;
    const g = $("perfGrid"); g.textContent = "";
    g.append(perfCell("CPU", p.cpu + "%", p.cpu / 100),
      perfCell("GPU", p.gpu == null ? "--" : p.gpu + "%", (p.gpu || 0) / 100),
      perfCell("RAM", p.ram + "%", p.ram / 100, `${p.ram_used_gb} / ${p.ram_total_gb} GB`),
      perfCell("VRAM", p.vram_gb == null ? "--" : p.vram_gb + " GB", 0));
  }

  function tickClock() { $("clock").textContent = new Date().toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" }); }
  tickClock(); setInterval(tickClock, 10_000);

  function renderMonitors(list) {
    const box = $("monitors"); box.textContent = "";
    if (!list.length) { box.append(el("p", { className: "muted", textContent: "Monitör bulunamadı." })); return; }
    for (const m of list) {
      if (m.brightness === null) { box.append(el("p", { className: "muted", textContent: `${m.name}: DDC/CI desteklenmiyor` })); continue; }
      const r = el("input", { type: "range", min: 0, max: 100 }); setSlider(r, m.brightness);
      r.addEventListener("input", () => { setSlider(r, r.value); throttled({ cmd: "brightness", index: m.index, value: +r.value }); });
      box.append(el("div", { className: "row" }, maskEl("ph_sun.svg"), el("span", { className: "name", textContent: `${m.index + 1}. ${m.name}` }), r));
    }
  }

  function renderWindows(list) {
    const box = $("winList"); box.textContent = "";
    if (!list.length) { box.append(el("p", { className: "muted", textContent: "Açık pencere yok." })); return; }
    for (const w of list) {
      const icon = w.icon ? el("img", { src: iconUrl(w.icon), alt: "" }) : maskEl("ph_app-window.svg");
      const b = el("button", {}, icon, el("span", { className: "txt" },
        el("b", { textContent: w.title }), el("small", { className: "muted", textContent: w.app })));
      b.addEventListener("click", () => { haptic(); send({ cmd: "focus", hwnd: w.hwnd }); closeSheets(); });
      box.append(b);
    }
  }

  // ------------------------------------------------------------ media
  function fmtSec(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60), r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }
  function renderMedia() {
    const m = S.media;
    const chip = $("npChip"), view = $("media");
    if (!m || !m.title) {
      chip.hidden = true; view.classList.remove("playing");
      $("npTitle").textContent = "Bir şey çalmıyor"; $("npArtist").textContent = ""; $("npSrc").textContent = "";
      $("npThumb").removeAttribute("src"); $("npBg").style.backgroundImage = ""; $("npBar").style.transform = "scaleX(0)";
      $("npPos").textContent = "00:00"; $("npDur").textContent = "00:00";
      if (S.view === "media") renderSources();
      return;
    }
    chip.hidden = false; chip.classList.toggle("playing", !!m.playing);
    view.classList.toggle("playing", !!m.playing);
    $("chipText").textContent = m.artist ? `${m.title} — ${m.artist}` : m.title;
    if (m.thumb && $("chipArt").getAttribute("src") !== m.thumb) $("chipArt").src = m.thumb;
    $("npTitle").textContent = m.title; $("npArtist").textContent = m.artist;
    $("npSrc").textContent = (m.pinned ? "📌 " : "") + m.app;
    if (m.thumb && $("npThumb").getAttribute("src") !== m.thumb) {
      $("npThumb").src = m.thumb; $("npBg").style.backgroundImage = `url("${m.thumb}")`;
    } else if (!m.thumb) {
      $("npThumb").removeAttribute("src"); $("npBg").style.backgroundImage = "";
    }
    tickProgress();
    if (S.view === "media") renderSources();
  }

  function tickProgress() {
    const m = S.media;
    if (!m || !m.duration) {
      $("npBar").style.transform = "scaleX(0)";
      $("npPos").textContent = "00:00"; $("npDur").textContent = "00:00";
      return;
    }
    let pos = m.position;
    if (m.playing && m.updated) pos += Math.max(0, Date.now() / 1000 - m.updated);
    pos = Math.min(m.duration, Math.max(0, pos));
    $("npBar").style.transform = `scaleX(${pos / m.duration})`;
    $("npPos").textContent = fmtSec(pos);
    $("npDur").textContent = fmtSec(m.duration);
  }
  setInterval(tickProgress, 1000);

  function renderSources() {
    const box = $("sources"); box.textContent = "";
    const list = S.media?.source_list || [];
    if (list.length < 2) return;
    const auto = el("button", { className: S.media && !S.media.pinned ? "on" : "" }, el("span", { textContent: "Otomatik" }));
    auto.addEventListener("click", () => { haptic(); send({ cmd: "media_pick", source: null }); });
    box.append(auto);
    for (const s of list) {
      const on = S.media.pinned && s.id === S.media.source_id;
      const b = el("button", { className: on ? "on" : "" }, el("span", { className: "txt" }, el("b", { textContent: s.app }),
        el("small", { textContent: (s.playing ? "▶ " : "⏸ ") + (s.title || "—") })));
      b.addEventListener("click", () => { haptic(); send({ cmd: "media_pick", source: s.id }); });
      box.append(b);
    }
  }

  // ------------------------------------------------------------ sheets
  const SHEETS = ["audioSheet", "sysSheet", "winSheet"];
  function openSheet(id) {
    SHEETS.forEach((s) => $(s).classList.toggle("open", s === id)); $("scrim").classList.add("show");
    if (id === "sysSheet") { send({ cmd: "monitors" }); send({ cmd: "meter", on: true }); renderPerf(); }
    if (id === "winSheet") send({ cmd: "windows" });
    refreshOpenSheets();
  }
  function closeSheets() {
    if ($("sysSheet").classList.contains("open")) send({ cmd: "meter", on: false });
    SHEETS.forEach((s) => $(s).classList.remove("open")); $("scrim").classList.remove("show");
  }
  function refreshOpenSheets() {
    if (!S.audio || S.dragging) return;
    if ($("audioSheet").classList.contains("open")) { deviceChoices($("outputs"), S.audio.outputs || [], "output"); renderApps(); }
    if ($("sysSheet").classList.contains("open")) deviceChoices($("inputs"), S.audio.inputs || [], "input");
  }
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeSheets));
  $("scrim").addEventListener("click", closeSheets);
  $("mixBtn").addEventListener("click", () => openSheet("audioSheet"));
  $("outName").addEventListener("click", () => openSheet("audioSheet"));
  $("sysBtn").addEventListener("click", () => openSheet("sysSheet"));
  $("perfStrip").addEventListener("click", () => openSheet("sysSheet"));

  // ------------------------------------------------------------ touchpad
  const pad = { pts: new Map(), moved: false, start: 0, accX: 0, accY: 0, scrollAcc: 0, raf: 0,
    holdTimer: null, dragging: false, maxTouches: 0, lastMid: null };
  const SENS = 2.2, ACCEL = 0.045, TAP_MS = 220, TAP_PX = 10, DRAG_MS = 450;
  function flushMove() {
    pad.raf = 0;
    if (pad.accX || pad.accY) { send({ cmd: "mouse_move", dx: Math.round(pad.accX), dy: Math.round(pad.accY) }); pad.accX = pad.accY = 0; }
    if (Math.abs(pad.scrollAcc) >= 1) { send({ cmd: "mouse_scroll", dy: Math.round(pad.scrollAcc) }); pad.scrollAcc = 0; }
  }
  const queue = () => { if (!pad.raf) pad.raf = requestAnimationFrame(flushMove); };
  const midpoint = () => { const p = [...pad.pts.values()]; return { x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2 }; };
  const area = $("padArea");
  area.addEventListener("pointerdown", (e) => {
    area.setPointerCapture(e.pointerId);
    pad.pts.set(e.pointerId, { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY });
    pad.maxTouches = Math.max(pad.maxTouches, pad.pts.size);
    if (pad.pts.size === 1) {
      pad.moved = false; pad.start = performance.now(); pad.maxTouches = 1;
      pad.holdTimer = setTimeout(() => { if (!pad.moved) { pad.dragging = true; area.classList.add("dragging"); haptic(30);
        send({ cmd: "mouse_button", button: "left", action: "down" }); } }, DRAG_MS);
    } else if (pad.pts.size === 2) { clearTimeout(pad.holdTimer); pad.lastMid = midpoint(); }
  });
  area.addEventListener("pointermove", (e) => {
    const p = pad.pts.get(e.pointerId); if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y; p.x = e.clientX; p.y = e.clientY;
    if (Math.hypot(p.x - p.sx, p.y - p.sy) > TAP_PX) { pad.moved = true; if (!pad.dragging) clearTimeout(pad.holdTimer); }
    if (pad.pts.size === 1) { const gain = SENS * (1 + ACCEL * Math.hypot(dx, dy)); pad.accX += dx * gain; pad.accY += dy * gain; queue(); }
    else if (pad.pts.size === 2) { const m = midpoint(); pad.scrollAcc += -(m.y - pad.lastMid.y) * 6; pad.lastMid = m; queue(); }
  });
  const endPointer = (e) => {
    if (!pad.pts.has(e.pointerId)) return;
    pad.pts.delete(e.pointerId);
    if (pad.pts.size > 0) return;
    clearTimeout(pad.holdTimer);
    const quick = performance.now() - pad.start < TAP_MS;
    if (pad.dragging) { send({ cmd: "mouse_button", button: "left", action: "up" }); pad.dragging = false; area.classList.remove("dragging"); }
    else if (!pad.moved && quick) { haptic(8); send({ cmd: "mouse_button", button: pad.maxTouches >= 2 ? "right" : "left" }); }
  };
  area.addEventListener("pointerup", endPointer);
  area.addEventListener("pointercancel", endPointer);
  $("padLeft").addEventListener("click", () => { haptic(); send({ cmd: "mouse_button", button: "left" }); });
  $("padRight").addEventListener("click", () => { haptic(); send({ cmd: "mouse_button", button: "right" }); });
  $("padBtn").addEventListener("click", () => $("pad").classList.add("show"));
  $("padClose").addEventListener("click", () => { $("kbInput").blur(); $("pad").classList.remove("show"); });

  // Gboard IME composition support
  const kb = $("kbInput"), SENTINEL = "\u200b";
  let composing = false;
  const resetKb = () => { kb.value = SENTINEL; kb.setSelectionRange(1, 1); };
  const flushKb = () => {
    const v = kb.value;
    if (!v.startsWith(SENTINEL)) send({ cmd: "key", key: "backspace" });
    else if (v.length > 1) send({ cmd: "type", text: v.slice(1).normalize("NFC") });
    resetKb();
  };
  $("kbBtn").addEventListener("click", () => { resetKb(); kb.focus(); });
  kb.addEventListener("compositionstart", () => { composing = true; });
  kb.addEventListener("compositionend", () => { composing = false; flushKb(); });
  kb.addEventListener("input", (e) => { if (!composing && !e.isComposing) flushKb(); });
  kb.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); send({ cmd: "key", key: "enter" }); } });

  // ------------------------------------------------------------ idle clock
  let idleTimer = null;
  const DAY_FMT = new Intl.DateTimeFormat("tr-TR", { weekday: "long", day: "numeric", month: "long" });
  function showIdle() {
    if ($("pad").classList.contains("show")) { resetIdle(); return; }
    closeSheets(); $("idle").classList.add("show"); tickIdle();
  }
  function tickIdle() {
    if (!$("idle").classList.contains("show")) return;
    const now = new Date();
    $("idleTime").textContent = now.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
    $("idleDate").textContent = DAY_FMT.format(now);
    $("idleMedia").textContent = S.media?.title ? `♪ ${S.media.title}${S.media.artist ? " — " + S.media.artist : ""}` : "";
    $("idlePerf").textContent = S.perf ? `CPU ${S.perf.cpu}% · GPU ${S.perf.gpu ?? "--"}% · RAM ${S.perf.ram}%` : "";
    const h = now.getHours();
    $("idle").classList.toggle("night", h >= 23 || h < 7);
  }
  setInterval(tickIdle, 5000);
  function resetIdle() {
    clearTimeout(idleTimer);
    const minutes = S.settings.idle_minutes ?? 5;
    if (minutes > 0) idleTimer = setTimeout(showIdle, minutes * 60_000);
  }
  $("idle").addEventListener("pointerdown", (e) => { e.preventDefault(); e.stopPropagation(); $("idle").classList.remove("show"); resetIdle(); });
  document.addEventListener("pointerdown", resetIdle, { capture: true });

  // ------------------------------------------------------------ wiring
  const vol = $("vol");
  vol.addEventListener("pointerdown", () => { S.dragging = true; });
  window.addEventListener("pointerup", () => { setTimeout(() => { S.dragging = false; }, 500); });
  vol.addEventListener("input", () => { setSlider(vol, vol.value); $("volVal").textContent = vol.value; throttled({ cmd: "volume", value: +vol.value }); });
  $("muteBtn").addEventListener("click", () => { haptic(); send({ cmd: "mute" }); });
  document.querySelectorAll("[data-media]").forEach((b) => b.addEventListener("click", () => { haptic(); send({ cmd: "media", op: b.dataset.media }); }));
  $("codeBtn").addEventListener("click", () => {
    const code = $("code").value.trim();
    if (!/^\d{6}$/.test(code)) { toast("Kod 6 haneli olmalı", true); return; }
    store.set(TOKEN_KEY, code); $("pair").classList.remove("show"); connect();
  });

  async function wake() { try { await navigator.wakeLock?.request("screen"); } catch { /* not supported */ } }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });
  wake();
  setView("grid");
  connect();
})();
