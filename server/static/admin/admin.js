/* Furq! deck Desktop Studio Editor. Live OLED Nebula keycap previews + categorized icon picker. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const IMG_RE = /\.(png|jpe?g|webp|gif|svg)$/i;
  const SWATCHES = ["#40e0d0", "#879dff", "#faaf3a", "#00bb54", "#ef233c", "#c084fc", "#38bdf8"];
  const MEDIA = { play_pause: "Oynat / Durdur", next: "Sonraki", prev: "Önceki" };
  const POWER = { lock: "Kilitle", sleep: "Uyku", restart: "Yeniden başlat", shutdown: "Kapat" };
  const LIVE = { clock: "Saat", date: "Tarih", cpu: "CPU %", gpu: "GPU %", ram: "RAM %", media: "Çalan şarkı" };
  const WIN_OPS = {
    always_on_top: "Her zaman üstte (Sabitle)",
    move_monitor: "Diğer monitöre taşı",
    snap_left: "Sola yasla",
    snap_right: "Sağa yasla",
    maximize: "Tam ekran / Büyüt",
  };
  const STEP_TYPES = { launch: "Program aç", hotkey: "Kısayol", media: "Medya", delay: "Bekle", type: "Yazı yaz" };
  const KINDS = [
    ["app", "Uygulama", "ph_squares-four.svg", "Bilgisayardaki bir uygulama"],
    ["game", "Oyun", "ph_game-controller.svg", "Steam / Epic / Xbox"],
    ["launch", "Program / site", "ph_app-window.svg", "exe yolu, link ya da URI"],
    ["hotkey", "Kısayol", "ph_keyboard.svg", "Tuş kombinasyonu"],
    ["media", "Medya", "ph_waveform.svg", "Oynat, sonraki…"],
    ["macro", "Makro", "ph_lightning.svg", "Birden çok adım"],
    ["slider", "Kaydırıcı", "ph_sliders-horizontal.svg", "Ses, mikrofon, parlaklık"],
    ["live", "Canlı tuş", "ph_gauge.svg", "Saat, CPU, şarkı"],
    ["timer", "Sayaç / Pomodoro", "ph_clock.svg", "Canlı geri sayım / kronometre"],
    ["output_toggle", "Kulaklık / Hoparlör", "ph_headphones.svg", "Tek tuş ses çıkışı geçişi"],
    ["window_op", "Pencere işlemi", "ph_desktop.svg", "Üste sabitle, monitör taşı"],
    ["folder", "Klasör", "ph_stack.svg", "İçinde başka tuşlar"],
    ["mic_toggle", "Mikrofon", "ph_microphone.svg", "Aç / kapat"],
    ["mute_toggle", "Ses", "ph_speaker-high.svg", "Sessize al / aç"],
    ["power", "Güç", "ph_power.svg", "Kilit, uyku, kapat"],
    ["windows", "Pencereler", "ph_stack.svg", "Açık pencereler arası geçiş"],
  ];
  const KIND_NAME = Object.fromEntries(KINDS.map(([k, n]) => [k, n]));

  const APP_RING = [
    [/prime/i, "#00a8e1"], [/netflix/i, "#e50914"], [/disney/i, "#1e63ff"],
    [/brave/i, "#fb542b"], [/opera/i, "#fa1e4e"], [/chrome/i, "#38bdf8"], [/firefox/i, "#f97316"],
    [/claude/i, "#e0815b"], [/code|vscode/i, "#0098ff"], [/cursor/i, "#a855f7"],
    [/antigravity/i, "#40e0d0"], [/terminal/i, "#94a3b8"], [/github/i, "#c084fc"],
    [/epic/i, "#cbd5e1"], [/steam/i, "#3b82f6"], [/xbox/i, "#22c55e"],
    [/discord/i, "#879dff"], [/spotify/i, "#56ba62"], [/whatsapp/i, "#25d366"], [/youtube/i, "#db0505"],
  ];

  let L = { pages: [], theme: { accent: "#40e0d0", mode: "dark", preset: "nebula" }, settings: { pc_name: "", idle_minutes: 5, columns: 4 } };
  let meta = { token: "", lan: [], port: 8765 };
  let sel = { page: 0, folder: null, tile: null };
  let dirty = false;

  // ------------------------------------------------------------ helpers
  async function api(method, url, body) {
    const res = await fetch(url, { method, headers: { "Content-Type": "application/json", "X-PCDeck-Admin": "1" },
      body: body === undefined ? undefined : JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || res.statusText);
    return data;
  }
  const status = (msg, cls = "") => { const s = $("status"); s.textContent = msg; s.className = "status " + cls; };
  function markDirty() { dirty = true; status("Kaydedilmemiş değişiklik var", "dirty"); }
  const iconUrl = (n) => "/icons/" + encodeURIComponent(n) + "?v=2";
  function maskEl(name) { const m = el("span", { className: "mask" }); m.style.setProperty("--icon", `url("${iconUrl(name)}")`); return m; }
  const slug = (s) => (s.toLowerCase().replace(/ı/g, "i").normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "tus").slice(0, 24);
  const allTiles = () => L.pages.flatMap((p) => p.tiles.flatMap((t) => (t.kind === "folder" ? [t, ...t.tiles] : [t])));
  function uniqueId(base) {
    const used = new Set([...allTiles().map((t) => t.id), ...L.pages.map((p) => p.id)]);
    let id = base, n = 2; while (used.has(id)) id = `${base}-${n++}`.slice(0, 32); return id;
  }
  const page = () => L.pages[sel.page];
  const folderTile = () => (sel.folder ? page()?.tiles.find((t) => t.id === sel.folder) : null);
  const currentTiles = () => folderTile()?.tiles ?? page()?.tiles ?? [];

  function tileRing(t) {
    if (t.color) return t.color;
    if (t.kind === "power") return { shutdown: "#ef233c", restart: "#faaf3a", sleep: "#879dff", lock: "#40e0d0" }[t.op] || "#ef233c";
    if (t.kind === "mic_toggle") return "#faaf3a";
    if (t.kind === "mute_toggle" || t.kind === "output_toggle") return "#16a8e8";
    if (t.kind === "media") return "#0088e8";
    if (t.kind === "windows" || t.kind === "window_op") return "#38bdf8";
    if (t.kind === "timer") return "#faaf3a";
    if (t.kind === "macro") return "#c084fc";
    if (t.kind === "folder") return "#879dff";
    if (t.kind === "live") return { cpu: "#38bdf8", gpu: "#c084fc", ram: "#faaf3a", media: "#56ba62" }[t.source] || L.theme.accent;
    if (t.kind === "slider") {
      if (t.target === "mic") return "#faaf3a";
      if ((t.target || "").startsWith("brightness:")) return "#facc15";
      if ((t.target || "").startsWith("app:")) return "#879dff";
      return "#16a8e8";
    }
    if (t.kind === "launch") {
      const m = APP_RING.find(([re]) => re.test(`${t.id} ${t.label} ${t.target || ""}`));
      if (m) return m[1];
    }
    if (t.kind === "hotkey") {
      const id = `${t.id} ${t.label}`.toLowerCase();
      if (/discord/.test(id)) return "#879dff";
      if (/klip|clip|shot|ekran/.test(id)) return "#00bb54";
      if (/masaüstü|desktop|pencere|tab/.test(id)) return "#38bdf8";
      if (/görev|task/.test(id)) return "#faaf3a";
      return "#00bb54";
    }
    return L.theme.accent || "#40e0d0";
  }

  function setCurrentTiles(tiles) {
    L = { ...L, pages: L.pages.map((p, i) => {
      if (i !== sel.page) return p;
      if (!sel.folder) return { ...p, tiles };
      return { ...p, tiles: p.tiles.map((t) => (t.id === sel.folder ? { ...t, tiles } : t)) };
    }) };
    markDirty();
  }
  function patchTile(id, patch) { setCurrentTiles(currentTiles().map((t) => (t.id === id ? { ...t, ...patch } : t))); }
  function patchPage(patch) { L = { ...L, pages: L.pages.map((p, i) => (i === sel.page ? { ...p, ...patch } : p)) }; markDirty(); }

  // ------------------------------------------------------------ load / save
  async function load() {
    const cfg = await api("GET", "/api/admin/config");
    meta = { token: cfg.token, lan: cfg.lan, port: cfg.port };
    L = { pages: cfg.pages, theme: cfg.theme, settings: cfg.settings };
    sel = { page: Math.max(0, Math.min(sel.page, L.pages.length - 1)), folder: null, tile: null };
    dirty = false; status("");
    renderAll(); showClients(cfg.clients);
  }
  async function save() {
    try {
      status("Kaydediliyor…");
      const res = await api("PUT", "/api/admin/layout", L);
      L = { pages: res.pages, theme: res.theme, settings: res.settings };
      dirty = false; status("Kaydedildi, telefon güncellendi ✓", "ok"); renderAll();
    } catch (e) { status(e.message, "err"); }
  }
  function showClients(n) {
    const c = $("conn");
    c.textContent = n ? `● Bağlı cihaz: ${n}` : "Bağlı telefon yok";
    c.classList.toggle("live", !!n);
  }

  // ------------------------------------------------------------ header: pairing + theme
  function luminance(hex) {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function applyEditorTheme() {
    const preset = L.theme.preset || "nebula";
    document.documentElement.dataset.theme = preset;
    const accent = L.theme.accent || "#40e0d0";
    document.documentElement.style.setProperty("--accent", accent);
    document.documentElement.style.setProperty("--on-accent", luminance(accent) > 0.38 ? "#071616" : "#ffffff");
  }
  function renderHeader() {
    $("code").textContent = meta.token;
    $("urls").textContent = meta.lan.length ? meta.lan.map((ip) => `${ip}:${meta.port}`).join("  ·  ") : "ağ bulunamadı";
    applyEditorTheme();
    const box = $("swatches"); box.textContent = "";
    for (const c of SWATCHES) {
      const b = el("button", { className: "swatch" + (c.toLowerCase() === (L.theme.accent || "").toLowerCase() ? " on" : ""), title: c, ariaLabel: `Vurgu rengi ${c}` });
      b.style.background = c;
      b.addEventListener("click", () => { L = { ...L, theme: { ...L.theme, accent: c } }; markDirty(); renderHeader(); renderGrid(); });
      box.append(b);
    }
    $("accent").value = L.theme.accent || "#40e0d0";
    $("preset").value = L.theme.preset || "nebula";
  }
  $("accent").addEventListener("input", (e) => { L = { ...L, theme: { ...L.theme, accent: e.target.value } }; markDirty(); renderHeader(); renderGrid(); });
  $("preset").addEventListener("change", (e) => {
    const preset = e.target.value;
    L = { ...L, theme: { ...L.theme, preset, mode: preset === "ceramic" ? "light" : "dark" } };
    markDirty(); applyEditorTheme(); renderGrid();
  });
  $("regen").addEventListener("click", async () => {
    if (!window.confirm("Yeni eşleştirme kodu üretilsin mi? Bağlı telefonlar yeni kodu girmek zorunda kalır.")) return;
    try { meta = { ...meta, token: (await api("POST", "/api/admin/token")).token }; renderHeader(); status("Yeni kod hazır", "ok"); }
    catch (e) { status(e.message, "err"); }
  });

  // ------------------------------------------------------------ pages column
  function renderPages() {
    const box = $("pages"); box.textContent = "";
    L.pages.forEach((p, i) => {
      const b = el("button", { className: "page-item" + (i === sel.page ? " on" : "") },
        maskEl(p.icon && p.icon.startsWith("ph_") ? p.icon : "ph_squares-four.svg"),
        el("span", { className: "name", textContent: p.name }), el("span", { className: "count", textContent: String(p.tiles.length) }));
      b.addEventListener("click", () => { sel = { page: i, folder: null, tile: null }; renderAll(); });
      box.append(b);
    });
    renderPageSettings();
  }
  function renderPageSettings() {
    const p = page(); const box = $("pageSettings"); box.textContent = "";
    if (!p) return;
    const name = el("input", { value: p.name, maxLength: 24 });
    name.addEventListener("input", () => { patchPage({ name: name.value }); renderPagesListOnly(); });
    const iconBtn = el("button", { type: "button" }, maskEl(p.icon || "ph_squares-four.svg"), " Sayfa ikonu");
    iconBtn.addEventListener("click", () => pickIcon((icon) => { patchPage({ icon }); renderPages(); }, true));
    const auto = el("input", { value: (p.auto || []).join(", "), placeholder: "ör. Code.exe, @games" });
    auto.addEventListener("change", () => patchPage({ auto: auto.value.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 20) }));
    box.append(el("label", {}, "Sayfa adı", name), iconBtn,
      el("label", {}, "Otomatik aç (öndeki uygulama)", auto),
      el("p", { className: "hint", textContent: "Bu uygulamalar öne gelince telefon bu sayfaya geçer. @games = Steam/Epic/Xbox oyunları." }));
  }
  function renderPagesListOnly() {
    document.querySelectorAll(".page-item .name").forEach((n, i) => { n.textContent = L.pages[i]?.name ?? ""; });
  }
  $("pageAdd").addEventListener("click", () => {
    if (L.pages.length >= 12) { status("En fazla 12 sayfa", "err"); return; }
    const id = uniqueId("sayfa");
    L = { ...L, pages: [...L.pages, { id, name: "Yeni sayfa", icon: "ph_squares-four.svg", auto: [], tiles: [] }] };
    sel = { page: L.pages.length - 1, folder: null, tile: null }; markDirty(); renderAll();
  });
  function movePage(delta) {
    const j = sel.page + delta; if (j < 0 || j >= L.pages.length) return;
    const pages = [...L.pages]; [pages[sel.page], pages[j]] = [pages[j], pages[sel.page]];
    L = { ...L, pages }; sel = { ...sel, page: j }; markDirty(); renderPages();
  }
  $("pageUp").addEventListener("click", () => movePage(-1));
  $("pageDown").addEventListener("click", () => movePage(1));
  $("pageDel").addEventListener("click", () => {
    if (L.pages.length <= 1) { status("En az bir sayfa kalmalı", "err"); return; }
    if (!window.confirm(`"${page().name}" sayfası ve içindeki ${page().tiles.length} tuş silinsin mi?`)) return;
    L = { ...L, pages: L.pages.filter((_, i) => i !== sel.page) };
    sel = { page: Math.max(0, sel.page - 1), folder: null, tile: null }; markDirty(); renderAll();
  });

  // ------------------------------------------------------------ settings
  function renderSettings() {
    $("pcName").value = L.settings.pc_name || ""; $("columns").value = String(L.settings.columns || 4);
    $("idle").value = String(L.settings.idle_minutes ?? 5);
    const ss = L.settings.screensaver || "";
    if ($("ssName")) $("ssName").textContent = ss ? `Aktif: ${ss}` : "Varsayılan (saf OLED siyah)";
    if ($("ssClearBtn")) $("ssClearBtn").disabled = !ss;
  }
  const setSetting = (k, v) => { L = { ...L, settings: { ...L.settings, [k]: v } }; markDirty(); };
  $("pcName").addEventListener("input", (e) => setSetting("pc_name", e.target.value.slice(0, 32)));
  $("columns").addEventListener("change", (e) => setSetting("columns", +e.target.value));
  $("idle").addEventListener("change", (e) => setSetting("idle_minutes", Math.max(0, Math.min(120, +e.target.value || 0))));
  $("ssUploadBtn")?.addEventListener("click", () => $("ssUpload").click());
  $("ssUpload")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    if (file.size > 50_000_000) { status("Video/resim 50 MB'tan küçük olmalı", "err"); return; }
    try {
      status("Ekran koruyucu yükleniyor…");
      const res = await fetch("/api/admin/screensaver", {
        method: "POST",
        headers: { "X-PCDeck-Admin": "1", "X-Filename": encodeURIComponent(file.name) },
        body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || data.error || res.statusText);
      L = { ...L, settings: { ...L.settings, screensaver: data.screensaver } };
      renderSettings(); status("Ekran koruyucu telefona gönderildi ✓", "ok");
    } catch (err) { status(err.message || "Yüklenemedi", "err"); }
  });
  $("ssClearBtn")?.addEventListener("click", async () => {
    try {
      await api("DELETE", "/api/admin/screensaver");
      L = { ...L, settings: { ...L.settings, screensaver: "" } };
      renderSettings(); status("Ekran koruyucu kaldırıldı", "ok");
    } catch (err) { status(err.message, "err"); }
  });

  // ------------------------------------------------------------ grid (OLED Nebula previews)
  function tilePreview(t) {
    const b = el("div", { className: "tile" + (t.id === sel.tile ? " on" : ""), draggable: true, tabIndex: 0 });
    b.dataset.id = t.id;
    b.style.setProperty("--ring", tileRing(t));
    const cap = el("div", { className: "cap" });
    const icon = t.icon || "";
    if (icon.startsWith("nebula_")) {
      cap.classList.add("nebula");
      cap.append(el("img", { src: iconUrl(icon), alt: "" }));
    } else if (icon.startsWith("steam_")) {
      cap.classList.add("cover");
      cap.append(el("img", { src: iconUrl(icon), alt: "" }));
    } else if (icon.startsWith("ph_")) {
      cap.classList.add("framed");
      const m = maskEl(icon); m.classList.add("glyph"); cap.append(m);
    } else if (IMG_RE.test(icon)) {
      cap.classList.add("app-framed");
      cap.append(el("img", { className: "glyph", src: iconUrl(icon), alt: "" }));
    } else if (icon) {
      cap.classList.add("framed");
      cap.append(el("div", { className: "emoji", textContent: icon }));
    } else {
      cap.classList.add("framed");
    }
    cap.append(el("span", { className: "kind", textContent: KIND_NAME[t.kind] || t.kind }));
    b.append(cap, el("span", { className: "label", textContent: t.label }));
    b.addEventListener("click", () => { sel = { ...sel, tile: t.id }; renderGrid(); renderEditor(); });
    b.addEventListener("keydown", (e) => { if (e.key === "Enter") b.click(); });
    b.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", t.id); b.classList.add("dragging"); });
    b.addEventListener("dragend", () => b.classList.remove("dragging"));
    b.addEventListener("dragover", (e) => { e.preventDefault(); b.classList.add("drop-before"); });
    b.addEventListener("dragleave", () => b.classList.remove("drop-before"));
    b.addEventListener("drop", (e) => {
      e.preventDefault(); b.classList.remove("drop-before");
      const from = e.dataTransfer.getData("text/plain"); if (!from || from === t.id) return;
      const moving = currentTiles().find((x) => x.id === from); if (!moving) return;
      const list = currentTiles().filter((x) => x.id !== from);
      const at = list.findIndex((x) => x.id === t.id);
      setCurrentTiles([...list.slice(0, at), moving, ...list.slice(at)]); renderGrid();
    });
    return b;
  }
  function renderGrid() {
    const grid = $("grid"); grid.textContent = "";
    const f = folderTile();
    $("gridTitle").textContent = f ? `${page().name} › ${f.label}` : `${page()?.name ?? ""} · tuşlar`;
    $("folderBack").hidden = !f;
    if (!currentTiles().length) grid.append(el("p", { className: "empty-hint", textContent: "Burası boş. “＋ Tuş ekle” ile başla." }));
    for (const t of currentTiles()) grid.append(tilePreview(t));
    const add = el("button", { className: "add-tile", textContent: "＋ Tuş ekle" });
    add.addEventListener("click", () => openKinds());
    grid.append(add);
  }
  $("folderBack").addEventListener("click", () => { sel = { ...sel, tile: sel.folder, folder: null }; renderGrid(); renderEditor(); });

  // ------------------------------------------------------------ add tile
  function openKinds() {
    const grid = $("kindGrid"); grid.textContent = "";
    for (const [kind, name, icon, desc] of KINDS) {
      if (kind === "folder" && sel.folder) continue;
      const b = el("button", { type: "button" }, maskEl(icon), el("b", { textContent: name }), el("small", { className: "muted", textContent: desc }));
      b.addEventListener("click", () => { $("kindDlg").close(); addKind(kind); });
      grid.append(b);
    }
    $("kindDlg").showModal();
  }
  function addTile(tile) {
    if (currentTiles().length >= (sel.folder ? 24 : 48)) { status("Burası dolu", "err"); return; }
    setCurrentTiles([...currentTiles(), tile]); sel = { ...sel, tile: tile.id }; renderAll();
  }
  function addKind(kind) {
    const make = (label, extra) => ({ id: uniqueId(slug(label)), label, icon: "", color: "", ...extra });
    switch (kind) {
      case "app": return pickFrom("Uygulama seç", "/api/admin/apps", (a) => a.name, (a) => a.target, (a) =>
        addTile(make(a.name.slice(0, 40), { kind: "launch", target: a.target })));
      case "game": return pickFrom("Oyun seç", "/api/admin/games", (g) => g.name, (g) => g.source, (g) =>
        addTile({ ...g.tile, id: uniqueId(g.tile.id), color: "" }));
      case "launch": return addTile(make("Yeni program", { kind: "launch", icon: "ph_app-window.svg", target: "https://" }));
      case "hotkey": return addTile(make("Kısayol", { kind: "hotkey", icon: "nebula_hotkey.jpg", keys: ["ctrl", "c"] }));
      case "media": return addTile(make("Oynat / Durdur", { kind: "media", icon: "nebula_multimedia-play-pause.jpg", op: "play_pause" }));
      case "macro": return addTile(make("Makro", { kind: "macro", icon: "ph_lightning.svg", steps: [{ type: "delay", ms: 500 }] }));
      case "slider": return addTile(make("Ses", { kind: "slider", icon: "ph_speaker-high.svg", target: "master" }));
      case "live": return addTile(make("CPU", { kind: "live", icon: "ph_cpu.svg", source: "cpu" }));
      case "timer": return addTile(make("Pomodoro", { kind: "timer", icon: "ph_clock.svg", seconds: 1500 }));
      case "output_toggle": return addTile(make("Kulaklık / Hoparlör", { kind: "output_toggle", icon: "ph_headphones.svg", devices: [] }));
      case "window_op": return addTile(make("Üste sabitle", { kind: "window_op", icon: "ph_desktop.svg", op: "always_on_top" }));
      case "folder": return addTile(make("Klasör", { kind: "folder", icon: "nebula_folder-apps.jpg",
        tiles: [{ id: uniqueId("klasor-tus"), kind: "mute_toggle", label: "Ses", icon: "nebula_audio-mixer-audio-on.jpg", color: "" }] }));
      case "mic_toggle": return addTile(make("Mikrofon", { kind: "mic_toggle", icon: "nebula_mic-on.jpg" }));
      case "mute_toggle": return addTile(make("Ses", { kind: "mute_toggle", icon: "nebula_audio-mixer-audio-on.jpg" }));
      case "power": return addTile(make("Kilitle", { kind: "power", icon: "ph_lock.svg", op: "lock" }));
      case "windows": return addTile(make("Pencereler", { kind: "windows", icon: "ph_app-window.svg" }));
      default: return undefined;
    }
  }

  async function pickFrom(title, url, nameOf, subOf, onPick) {
    $("pickTitle").textContent = title; $("pickSearch").value = ""; $("pickList").textContent = "Yükleniyor…";
    $("pickDlg").showModal(); $("pickSearch").focus();
    let items = [];
    try { const data = await api("GET", url); items = data.apps || data.games || []; }
    catch (e) { $("pickList").textContent = e.message; return; }
    const render = () => {
      const q = $("pickSearch").value.trim().toLowerCase(); const box = $("pickList"); box.textContent = "";
      const rows = items.filter((it) => nameOf(it).toLowerCase().includes(q)).slice(0, 120);
      if (!rows.length) { box.textContent = "Sonuç yok"; return; }
      for (const it of rows) {
        const b = el("button", { type: "button" }, el("span", { textContent: nameOf(it) }),
          el("small", { textContent: String(subOf(it)).replace(/^shell:AppsFolder\\/, "").slice(0, 40) }));
        b.addEventListener("click", () => { $("pickDlg").close(); onPick(it); });
        box.append(b);
      }
    };
    $("pickSearch").oninput = render; render();
  }

  // ------------------------------------------------------------ editor
  const field = (label, input) => el("label", {}, label, input);
  function textInput(value, onChange, placeholder = "") {
    const i = el("input", { value: value ?? "", placeholder }); i.addEventListener("input", () => onChange(i.value)); return i;
  }
  function selectInput(options, value, onChange) {
    const s = el("select"); for (const [k, v] of Object.entries(options)) s.append(el("option", { value: k, textContent: v }));
    s.value = value; s.addEventListener("change", () => onChange(s.value)); return s;
  }
  const keysToText = (keys) => (keys || []).join("+");
  const textToKeys = (txt) => txt.split("+").map((k) => k.trim().toLowerCase()).filter(Boolean).slice(0, 4);

  function kindFields(t) {
    const set = (patch) => { patchTile(t.id, patch); renderGrid(); };
    switch (t.kind) {
      case "launch": return [field("Hedef (exe yolu, link, steam://…)", textInput(t.target, (v) => set({ target: v })))];
      case "hotkey": return [field("Tuşlar (+ ile ayır)", textInput(keysToText(t.keys), (v) => set({ keys: textToKeys(v) }), "ctrl+shift+m")),
        el("p", { className: "hint", textContent: "Kullanılabilir: ctrl, shift, alt, win, f1–f24, harfler, rakamlar, esc, tab, enter, space, printscreen…" })];
      case "media": return [field("Komut", selectInput(MEDIA, t.op, (v) => set({ op: v })))];
      case "power": return [field("İşlem", selectInput(POWER, t.op, (v) => set({ op: v })))];
      case "live": return [field("Gösterilecek", selectInput(LIVE, t.source, (v) => set({ source: v })))];
      case "window_op": return [field("Pencere işlemi", selectInput(WIN_OPS, t.op || "always_on_top", (v) => set({ op: v })))];
      case "output_toggle": {
        const d0 = (t.devices || [])[0] || "", d1 = (t.devices || [])[1] || "";
        const update = (i, val) => {
          const arr = [i === 0 ? val : ((t.devices || [])[0] || ""), i === 1 ? val : ((t.devices || [])[1] || "")].map((s) => s.trim()).filter(Boolean);
          set({ devices: arr });
        };
        return [
          field("1. Ses cihazı adı (isteğe bağlı)", textInput(d0, (v) => update(0, v), "ör. Kulaklık")),
          field("2. Ses cihazı adı (isteğe bağlı)", textInput(d1, (v) => update(1, v), "ör. Hoparlör")),
          el("p", { className: "hint", textContent: "Boş bırakırsan bilgisayardaki aktif çıkışlar arasında sırayla geçiş yapar." }),
        ];
      }
      case "timer": {
        const secIn = el("input", { type: "number", min: 0, max: 86400, value: t.seconds ?? 1500 });
        secIn.addEventListener("input", () => set({ seconds: Math.max(0, Math.min(86400, parseInt(secIn.value, 10) || 0)) }));
        const presets = el("div", { className: "preset-row" });
        for (const [name, sec] of [["25 dk", 1500], ["10 dk", 600], ["5 dk", 300], ["Kronometre", 0]]) {
          const b = el("button", { type: "button", textContent: name });
          b.addEventListener("click", () => { secIn.value = String(sec); set({ seconds: sec }); });
          presets.append(b);
        }
        return [field("Süre (saniye · 0 = kronometre)", secIn), presets,
          el("p", { className: "hint", textContent: "Telefonda dokun = başlat/durdur · basılı tut = sıfırla." })];
      }
      case "slider": return [field("Kontrol edilecek", textInput(t.target, (v) => set({ target: v.trim() }), "master")),
        el("p", { className: "hint", textContent: "master = ana ses · mic = mikrofon · app:Discord = uygulama sesi · brightness:0 = 1. monitör parlaklığı" })];
      case "folder": {
        const open = el("button", { className: "primary", type: "button", textContent: `Klasörün içini düzenle (${t.tiles.length} tuş)` });
        open.addEventListener("click", () => { sel = { ...sel, folder: t.id, tile: null }; renderGrid(); renderEditor(); });
        return [open];
      }
      case "macro": return [macroEditor(t)];
      default: return [el("p", { className: "hint", textContent: "Bu tuşun ek ayarı yok." })];
    }
  }

  function defaultStep(type) {
    return { launch: { type, target: "" }, hotkey: { type, keys: ["ctrl", "c"] }, media: { type, op: "play_pause" },
      delay: { type, ms: 500 }, type: { type, text: "" } }[type];
  }
  function stepInput(s, onPatch) {
    if (s.type === "launch") return textInput(s.target, (v) => onPatch({ target: v }), "exe / link");
    if (s.type === "hotkey") return textInput(keysToText(s.keys), (v) => onPatch({ keys: textToKeys(v) }), "ctrl+c");
    if (s.type === "media") return selectInput(MEDIA, s.op, (v) => onPatch({ op: v }));
    if (s.type === "delay") {
      const i = el("input", { type: "number", min: 1, max: 10000, value: s.ms });
      i.addEventListener("input", () => onPatch({ ms: Math.max(1, Math.min(10000, +i.value || 1)) }));
      return i;
    }
    return textInput(s.text, (v) => onPatch({ text: v.slice(0, 200) }), "yazılacak metin");
  }
  function macroEditor(t) {
    const wrap = el("div", { className: "steps" });
    const current = () => currentTiles().find((x) => x.id === t.id)?.steps ?? t.steps;
    const setSteps = (steps) => { patchTile(t.id, { steps }); renderEditor(); };
    t.steps.forEach((s, i) => {
      const type = selectInput(STEP_TYPES, s.type, (v) => setSteps(current().map((x, j) => (j === i ? defaultStep(v) : x))));
      const val = stepInput(s, (patch) => patchTile(t.id, { steps: current().map((x, j) => (j === i ? { ...x, ...patch } : x)) }));
      const up = el("button", { type: "button", textContent: "↑", title: "Yukarı" });
      up.addEventListener("click", () => { if (i) { const a = [...current()]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; setSteps(a); } });
      const del = el("button", { type: "button", className: "danger", textContent: "✕", title: "Adımı sil" });
      del.addEventListener("click", () => { if (current().length > 1) setSteps(current().filter((_, j) => j !== i)); });
      wrap.append(el("div", { className: "step" }, type, val, el("div", { className: "acts" }, up, del)));
    });
    const add = el("button", { type: "button", textContent: "＋ Adım ekle" });
    add.addEventListener("click", () => { if (current().length < 20) setSteps([...current(), defaultStep("delay")]); });
    wrap.append(add);
    return wrap;
  }

  function renderEditor() {
    const box = $("editor"); box.textContent = "";
    const t = currentTiles().find((x) => x.id === sel.tile);
    if (!t) { box.append(el("p", { className: "hint", textContent: "Düzenlemek için bir tuşa tıkla ya da “＋ Tuş ekle” ile yeni tuş oluştur." })); return; }
    const prev = el("div", { className: "icon-prev" });
    const icon = t.icon || "";
    if (icon.startsWith("ph_")) prev.append(maskEl(icon));
    else if (IMG_RE.test(icon)) prev.append(el("img", { src: iconUrl(icon), alt: "", className: (icon.startsWith("steam_") || icon.startsWith("nebula_")) ? "full" : "" }));
    else prev.textContent = icon || "—";
    const iconBtn = el("button", { type: "button", textContent: "İkon değiştir" });
    iconBtn.addEventListener("click", () => pickIcon((name) => { patchTile(t.id, { icon: name }); renderGrid(); renderEditor(); }));
    const follow = el("input", { type: "checkbox", checked: !t.color });
    const color = el("input", { type: "color", value: t.color || tileRing(t), disabled: !t.color });
    follow.addEventListener("change", () => { patchTile(t.id, { color: follow.checked ? "" : color.value }); renderGrid(); renderEditor(); });
    color.addEventListener("input", () => { patchTile(t.id, { color: color.value }); renderGrid(); });
    const pageOptions = Object.fromEntries([["", "— başka sayfaya taşı —"], ...L.pages.map((p, i) => [String(i), p.name])]);
    const moveSel = selectInput(pageOptions, "", (v) => {
      if (v === "" || +v === sel.page) return;
      const tile = currentTiles().find((x) => x.id === t.id);
      setCurrentTiles(currentTiles().filter((x) => x.id !== t.id));
      L = { ...L, pages: L.pages.map((p, i) => (i === +v ? { ...p, tiles: [...p.tiles, tile] } : p)) };
      sel = { ...sel, tile: null }; renderAll(); status(`"${tile.label}" taşındı`, "ok");
    });
    const test = el("button", { type: "button", textContent: "Dene" });
    test.addEventListener("click", async () => {
      if (dirty) { status("Denemeden önce kaydet", "err"); return; }
      try { await api("POST", `/api/admin/test/${encodeURIComponent(t.id)}`); status(`"${t.label}" çalıştı`, "ok"); }
      catch (e) { status(e.message, "err"); }
    });
    const del = el("button", { type: "button", className: "danger", textContent: "Sil" });
    del.addEventListener("click", () => {
      if (!window.confirm(`"${t.label}" silinsin mi?`)) return;
      setCurrentTiles(currentTiles().filter((x) => x.id !== t.id)); sel = { ...sel, tile: null }; renderAll();
    });
    const label = textInput(t.label, (v) => { patchTile(t.id, { label: v.slice(0, 40) }); renderGrid(); });
    box.append(
      el("div", { className: "icon-row" }, prev, el("div", { className: "editor" }, el("b", { textContent: KIND_NAME[t.kind] || t.kind }), iconBtn)),
      field("Ad", label),
      el("div", { className: "color-row" }, el("label", { className: "check" }, follow, "Otomatik çerçeve rengi"), color),
      ...kindFields(t));
    if (!sel.folder) box.append(field("Taşı", moveSel));
    box.append(el("div", { className: "editor-actions" }, test, del));
  }

  // ------------------------------------------------------------ categorized Nebula icon picker
  const ICON_CATS = [
    ["nebula", "Nebula Tümü", (n) => n.startsWith("nebula_")],
    ["neb_app", "Uygulamalar", (n) => n.startsWith("nebula_app-") || n.startsWith("nebula_web-")],
    ["neb_audio", "Ses & Medya", (n) => /^nebula_(mic-|audio-|volume-|multimedia-)/.test(n)],
    ["neb_gen", "Genel", (n) => n.startsWith("nebula_") && !/^nebula_(app-|web-|mic-|audio-|volume-|multimedia-|folder-|scene|twitch-|streamlabs-|youtube-)/.test(n)],
    ["neb_fold", "Klasör", (n) => n.startsWith("nebula_folder-")],
    ["neb_stream", "Yayın", (n) => /^nebula_(scene|twitch-|streamlabs-|youtube-)/.test(n)],
    ["svg", "Sistem SVG", (n) => n.startsWith("ph_")],
    ["local", "PC & Yüklenen", (n) => !n.startsWith("nebula_") && !n.startsWith("ph_")],
  ];

  let iconCallback = null, cachedIcons = [], iconCat = "nebula", iconOnlyBuiltin = false;
  function renderIconPicker() {
    const q = $("iconSearch").value.trim().toLowerCase();
    const tabs = $("iconTabs"); tabs.textContent = "";
    const cats = iconOnlyBuiltin ? ICON_CATS.filter(([k]) => k === "svg") : ICON_CATS;
    if (!cats.some(([k]) => k === iconCat)) iconCat = cats[0][0];
    for (const [key, title] of cats) {
      const b = el("button", { type: "button", className: key === iconCat ? "on" : "", textContent: title });
      b.addEventListener("click", () => { iconCat = key; renderIconPicker(); });
      tabs.append(b);
    }
    const pred = cats.find(([k]) => k === iconCat)?.[2] || (() => true);
    const list = cachedIcons.filter((n) => (q ? (iconOnlyBuiltin ? n.startsWith("ph_") : true) : pred(n)) && n.toLowerCase().includes(q));
    $("iconCount").textContent = `${list.length} ikon`;
    const box = $("iconList"); box.textContent = "";
    if (!list.length) { box.append(el("p", { className: "muted", textContent: "Eşleşen ikon bulunamadı." })); return; }
    for (const name of list) {
      const isNeb = name.startsWith("nebula_");
      const label = name.replace(/^nebula_|^ph_|\.(jpg|png|svg)$/g, "");
      const b = el("button", { type: "button", title: label, className: isNeb ? "nebula-opt" : "" },
        name.startsWith("ph_") ? maskEl(name) : el("img", { src: iconUrl(name), alt: label, loading: "lazy" }));
      b.addEventListener("click", () => { $("iconDlg").close(); iconCallback?.(name); });
      box.append(b);
    }
  }

  async function pickIcon(onPick, onlyBuiltin = false) {
    iconCallback = onPick; iconOnlyBuiltin = onlyBuiltin;
    iconCat = onlyBuiltin ? "svg" : "nebula";
    $("iconSearch").value = "";
    $("iconList").textContent = "Yükleniyor…";
    $("iconDlg").showModal();
    try {
      const { icons } = await api("GET", "/api/admin/icons");
      cachedIcons = icons;
      renderIconPicker();
      $("iconSearch").focus();
    } catch (e) { $("iconList").textContent = e.message; }
  }
  $("iconSearch").addEventListener("input", renderIconPicker);
  $("iconClear").addEventListener("click", () => { $("iconDlg").close(); iconCallback?.(""); });
  $("iconUploadBtn").addEventListener("click", () => $("iconUpload").click());
  $("iconUpload").addEventListener("change", async (e) => {
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    if (file.size > 1_000_000) { status("Resim 1 MB'tan küçük olmalı", "err"); return; }
    try {
      const data = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result).split(",")[1]); r.onerror = rej; r.readAsDataURL(file); });
      const { icon } = await api("POST", "/api/admin/icons", { name: file.name, data });
      $("iconDlg").close(); iconCallback?.(icon); status("Resim yüklendi", "ok");
    } catch (err) { status(err.message || "Resim yüklenemedi", "err"); }
  });

  // ------------------------------------------------------------ wiring
  function renderAll() { renderHeader(); renderPages(); renderSettings(); renderGrid(); renderEditor(); }
  document.querySelectorAll("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
  $("save").addEventListener("click", save);
  document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); } });
  window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
  setInterval(() => api("GET", "/api/admin/config").then((c) => showClients(c.clients)).catch(() => { $("conn").textContent = "Sunucuya ulaşılamıyor"; $("conn").classList.remove("live"); }), 4000);
  load().catch((e) => status(e.message, "err"));
})();
