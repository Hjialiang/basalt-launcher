# Basalt Launcher

[English](README.en.md) · [简体中文](README.md)

A local GUI launcher for the [Basalt](https://github.com/jesdga95/basalt) inference engine: manage model packs, tune launch parameters, watch hardware and engine metrics, and expose it on your LAN when you want to.

It ships no chat product — point your own agent or client at `http://127.0.0.1:8080/v1` instead.

The launcher is a small local HTTP server written with the Python standard library only, opened in a WebView2 window (no browser extensions, no first-run/import prompts, no separate Edge profile). If the WebView2 runtime is missing it falls back to an Edge app window, then the default browser.

> The window mode can be changed under Settings → Window: built-in WebView2, Edge app window, default browser tab, or do not open.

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
- Python 3.10+ installed system-wide (no bundled runtime). The engine's libraries must be
  installed into that same Python:
  ```powershell
  python -m pip install numpy jinja2 pyyaml regex tqdm pillow pypdf psutil
  ```
  The launcher itself only uses the standard library; those packages are for `basalt.exe serve`, and
  Self-check reports whether they are present.
- The Basalt engine (`basalt.exe`); verified with 0.7.1 and 0.7.3, plus a `.basalt` model pack
- An NVIDIA Blackwell GPU — that is Basalt's requirement, not the launcher's

## Quick start

1. Unpack Basalt somewhere, e.g. `D:\AI\basalt-v0.7.1-windows-x64`.
2. Put the launcher next to it (or inside it). It looks for `bin\basalt.exe` under `<launcher>\engine`, `<launcher>\basalt*`, then `<parent>\basalt*`.
3. Drop a `.basalt` pack into `<launcher>\models`, `<parent>\basalt_model`, `<parent>\models` or `<parent>\image`, or import it later.
4. Run:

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

## Packaging (single-file exe)

Ship it without asking users to install Python:

```powershell
python -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File tools\build.ps1
# -> dist\BasaltLauncher.exe (~9 MB, bundles the CPython runtime and web/ assets)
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

Releases are **unsigned**, self-contained single-file exes. SmartScreen shows "unknown publisher" for any new file with no download reputation — choose "Run anyway"; it is not an error caused by the missing signature.

To check that a download is intact and built from this repository:

**1. Compare SHA256**

```powershell
Get-FileHash .\BasaltLauncher.exe -Algorithm SHA256
```

It must match the `SHA256SUMS.txt` attached to the release.

**2. Verify build provenance**

```bash
gh attestation verify BasaltLauncher.exe --repo Hjialiang/basalt-launcher
```

**3. Build it yourself** (strongest)

```powershell
python -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File tools\build.ps1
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
| `C:\AI-Models\basalt-launcher` | **workspace** (deploy + run) | `BasaltLauncher.exe` or a copy of the sources + `data\` (settings, logs, run configs, Edge profile) + README in both languages + shortcuts; no `.git` |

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
launcher/              api, auth, engine, models, planner, telemetry, probe, settings, hub, net, pyenv
web/                   index.html, app.js, style.css, login.*, i18n.js, i18n/*.json, icons
tools/                 regression.py, extract_i18n.py, make_icon.py
docs/                  screenshots
```

## Development

- New UI text goes in as Chinese in `index.html` / `app.js`; run `python tools/extract_i18n.py` to refresh the list, then add entries to `web/i18n/*.json`.
- Adding a locale: copy `en.json`, translate, then extend `LOCALES` in `web/i18n.js` and the dropdown in Settings.
- Regression: `python tools/regression.py` (launcher running, engine available) — 43 checks across API, settings, the four locales, engine start/stop, chat stats, LAN 404/401/login/logout and lockout handling.
- Icons: `python tools/make_icon.py`.

## Privacy

No models, runtimes, logs or secrets are committed. Screenshots use a demo access code and demo API key, both revoked before publishing. The launcher binds `127.0.0.1` unless you explicitly enable LAN access.

## License

[Apache-2.0](LICENSE). The Basalt engine, model packs, and the column geometry of the logo belong to their respective authors.
