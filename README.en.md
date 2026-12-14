# Basalt Launcher

[![version](https://img.shields.io/badge/version-0.3.0-blue)](https://github.com/Hjialiang/basalt-launcher/releases)
[English](README.en.md) · [简体中文](README.md)

A local GUI launcher for the [Basalt](https://github.com/jesdga95/basalt) inference engine: manage model packs, tune launch parameters, watch hardware and engine metrics, and expose it on your LAN when you want to.

It ships no chat product — point your own agent or client at `http://127.0.0.1:8080/v1` instead.

The launcher is a small local HTTP server written with the Python standard library only, opened in a WebView2 window (no browser extensions, no first-run/import prompts, no separate Edge profile). If the WebView2 runtime is missing it falls back to an Edge app window, then the default browser.

> The window mode can be changed under Settings → Window: built-in WebView2, Edge app window, default browser tab, or do not open.

## Install (release build)

Latest: **v0.3.0** — [download](https://github.com/Hjialiang/basalt-launcher/releases/latest) · [release notes](https://github.com/Hjialiang/basalt-launcher/releases)

1. Download `BasaltLauncher-v0.3.0-windows-x64.zip`
2. Extract it to a writable folder (avoid `C:\Program Files` unless running as admin)
3. Run `BasaltLauncher\BasaltLauncher.exe`

```
BasaltLauncher\
├─ BasaltLauncher.exe    bundles CPython; no Python install needed
├─ data\                 settings/logs/WebView2 data, created on first run
└─ engines\              engine versions live here (default repository)
```

- The built-in window needs the **WebView2 Runtime** (bundled with Windows 11; installed with Edge on Windows 10). If it is missing, the launcher falls back to an Edge app window, then the default browser
- Only the engine (`basalt.exe serve`) needs Python 3.10+ and its dependencies; Self-check can install/repair them
- The exe is unsigned; choose "Run anyway" if SmartScreen warns

### Highlights in 0.3.0

- **WebView2 window** — no extra Edge, no extensions, no first-run/import prompts; window modes are configurable
- **Engine management** — `engines\` repository, version switch, update checks, mirror downloads, zip install, removal
- **One-click repair** — Python/CUDA fixes with progress; uv-managed Pythons get an isolated `.venv`
- **Auto-save** — every setting is saved as you change it
- **zip releases** — SHA256 checksums and GitHub build provenance

![Overview](docs/overview-en.png)

## Features

- **Overview** — engine and model side by side, decode/prefill speed, draft hit rate, VRAM/RAM, popular `.basalt` packs, engine log
- **Models** — scan `.basalt` packs, import, set current, reveal, remove. Paths only; no downloads
- **Run** — footprint estimate (VRAM/RAM/disk) that recomputes as you edit; every launch parameter; start/stop/restart; API key; live console. **Parameters lock while the model runs**
- **Chat** — a small self-test chat that reports first-token latency, decode/prefill tok/s and draft hit rate per reply
- **Monitor** — CPU / RAM / disk / network / GPU load / GPU memory, **each with its own line chart**, engine metrics, and an **expert map**: one cell per expert, blue = VRAM, grey = RAM, amber = SSD; bright cells were used in the last second
- **Settings** — self-check (engine dir, auto-detected Python, model dirs, GPU/CUDA/port/autostart/LAN/API reachability), autostart, close behaviour, **appearance (light/dark/system)**, **language**, **login**, model-source, LAN access

## Languages

Simplified Chinese (source), Traditional Chinese, English and Japanese. Switch under **Settings → Appearance → Language**; the choice is saved and can follow the OS locale.

![日本語](docs/overview-ja.png)

Both can also be switched from the compact pickers at the bottom of the sidebar:

![Sidebar quick settings](docs/sidebar-quick-en.png)

Mechanically: Chinese is the source copy and the other locales are `"Chinese source" → "translation"` dictionaries in `web/i18n/<locale>.json`. Text nodes and `placeholder`/`title`/`aria-label` are rewritten in place, and a `MutationObserver` keeps translating anything rendered later (polling, toasts, dialogs). `{name}` / `${x}` templates cover sentences assembled by the backend.

## Requirements

- Windows 10/11 (named mutex, HKCU autostart, netsh firewall rules, WebView2 runtime; ships with Edge)
- **No Python is needed to run the release**: the exe embeds CPython
- **The engine needs Python 3.10+** (3.12 recommended) with:
  ```powershell
  python -m pip install numpy jinja2 pyyaml regex tqdm pillow pypdf psutil
  ```
  `basalt.exe serve` is a separate process; Self-check reports missing packages and can install them.
- The Basalt engine (`basalt.exe`); verified with 0.7.1 and 0.7.3, plus a `.basalt` model pack
- An NVIDIA Blackwell GPU — that is Basalt's requirement, not the launcher's

## Running from source (development)

Most users should use the release zip above.

1. Unpack Basalt somewhere, e.g. `D:\AI\basalt-v0.7.3-windows-x64`, or point Settings → Engine directory at it.
2. Keep `.basalt` packs anywhere and import them under Models.
3. Run:

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1            # with console
powershell -ExecutionPolicy Bypass -File .\run.ps1 -NoWindow  # server only, open in your browser
```

or `python -m launcher.main`, or double-click `start.bat`.

| Script | Purpose |
| --- | --- |
| `start.bat` | double-click start, no console (pythonw) |
| `run.ps1` | foreground start with console; `-NoWindow` starts the server only |
| `allow-firewall.ps1` | run once as admin to allow inbound TCP 8799 (needed for LAN access) |

5. Check paths under **Settings → Self-check**, pick a model and parameters under **Run**, then **Save & start**.

`data\` is created on first run and holds settings, logs and run configs. **It contains the access code, the API key and session state — it is gitignored; never commit it.**

## Security model

Two independent gates:

1. **Access code = a path prefix.** The LAN URL is `http://<host>:8799/<code>/`. Requests without that prefix get a plain 404 — no redirect, no hint. It exists to defeat port scanners, **not** as a password.
2. **Single-user login.** After reaching `/<code>/` you need a username and password. Local requests (`127.0.0.1`) skip login.

Also: passwords are stored as PBKDF2-HMAC-SHA256 (200k rounds, random salt) and never returned; sessions are `HttpOnly`, `SameSite=Lax` cookies scoped to the code prefix, kept in memory only; repeated failures lock the client IP (5 tries / 30 minutes by default, both configurable, with a one-click unlock); remote access is refused until a password is set.

## Interface

![Run](docs/run-en.png)

![Monitor](docs/monitor-en.png)

![Models](docs/models-en.png)

![Settings · self-check](docs/settings-check-en.png)

Dark theme and narrow window:

![Dark](docs/overview-dark-en.png)

![Narrow window](docs/responsive-en.png)

## Packaging (zip release)

Ship it without asking users to install Python:

```powershell
python -m pip install pyinstaller pywebview
powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Package
# -> dist\BasaltLauncher-v<version>-windows-x64.zip (~13.8 MB, includes the WebView2 bridge)
```

Publish to the workspace (exe only, no sources):

```powershell
powershell -ExecutionPolicy Bypass -File tools\deploy.ps1 -Exe
```

Notes:

- The launcher itself has **no runtime dependency**: the exe embeds CPython
- The **engine still needs Python** with `numpy / jinja2 / pyyaml / regex / tqdm / pillow / pypdf / psutil`, because `basalt.exe serve` is a separate process. Settings → self-check → **Engine deps · Python** lists what is missing and how to install it
- The exe is unsigned, so SmartScreen may show "unknown publisher" on first run

## Verifying downloads (the app is not code-signed)

Releases are **unsigned**, self-contained single-file exes shipped inside a zip. SmartScreen shows "unknown publisher" for any new file with no download reputation — choose "Run anyway"; it is not an error caused by the missing signature.

To check that a download is intact and built from this repository:

**1. Compare SHA256**

```powershell
Get-FileHash .\BasaltLauncher-v<version>-windows-x64.zip -Algorithm SHA256
```

It must match the `SHA256SUMS.txt` attached to the release.

**2. Verify build provenance**

```bash
gh attestation verify BasaltLauncher-v<version>-windows-x64.zip --repo Hjialiang/basalt-launcher
```

**3. Build it yourself** (strongest)

```powershell
python -m pip install pyinstaller pywebview
powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Package
powershell -ExecutionPolicy Bypass -File tools\checksums.ps1
```

Releases are produced by `.github/workflows/release.yml`: pushing a `v*` tag builds on a clean Windows runner, writes `SHA256SUMS.txt`, attaches a build-provenance attestation and publishes the release. Local builds never enter the repo (`dist/` is ignored).

> The maintainer can additionally sign `SHA256SUMS.txt` with GPG or minisign (the checksum script prints the exact command) and publish the public key in this README, so that the hash itself cannot be swapped. Not done yet.
>
> To publish on winget: `packaging/winget/Hjialiang.BasaltLauncher.yaml` is the manifest template — fill in version, URL and SHA256, then submit to `microsoft/winget-pkgs`.

## Repository vs workspace

Source and the running copy live in separate folders:

| Path | Role | Contents |
| --- | --- | --- |
| `C:\AI-Models\git\basalt-launcher` | **repo** (git) | sources, docs, screenshots, dev tools; commit here only |
| `C:\AI-Models\BasaltLauncher` | **workspace** (deploy + run) | `BasaltLauncher.exe` or a copy of the sources + `data\` (settings, logs, run configs, WebView2 data; `edge-profile` only if Edge fallback is used) + README in both languages + shortcuts; no `.git` |

Deploy after changing code:

```powershell
powershell -ExecutionPolicy Bypass -File tools\deploy.ps1
# or another target
powershell -ExecutionPolicy Bypass -File tools\deploy.ps1 -Target D:\Basalt\launcher
```

It copies source files only (`app.py`, `launcher/`, `web/`, scripts and docs) and never touches `data\` or `*.lnk`. Repo-only folders such as `docs/` or `tools/` are removed from the workspace if present, and the script refuses to deploy into a git repository.

## Project layout

```
app.py                 entry point
launcher/              api, auth, engine, engines, window, fixers, models, planner, telemetry, probe, settings, hub, net, pyenv
web/                   index.html, app.js, style.css, login.*, i18n.js, i18n/*.json, icons
tools/                 build.ps1, package.ps1, deploy.ps1, regression.py, extract_i18n.py, make_icon.py
docs/                  screenshots
```

## Development

- New UI text goes in as Chinese in `index.html` / `app.js`; run `python tools/extract_i18n.py` to refresh the list, then add entries to `web/i18n/*.json`.
- Adding a locale: copy `en.json`, translate, then extend `LOCALES` in `web/i18n.js` and the dropdown in Settings.
- Regression: `python tools/regression.py` (launcher running, engine available) — 49 checks across API, settings, the four locales, engine start/stop, chat stats, LAN 404/401/login/logout and lockout handling (49 checks).
- Icons: `python tools/make_icon.py`.

## Privacy

No models, runtimes, logs or secrets are committed. Screenshots use a demo access code and demo API key, both revoked before publishing. The launcher binds `127.0.0.1` unless you explicitly enable LAN access.

## License

[Apache-2.0](LICENSE). The Basalt engine, model packs, and the column geometry of the logo belong to their respective authors.
