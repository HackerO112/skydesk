# SkyDesk

Minimal, native Linux / Omarchy (Hyprland) floating top-bar desktop operator powered by **NVIDIA NIM** free models (default: `nvidia/nemotron-3.5-super-vl-120b-a12b`).

## Features
- **Floating Top Bar Only** (`GTK4` + `gtk4-layer-shell`, Wayland `OVERLAY` layer, `0%` idle CPU)
- **Zero-400 NVIDIA NIM Client**: compact JPEG screen capture (`<=1280px`), latest-screenshot-only history, flat tool schema, and automatic fallback to JSON-in-content mode if a model rejects `tools`
- **40 RPM Sliding-Window Rate Limiter**: enforces `rpm_limit` (default `40`) with minimum spacing (`1.5s`), live counter, `429` backoff, and instant cancel
- **Ask-first by default** with an optional hands-free toggle and instant `Esc` / `SUPER + ALT + ESCAPE` kill switch
- **Any free NIM model**: live `/v1/models` refresh + manual model ID entry
- **Secure key storage**: GNOME Keyring via `secret-tool` (never written to plaintext config)

## Screen privacy

Each model step sends a compressed screenshot (up to 1280 px) and active-window details to the configured provider. The default NVIDIA NIM provider is cloud-hosted; use a trusted local provider before running goals on sensitive screens.

## Usage
```bash
skydesk toggle        # Toggle floating top bar (Super+Alt+O)
skydesk stop          # Stop current task immediately (Super+Alt+Escape)
skydesk run "..."     # Run a goal directly from CLI
skydesk history       # Show recent runs from local history (newest first)
```

## Tests
```bash
python3 -m unittest discover -s tests -v
```
