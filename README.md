<img src=".github/readme-cover.svg" width="100%" alt="SkyDesk — A desktop agent in one bar." />

[Visual tour](#tour)　·　[Screen privacy](#guide-1)　·　[Usage](#guide-2)　·　[Tests](#guide-3)

# SkyDesk

SkyDesk puts a floating GTK4 bar on Omarchy and Hyprland. Use `skydesk toggle` to show it, `skydesk stop` to interrupt a goal and `skydesk history` to review recent runs. Read the screen privacy note first.

> **Screen sharing**  
> The default cloud provider can receive a screenshot and active-window details. Close sensitive windows before starting a goal.

<sub>I built this project with substantial help from AI tools, from early design through code and revisions.</sub>

---

<a name="tour"></a>

## The floating bar and provider panel

<a href=".github/walkthrough.jpg"><img src=".github/walkthrough.jpg" width="100%" alt="Compact SkyDesk goal bar above the provider and model settings." /></a>

<sub>UI illustration based on the GTK controls in [ui.py](skydesk/ui.py). No desktop session or credentials are shown.</sub>

1. Run `skydesk toggle` to open the bar.
2. Choose **Providers** and check the endpoint, model and screen-sharing implications.
3. Enter a goal and monitor **Activity**. Use `skydesk stop` to interrupt a run.

## Features
- **Floating Top Bar Only** (`GTK4` + `gtk4-layer-shell`, Wayland `OVERLAY` layer)
- **Zero-400 NVIDIA NIM Client**: compact JPEG screen capture (`<=1280px`), latest-screenshot-only history, flat tool schema, and automatic fallback to JSON-in-content mode if a model rejects `tools`
- **40 RPM Sliding-Window Rate Limiter**: enforces `rpm_limit` (default `40`) with minimum spacing (`1.5s`), live counter, `429` backoff, and instant cancel
- **Ask-first by default** with an optional hands-free toggle and instant `Esc` / `SUPER + ALT + ESCAPE` kill switch
- **Any free NIM model**: live `/v1/models` refresh + manual model ID entry
- **Secure key storage**: GNOME Keyring via `secret-tool` (never written to plaintext config)

<a name="guide-1"></a>

## Screen privacy

Each model step sends a compressed screenshot (up to 1280 px) and active-window details to the configured provider. The default NVIDIA NIM provider is cloud-hosted; use a trusted local provider before running goals on sensitive screens.

<a name="guide-2"></a>

## Usage
```bash
skydesk toggle        # Toggle floating top bar (Super+Alt+O)
skydesk stop          # Stop current task immediately (Super+Alt+Escape)
skydesk run "..."     # Run a goal directly from CLI
skydesk history       # Show recent runs from local history (newest first)
```

<a name="guide-3"></a>

## Tests
```bash
python3 -m unittest discover -s tests -v
```

---

## 🆓 Free alternative to paid tools

SkyDesk is free to use with free NVIDIA NIM models. It replaces paid desktop AI-operator subscriptions with a local Linux top bar:

| Paid tool | What people pay for | Free alternative in SkyDesk |
| :--- | :--- | :--- |
| **ChatGPT Pro / Operator** | Subscription for a computer-use desktop agent | Free floating top bar that runs goals on Omarchy/Hyprland with any free NIM model |
| **Claude Max / Computer Use** | Paid subscription for desktop automation | Free ask-first agent with instant stop and local run history |
| **Microsoft Copilot Pro** | Paid AI assistant subscription | Free Wayland-native operator with keyring-secured API keys |
| **Google Gemini AI Pro** | Paid AI plan with agent features | Free model picker, rate limiter and zero-400 NIM client |
| **Paid desktop automation suites** | Licenses for GUI automation tools | Free CLI commands (`toggle`, `run`, `stop`, `history`) and no subscription |
