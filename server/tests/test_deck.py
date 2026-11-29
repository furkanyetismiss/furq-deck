"""Tests for config v2, defaults, media selection and the app's security boundaries."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from deck import app as app_module
from deck import defaults
from deck.config import (ConfigError, DeckConfig, migrate, validate_pages, validate_settings,
                         validate_theme, validate_tile)

LOCAL = ("127.0.0.1", 50000)
LAN = ("192.168.1.50", 50000)
ADMIN = {"X-PCDeck-Admin": "1"}

PAGES = [
    {"id": "ana", "name": "Ana", "tiles": [
        {"id": "cs2", "kind": "launch", "label": "CS2", "icon": "steam_730.jpg", "target": "steam://rungameid/730"},
        {"id": "steam", "kind": "launch", "label": "Steam", "icon": "", "target": "steam://open/main"},
    ]},
    {"id": "guc", "name": "Güç", "tiles": [
        {"id": "lock", "kind": "power", "label": "Kilitle", "op": "lock"},
        {"id": "combo", "kind": "macro", "label": "Oyun modu", "steps": [
            {"type": "launch", "target": "discord://"}, {"type": "delay", "ms": 5},
            {"type": "hotkey", "keys": ["ctrl", "shift", "f9"]}]},
    ]},
]


# ------------------------------------------------------------------ config: tiles
def test_launch_tile_is_normalized():
    tile = validate_tile({"id": "cs2", "kind": "launch", "label": " CS2 ",
                          "target": "steam://rungameid/730", "color": "#ABCDEF", "extra": 1})
    assert tile == {"id": "cs2", "kind": "launch", "label": "CS2", "icon": "",
                    "color": "#ABCDEF", "target": "steam://rungameid/730"}


@pytest.mark.parametrize("raw", [
    {"id": "Bad Id", "kind": "launch", "label": "x", "target": "a"},
    {"id": "x", "kind": "shell", "label": "x"},
    {"id": "x", "kind": "launch", "label": "x"},
    {"id": "x", "kind": "hotkey", "label": "x", "keys": ["ctrl", "nope"]},
    {"id": "x", "kind": "hotkey", "label": "x", "keys": []},
    {"id": "x", "kind": "media", "label": "x", "op": "rm"},
    {"id": "x", "kind": "power", "label": "x", "op": "format_c"},
    {"id": "x", "kind": "launch", "label": "", "target": "a"},
    {"id": "x", "kind": "macro", "label": "x", "steps": []},
    {"id": "x", "kind": "macro", "label": "x", "steps": [{"type": "shell", "cmd": "rm"}]},
    {"id": "x", "kind": "macro", "label": "x", "steps": [{"type": "delay", "ms": 60_000}]},
])
def test_invalid_tiles_are_rejected(raw):
    with pytest.raises(ConfigError):
        validate_tile(raw)


def test_bad_or_missing_color_follows_theme():
    assert validate_tile({"id": "m", "kind": "mic_toggle", "label": "Mic", "color": "red"})["color"] == ""
    assert validate_tile({"id": "m", "kind": "mic_toggle", "label": "Mic"})["color"] == ""


# ------------------------------------------------------------------ config: pages / theme / settings
def test_tile_ids_unique_across_pages():
    dup = [{"id": "a", "name": "A", "tiles": [{"id": "t", "kind": "mute_toggle", "label": "T"}]},
           {"id": "b", "name": "B", "tiles": [{"id": "t", "kind": "mic_toggle", "label": "T"}]}]
    with pytest.raises(ConfigError):
        validate_pages(dup)


def test_pages_must_not_be_empty():
    with pytest.raises(ConfigError):
        validate_pages([])


def test_theme_and_settings_defaults_and_bounds():
    assert validate_theme({"accent": "nope", "mode": "neon", "preset": "bogus"}) == {
        "accent": "#40e0d0", "mode": "auto", "preset": "nebula"}
    assert validate_theme({"accent": "#123456", "mode": "dark", "preset": "nord"}) == {
        "accent": "#123456", "mode": "dark", "preset": "nord"}
    with pytest.raises(ConfigError):
        validate_settings({"idle_minutes": 500})


def test_v1_config_is_migrated_to_single_page(tmp_path: Path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"token": "123456", "tiles": [{"id": "m", "kind": "mute_toggle", "label": "M"}]}),
                    encoding="utf-8")
    cfg = DeckConfig.load(path)
    assert cfg.token == "123456"
    assert [p["id"] for p in cfg.pages] == ["ana"]
    assert cfg.find_tile("m")["kind"] == "mute_toggle"
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 2
    assert migrate({"version": 2, "pages": []}) == {"version": 2, "pages": []}


def test_replace_layout_is_atomic(tmp_path: Path):
    cfg = DeckConfig.load(tmp_path / "c.json", default_pages=PAGES)
    before = (cfg.pages, cfg.theme)
    with pytest.raises(ConfigError):
        cfg.replace_layout({"pages": [{"id": "x", "name": "X", "tiles": [{"id": "y", "kind": "bogus", "label": "y"}]}],
                            "theme": {"accent": "#000000"}})
    assert (cfg.pages, cfg.theme) == before


# ------------------------------------------------------------------ defaults
def test_defaults_only_include_installed_apps_and_games():
    installed = [{"name": "Spotify", "target": r"shell:AppsFolder\SpotifyAB.SpotifyMusic_x!Spotify"},
                 {"name": "Obsidian", "target": r"shell:AppsFolder\md.obsidian"},
                 {"name": "Not Defteri", "target": r"shell:AppsFolder\notepad"}]
    games = [{"source": "steam", "id": "730", "name": "Counter-Strike 2", "target": "steam://rungameid/730",
              "icon": "steam_730.jpg"},
             {"source": "epic", "id": "Fortnite", "name": "Fortnite", "icon": "",
              "target": "com.epicgames.launcher://apps/a%3Ab%3AFortnite?action=launch&silent=true"}]
    pages = validate_pages(defaults.build_default_pages(installed, games))
    by_id = {p["id"]: {t["id"] for t in p["tiles"]} for p in pages}
    assert [p["id"] for p in pages] == ["ana", "kontrol", "oyunlar", "kodlama", "guc"]
    assert {"spotify", "youtube"} <= by_id["ana"]
    assert "netflix" not in by_id["ana"]
    assert "obs" not in by_id["ana"]  # "Obsidian" must not be mistaken for OBS
    assert by_id["oyunlar"] - {"live-cpu", "live-gpu"} == {"steam-730", "epic-fortnite"}  # games only here
    assert by_id["kodlama"] == {"windows", "alt-tab"}  # no coding apps installed


def test_epic_manifest_is_parsed(tmp_path, monkeypatch):
    from deck import games
    (tmp_path / "x.item").write_text(json.dumps({
        "DisplayName": "Rocket League", "AppName": "Sugar", "CatalogNamespace": "ns", "CatalogItemId": "cat",
        "InstallLocation": str(tmp_path), "LaunchExecutable": "rl.exe"}), encoding="utf-8")
    monkeypatch.setattr(games, "EPIC_MANIFESTS", tmp_path)
    [g] = games.epic_games()
    assert g["name"] == "Rocket League"
    assert g["target"] == "com.epicgames.launcher://apps/ns%3Acat%3ASugar?action=launch&silent=true"


# ------------------------------------------------------------------ app fixture
@pytest.fixture()
def app(tmp_path, monkeypatch):
    calls: list = []
    monkeypatch.setattr(app_module.actions, "audio_state",
                        lambda: {"volume": 50, "muted": False, "mic_muted": False, "apps": [], "outputs": [], "inputs": []})
    monkeypatch.setattr(app_module.system, "perf", lambda: {"cpu": 1})
    monkeypatch.setattr(app_module.actions, "launch", lambda target: calls.append(("launch", target)))
    monkeypatch.setattr(app_module.actions, "send_keys", lambda keys: calls.append(("keys", tuple(keys))))
    monkeypatch.setattr(app_module.actions, "mouse_move", lambda dx, dy: calls.append(("move", dx, dy)))
    monkeypatch.setattr(app_module.actions, "power", lambda op: calls.append(("power", op)))
    monkeypatch.setattr(app_module, "_icon_for", lambda tile: None)
    monkeypatch.setattr(app_module.paths, "USER_ICONS", tmp_path / "icons")

    async def no_media(self):
        return None

    async def no_discovery(_info):
        return None
    monkeypatch.setattr(app_module.NowPlaying, "snapshot", no_media)
    monkeypatch.setattr(app_module, "start_discovery", no_discovery)
    monkeypatch.setattr(defaults, "detect_default_pages", lambda: PAGES)
    application = app_module.create_app(tmp_path / "config.json", 8765)
    application.calls = calls
    return application


def _ws(c: TestClient, app):
    return c.websocket_connect(f"/ws?token={app.state.hub.cfg.token}")


# ------------------------------------------------------------------ admin security
def test_admin_works_locally_with_header(app):
    res = TestClient(app, client=LOCAL).get("/api/admin/config", headers=ADMIN)
    assert res.status_code == 200
    assert res.json()["token"] == app.state.hub.cfg.token
    assert [p["id"] for p in res.json()["pages"]] == ["ana", "guc"]


def test_admin_blocked_for_lan_clients(app):
    lan = TestClient(app, client=LAN)
    assert lan.get("/api/admin/config", headers=ADMIN).status_code == 403
    assert lan.put("/api/admin/layout", json={}, headers=ADMIN).status_code == 403
    assert lan.post("/api/admin/test/cs2", headers=ADMIN).status_code == 403
    assert lan.get("/admin").status_code == 403
    assert app.calls == []


def test_admin_requires_header_and_same_origin(app):
    local = TestClient(app, client=LOCAL)
    assert local.post("/api/admin/test/cs2").status_code == 403  # no header → CSRF-proof
    evil = {**ADMIN, "Origin": "https://evil.example"}
    assert local.post("/api/admin/test/cs2", headers=evil).status_code == 403
    assert app.calls == []
    own = {**ADMIN, "Origin": "http://127.0.0.1:8765"}
    assert local.post("/api/admin/test/cs2", headers=own).status_code == 200
    assert app.calls == [("launch", "steam://rungameid/730")]


def test_admin_rejects_invalid_layout(app):
    bad = {"pages": [{"id": "x", "name": "X", "tiles": [{"id": "y", "kind": "shell", "label": "y"}]}]}
    assert TestClient(app, client=LOCAL).put("/api/admin/layout", json=bad, headers=ADMIN).status_code == 400


def test_icon_upload_validates_type_and_size(app):
    local = TestClient(app, client=LOCAL)
    ok = local.post("/api/admin/icons", headers=ADMIN,
                    json={"name": "a.png", "data": base64.b64encode(b"\x89PNG....").decode()})
    assert ok.status_code == 200 and ok.json()["icon"].startswith("user_")
    assert local.post("/api/admin/icons", headers=ADMIN, json={"name": "a.exe", "data": "AA=="}).status_code == 400
    big = base64.b64encode(b"x" * 1_000_001).decode()
    assert local.post("/api/admin/icons", headers=ADMIN, json={"name": "a.png", "data": big}).status_code == 400


def test_icon_route_blocks_traversal(app):
    c = TestClient(app, client=LAN)
    assert c.get("/icons/..%5Cconfig.json").status_code == 404
    assert c.get("/icons/config.json").status_code == 404
    assert c.get("/icons/ph_power.svg").status_code == 200
    assert c.get("/icons/nebula_app-discord.jpg").status_code == 200


def test_phone_page_is_public(app):
    assert TestClient(app, client=LAN).get("/").status_code == 200


# ------------------------------------------------------------------ websocket
def test_ws_rejects_wrong_token(app):
    with TestClient(app, client=LAN) as c:
        with pytest.raises(WebSocketDisconnect) as exc:
            with c.websocket_connect("/ws?token=000000") as ws:
                ws.receive_text()
    assert exc.value.code == 4001


def test_ws_sends_layout_with_pages_and_theme(app):
    with TestClient(app, client=LAN) as c, _ws(c, app) as ws:
        layout = json.loads(ws.receive_text())
        assert layout["type"] == "layout" and layout["theme"]["accent"] == "#40e0d0"
        assert "token" not in layout


def test_ws_press_runs_only_configured_tiles(app):
    with TestClient(app, client=LAN) as c, _ws(c, app) as ws:
        ws.receive_text(); ws.receive_text()
        ws.send_text(json.dumps({"cmd": "press", "id": "cs2"}))
        assert json.loads(ws.receive_text())["type"] == "ack"
        ws.send_text(json.dumps({"cmd": "press", "id": "not-a-tile"}))
        assert json.loads(ws.receive_text())["type"] == "error"
        ws.send_text(json.dumps({"cmd": "exec", "target": "calc.exe"}))
        assert json.loads(ws.receive_text())["type"] == "error"
    assert app.calls == [("launch", "steam://rungameid/730")]


def test_ws_macro_power_and_mouse(app):
    with TestClient(app, client=LAN) as c, _ws(c, app) as ws:
        ws.receive_text(); ws.receive_text()
        ws.send_text(json.dumps({"cmd": "press", "id": "combo"}))
        assert json.loads(ws.receive_text())["type"] == "ack"
        ws.send_text(json.dumps({"cmd": "press", "id": "lock"}))
        assert json.loads(ws.receive_text())["type"] == "ack"
        ws.send_text(json.dumps({"cmd": "mouse_move", "dx": 5, "dy": -3}))  # no ack for mouse
        ws.send_text(json.dumps({"cmd": "mouse_button", "button": "evil"}))
        assert json.loads(ws.receive_text())["type"] == "error"
    assert app.calls == [("launch", "discord://"), ("keys", ("ctrl", "shift", "f9")),
                         ("power", "lock"), ("move", 5.0, -3.0)]


def test_ws_locks_out_after_repeated_bad_codes(app):
    with TestClient(app, client=LAN) as c:
        for _ in range(app_module.FAIL_LIMIT):
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect("/ws?token=111111") as ws:
                    ws.receive_text()
        with pytest.raises(WebSocketDisconnect) as exc:
            with _ws(c, app) as ws:
                ws.receive_text()
    assert exc.value.code == 4029


# ------------------------------------------------------------------ media selection
class _FakeSession:
    def __init__(self, app_id: str, playing: bool):
        self.source_app_user_model_id = app_id
        self._playing = playing

    def get_playback_info(self):
        from deck.media import Status
        status = Status.PLAYING if self._playing else Status.PAUSED
        return type("Info", (), {"playback_status": status})()


def test_playing_session_beats_paused_spotify():
    from deck.media import pick_session
    spotify, youtube = _FakeSession("Spotify.exe", False), _FakeSession("brave.exe", True)
    assert pick_session([spotify, youtube], current=spotify, pinned=None) is youtube


def test_pinned_session_wins_even_when_paused():
    from deck.media import pick_session
    spotify, youtube = _FakeSession("Spotify.exe", False), _FakeSession("brave.exe", True)
    assert pick_session([spotify, youtube], current=youtube, pinned="Spotify.exe") is spotify


def test_falls_back_to_current_when_nothing_plays():
    from deck.media import pick_session
    a, b = _FakeSession("a", False), _FakeSession("b", False)
    assert pick_session([a, b], current=b, pinned=None) is b
    assert pick_session([], current=None, pinned=None) is None


def test_icon_source_for_targets():
    from deck.icons import icon_source_for
    assert icon_source_for(r"shell:AppsFolder\X!App") == r"shell:AppsFolder\X!App"
    assert icon_source_for(r"C:\Games\x.exe") == r"C:\Games\x.exe"
    assert icon_source_for("https://www.youtube.com") is None


# ------------------------------------------------------------------ slider / live / folder / auto page
@pytest.mark.parametrize("target", ["master", "mic", "app:Discord", "brightness:1"])
def test_slider_targets_accepted(target):
    assert validate_tile({"id": "s", "kind": "slider", "label": "S", "target": target})["target"] == target


@pytest.mark.parametrize("target", ["", "app:", "brightness:x", "rm -rf", "app:a:b"])
def test_slider_bad_targets_rejected(target):
    with pytest.raises(ConfigError):
        validate_tile({"id": "s", "kind": "slider", "label": "S", "target": target})


def test_live_source_validated():
    assert validate_tile({"id": "l", "kind": "live", "label": "CPU", "source": "cpu"})["source"] == "cpu"
    with pytest.raises(ConfigError):
        validate_tile({"id": "l", "kind": "live", "label": "X", "source": "passwords"})


def test_folder_rules():
    inner = {"id": "a", "kind": "mute_toggle", "label": "A"}
    folder = validate_tile({"id": "f", "kind": "folder", "label": "F", "tiles": [inner]})
    assert folder["tiles"][0]["id"] == "a"
    with pytest.raises(ConfigError):  # no nesting
        validate_tile({"id": "f", "kind": "folder", "label": "F", "tiles": [{**folder, "id": "g"}]})
    with pytest.raises(ConfigError):  # ids unique across folder contents too
        validate_pages([{"id": "p", "name": "P", "tiles": [folder, {**inner}]}])


def test_folder_tiles_are_pressable(tmp_path: Path):
    pages = [{"id": "p", "name": "P", "tiles": [
        {"id": "f", "kind": "folder", "label": "F", "tiles": [{"id": "inner", "kind": "mute_toggle", "label": "I"}]}]}]
    cfg = DeckConfig.load(tmp_path / "c.json", default_pages=pages)
    assert cfg.find_tile("inner")["kind"] == "mute_toggle"


def test_auto_page_matching():
    from deck.windows import match_auto_page
    pages = [{"id": "kod", "auto": ["Code.exe", "WindowsTerminal"]}, {"id": "oyun", "auto": ["@games"]}]
    assert match_auto_page(r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe", pages) == "kod"
    assert match_auto_page(r"C:\Program Files\WindowsApps\Term\WindowsTerminal.exe", pages) == "kod"
    assert match_auto_page(r"D:\SteamLibrary\steamapps\common\Counter-Strike Global Offensive\cs2.exe", pages) == "oyun"
    assert match_auto_page(r"C:\Windows\notepad.exe", pages) is None
    assert match_auto_page("", pages) is None


def test_new_tile_kinds_validated():
    ot = validate_tile({"id": "out", "kind": "output_toggle", "label": "Ses Geçiş", "devices": ["Kulaklık", "Hoparlör"]})
    assert ot["devices"] == ["Kulaklık", "Hoparlör"]
    tm = validate_tile({"id": "pom", "kind": "timer", "label": "Pomodoro", "seconds": 1500})
    assert tm["seconds"] == 1500
    assert validate_tile({"id": "sw", "kind": "timer", "label": "Kronometre", "seconds": 0})["seconds"] == 0
    wo = validate_tile({"id": "pin", "kind": "window_op", "label": "Sabitle", "op": "always_on_top"})
    assert wo["op"] == "always_on_top"
    with pytest.raises(ConfigError):
        validate_tile({"id": "badt", "kind": "timer", "label": "X", "seconds": -5})
    with pytest.raises(ConfigError):
        validate_tile({"id": "badw", "kind": "window_op", "label": "X", "op": "destroy"})
    with pytest.raises(ConfigError):
        validate_tile({"id": "bado", "kind": "output_toggle", "label": "X", "devices": ["a", "b", "c"]})


def test_nebula_jpg_falls_back_to_transparent_png():
    from deck import paths
    found = paths.find_icon("nebula_app-windows.jpg")
    assert found is not None
    assert found.name == "nebula_app-windows.png"
    assert found.suffix == ".png"


def test_ws_set_theme_updates_layout(app):
    with TestClient(app, client=LAN) as c, _ws(c, app) as ws:
        ws.receive_text()  # layout
        ws.receive_text()  # state
        ws.send_text(json.dumps({"cmd": "set_theme", "preset": "nord"}))
        updated = json.loads(ws.receive_text())
        assert updated["type"] == "layout"
        assert updated["theme"]["preset"] == "nord"
        assert app.state.hub.cfg.theme["preset"] == "nord"


def test_ws_ping_returns_pong_and_screensaver_upload(app):
    local = TestClient(app, client=LOCAL)
    up = local.post("/api/admin/screensaver", headers={**ADMIN, "X-Filename": "loop.mp4"}, content=b"\x00\x00\x00\x18ftypmp42")
    assert up.status_code == 200
    name = up.json()["screensaver"]
    assert name.startswith("screensaver_") and name.endswith(".mp4")
    got = TestClient(app, client=LAN).get(f"/media/screensaver/{name}")
    assert got.status_code == 200 and got.headers["content-type"] == "video/mp4"
    with TestClient(app, client=LAN) as c, _ws(c, app) as ws:
        layout = json.loads(ws.receive_text())
        assert layout["settings"]["screensaver"] == name
        ws.receive_text()  # state
        ws.send_text(json.dumps({"cmd": "ping"}))
        assert json.loads(ws.receive_text()) == {"type": "pong"}
    assert local.delete("/api/admin/screensaver", headers=ADMIN).status_code == 200
    assert app.state.hub.cfg.settings["screensaver"] == ""


def test_launch_tries_startfile_first_and_never_hijacks_generic_or_uwp(monkeypatch):
    from types import SimpleNamespace
    import psutil
    from deck import actions

    calls = []
    monkeypatch.setattr(actions.os, "startfile", lambda t: calls.append(t))
    # Even when matching processes exist, shell:AppsFolder MUST go to os.startfile first
    fake_procs = [
        SimpleNamespace(info={"name": "LockApp.exe", "exe": r"C:\Windows\SystemApps\LockApp\LockApp.exe"}),
        SimpleNamespace(info={"name": "SearchIndexer.exe", "exe": r"C:\Windows\System32\SearchIndexer.exe"}),
        SimpleNamespace(info={"name": "chrome-native-host.exe", "exe": r"C:\Users\u\Claude\chrome-native-host.exe"}),
        SimpleNamespace(info={"name": "Spotify.exe", "exe": r"C:\Program Files\WindowsApps\Spotify\Spotify.exe"}),
        SimpleNamespace(info={"name": "Discord.exe", "exe": r"C:\Users\u\Discord\app-1.0\Discord.exe"}),
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: fake_procs)

    for target in (
        r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
        r"shell:AppsFolder\Chrome",
        r"shell:AppsFolder\SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
        r"shell:AppsFolder\com.squirrel.Discord.Discord",
        r"shell:AppsFolder\{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}\Steam\Steam.exe",
    ):
        calls.clear()
        actions.launch(target)
        assert calls == [target]

    # When os.startfile fails on broken shortcut, generic/substring/UWP/system procs are NOT launched
    def fail_startfile(t):
        calls.append(t)
        if t.lower().startswith("shell:appsfolder\\"):
            raise OSError("missing shortcut")

    monkeypatch.setattr(actions.os, "startfile", fail_startfile)
    for blocked in (
        r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
        r"shell:AppsFolder\Chrome",
        r"shell:AppsFolder\SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
    ):
        calls.clear()
        with pytest.raises(OSError):
            actions.launch(blocked)
        assert calls == [blocked]

    # Exact non-system match (Discord) works as fallback when shortcut fails
    calls.clear()
    actions.launch(r"shell:AppsFolder\com.squirrel.Discord.Discord")
    assert calls == [
        r"shell:AppsFolder\com.squirrel.Discord.Discord",
        r"C:\Users\u\Discord\app-1.0\Discord.exe",
    ]
