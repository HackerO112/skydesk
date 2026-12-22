"""Super-intelligent Obsidian Glass GTK4 + gtk4-layer-shell floating bar UI for SkyDesk."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Gtk4LayerShell  # noqa: E402  # pyright: ignore[reportAttributeAccessIssue]

from .agent import AgentController, StepEntry  # noqa: E402
from .config import (  # noqa: E402
    DEFAULT_BASE_URL,
    PROVIDERS,
    Config,
    get_api_key,
    load_config,
    normalize_base_url,
    save_config,
    set_api_key,
    url_requires_key,
)
from .history import format_age, load_history  # noqa: E402
from .hypr import get_primary_monitor  # noqa: E402
from .ipc import IPCServer  # noqa: E402

# Single-source design tokens:
# Spacing: {4, 8, 12, 16, 24, 32} | Radius: 12 (24 sheet top) | Type: {13, 14, 20, 28}
CSS = """
@keyframes orb-pulse {
    0%   { opacity: 0.72; }
    50%  { opacity: 1.0; }
    100% { opacity: 0.72; }
}
@keyframes shimmer {
    0%   { opacity: 0.55; }
    50%  { opacity: 0.95; }
    100% { opacity: 0.55; }
}
window, window.background {
    background: transparent;
}
.skydesk-root {
    background: transparent;
}
.bar-wrap {
    background: transparent;
    padding: 8px 16px 16px 16px;
}
.bar-pill {
    background-image: linear-gradient(180deg, rgba(14, 18, 20, 0.99), rgba(5, 8, 10, 0.99));
    border: 1px solid rgba(167, 243, 208, 0.34);
    border-radius: 999px;
    padding: 4px 8px;
    box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.18),
        inset 0 -1px 0 rgba(52, 211, 153, 0.24),
        0 6px 20px rgba(16, 185, 129, 0.30),
        0 12px 24px rgba(0, 0, 0, 0.62);
    transition: border-color 180ms ease, box-shadow 180ms ease;
}
.bar-pill.state-ready {
    border-color: rgba(167, 243, 208, 0.36);
    box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.18),
        inset 0 -1px 0 rgba(52, 211, 153, 0.28),
        0 6px 22px rgba(16, 185, 129, 0.30),
        0 12px 24px rgba(0, 0, 0, 0.58);
}
.bar-pill.state-running {
    border-color: rgba(125, 211, 252, 0.65);
    box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.22),
        inset 0 -1px 0 rgba(56, 189, 248, 0.35),
        0 6px 24px rgba(56, 189, 248, 0.34),
        0 12px 24px rgba(0, 0, 0, 0.60);
}
.bar-pill.state-waiting {
    border-color: rgba(253, 224, 71, 0.45);
    box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.16),
        inset 0 -1px 0 rgba(251, 191, 36, 0.26),
        0 6px 20px rgba(245, 158, 11, 0.24),
        0 12px 24px rgba(0, 0, 0, 0.58);
}
.bar-pill.state-error {
    border-color: rgba(251, 113, 133, 0.65);
    box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.16),
        inset 0 -1px 0 rgba(244, 63, 94, 0.30),
        0 6px 22px rgba(244, 63, 94, 0.30),
        0 12px 24px rgba(0, 0, 0, 0.60);
}
.orb-ring {
    min-width: 44px;
    min-height: 44px;
    border-radius: 999px;
    background-image: radial-gradient(circle, rgba(52, 211, 153, 0.18), rgba(10, 14, 16, 0.90) 70%);
    border: 1px solid rgba(167, 243, 208, 0.28);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
.orb-ring.running {
    background-image: radial-gradient(circle, rgba(56, 189, 248, 0.22), rgba(10, 14, 18, 0.90) 70%);
    border-color: rgba(125, 211, 252, 0.48);
}
.orb-ring.waiting {
    background-image: radial-gradient(circle, rgba(251, 191, 36, 0.18), rgba(16, 14, 10, 0.90) 70%);
    border-color: rgba(253, 224, 71, 0.38);
}
.orb-ring.error {
    background-image: radial-gradient(circle, rgba(244, 63, 94, 0.22), rgba(18, 10, 12, 0.90) 70%);
    border-color: rgba(251, 113, 133, 0.48);
}
.brand-sky {
    font-size: 20px;
    font-weight: 500;
    color: #F8FAFC;
}
.brand-desk {
    font-size: 20px;
    font-weight: 500;
    color: #34D399;
}
.brand-desk.running { color: #38BDF8; }
.brand-desk.waiting { color: #FBBF24; }
.brand-desk.error { color: #FB7185; }
.input-shell {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 999px;
    padding: 0 16px 0 12px;
    min-height: 44px;
    box-shadow: inset 0 1px 4px rgba(0, 0, 0, 0.35);
    transition: border-color 140ms ease, background-color 140ms ease;
}
.input-shell:focus-within {
    background: rgba(255, 255, 255, 0.05);
    border-color: rgba(167, 243, 208, 0.48);
}
entry.bar-input,
entry.bar-input:focus,
entry.bar-input:focus-within {
    background: transparent;
    color: #F8FAFC;
    border: 0;
    border-color: transparent;
    border-radius: 0;
    outline: none;
    padding: 0 8px;
    min-height: 44px;
    font-size: 14px;
    caret-color: #34D399;
    box-shadow: none;
}
entry.bar-input > text {
    color: #F8FAFC;
}
.bar-rpm {
    color: #94A3B8;
    font-size: 13px;
    font-weight: 500;
    padding-left: 8px;
}
.bar-divider {
    background: rgba(255, 255, 255, 0.14);
    min-width: 1px;
    margin: 8px 4px;
}
button.bar-mode-hands {
    background-image: linear-gradient(180deg, rgba(16, 48, 38, 0.85), rgba(10, 28, 22, 0.90));
    color: #F8FAFC;
    border: 1px solid rgba(52, 211, 153, 0.72);
    border-radius: 999px;
    padding: 0 12px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: 0 0 12px rgba(16, 185, 129, 0.30), inset 0 1px 0 rgba(255, 255, 255, 0.12);
}
button.bar-mode-hands:hover {
    background-image: linear-gradient(180deg, rgba(20, 62, 48, 0.92), rgba(12, 36, 28, 0.95));
    border-color: rgba(110, 231, 183, 0.90);
}
button.bar-mode-ask {
    background-image: linear-gradient(180deg, rgba(56, 40, 12, 0.85), rgba(32, 23, 8, 0.90));
    color: #FEF3C7;
    border: 1px solid rgba(251, 191, 36, 0.72);
    border-radius: 999px;
    padding: 0 12px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: 0 0 12px rgba(245, 158, 11, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.12);
}
button.bar-mode-ask:hover {
    border-color: rgba(253, 224, 71, 0.90);
}
.mode-dot {
    min-width: 10px;
    min-height: 10px;
    border-radius: 999px;
    background-image: radial-gradient(circle at 35% 35%, #ECFDF5, #34D399 55%, #059669 100%);
    box-shadow: 0 0 8px rgba(52, 211, 153, 0.90);
}
.mode-dot.ask {
    background-image: radial-gradient(circle at 35% 35%, #FEFCE8, #FBBF24 55%, #D97706 100%);
    box-shadow: 0 0 8px rgba(251, 191, 36, 0.90);
}
button.bar-run {
    background-image: linear-gradient(180deg, #FFFFFF, #E2E8F0);
    color: #090C10;
    border: 1px solid #FFFFFF;
    border-radius: 999px;
    padding: 0 16px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: 0 0 16px rgba(255, 255, 255, 0.22), 0 4px 12px rgba(16, 185, 129, 0.20);
}
button.bar-run:hover {
    background-image: linear-gradient(180deg, #FFFFFF, #F1F5F9);
    box-shadow: 0 0 20px rgba(255, 255, 255, 0.34), 0 4px 14px rgba(16, 185, 129, 0.28);
}
button.bar-run:active {
    background-image: linear-gradient(180deg, #E2E8F0, #CBD5E1);
}
button.bar-stop {
    background-image: linear-gradient(180deg, #EF4444, #BE123C);
    color: #FFFFFF;
    border: 1px solid rgba(253, 164, 175, 0.65);
    border-radius: 999px;
    padding: 0 16px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: 0 0 16px rgba(244, 63, 94, 0.38);
}
button.bar-stop:hover {
    background-image: linear-gradient(180deg, #F87171, #E11D48);
}
button.bar-icon-plain {
    background: transparent;
    color: #E2E8F0;
    border: 1px solid transparent;
    border-radius: 999px;
    padding: 0;
    min-height: 44px;
    min-width: 44px;
    box-shadow: none;
}
button.bar-icon-plain:hover {
    background: rgba(255, 255, 255, 0.08);
    border-color: rgba(255, 255, 255, 0.14);
}
button.bar-icon-circle {
    background: rgba(255, 255, 255, 0.04);
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.20);
    border-radius: 999px;
    padding: 0;
    min-height: 44px;
    min-width: 44px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.12);
}
button.bar-icon-circle:hover {
    background: rgba(255, 255, 255, 0.12);
    border-color: rgba(255, 255, 255, 0.35);
}
.drawer-wrap {
    background: transparent;
    padding: 0 16px 16px 16px;
}
.drawer-sheet {
    background-image: linear-gradient(180deg, rgba(14, 18, 20, 0.99), rgba(5, 8, 10, 0.99));
    border: 1px solid rgba(167, 243, 208, 0.30);
    border-radius: 24px;
    padding: 16px;
    box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.14),
        inset 0 -1px 0 rgba(52, 211, 153, 0.20),
        0 8px 28px rgba(16, 185, 129, 0.22),
        0 20px 44px rgba(0, 0, 0, 0.72);
}
.card {
    background-image: linear-gradient(180deg, rgba(255, 255, 255, 0.045), rgba(255, 255, 255, 0.02));
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 16px;
    padding: 16px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
}
.hero-card {
    background-image: linear-gradient(135deg, rgba(16, 48, 38, 0.42), rgba(7, 11, 13, 0.96));
    border: 1px solid rgba(167, 243, 208, 0.26);
    border-radius: 16px;
    padding: 24px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.10), 0 0 24px rgba(16, 185, 129, 0.10);
}
.probe-ok-card {
    background-image: linear-gradient(135deg, rgba(16, 56, 42, 0.65), rgba(8, 22, 18, 0.94));
    border: 1px solid rgba(52, 211, 153, 0.55);
    border-radius: 12px;
    padding: 12px;
    box-shadow: inset 0 1px 0 rgba(167, 243, 208, 0.14);
}
.error-card {
    background-image: linear-gradient(135deg, rgba(56, 16, 22, 0.85), rgba(28, 9, 13, 0.96));
    border: 1px solid rgba(251, 113, 133, 0.60);
    border-radius: 12px;
    padding: 12px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
}
.approval-card {
    background-image: linear-gradient(135deg, rgba(56, 40, 12, 0.85), rgba(28, 20, 7, 0.96));
    border: 1px solid rgba(251, 191, 36, 0.55);
    border-radius: 12px;
    padding: 12px;
}
.toast-wrap {
    background: transparent;
    padding: 0 16px;
}
.toast-banner {
    background-image: linear-gradient(90deg, rgba(14, 44, 34, 0.98), rgba(8, 20, 22, 0.98));
    border: 1px solid rgba(52, 211, 153, 0.50);
    border-radius: 999px;
    padding: 8px 16px;
    box-shadow: 0 4px 16px rgba(16, 185, 129, 0.24);
}
.hero-glyph {
    font-size: 28px;
    font-weight: 500;
    color: #34D399;
}
.title-text {
    font-size: 20px;
    font-weight: 500;
    color: #F8FAFC;
}
.body-text {
    font-size: 14px;
    font-weight: 400;
    color: #F1F5F9;
}
.muted-text {
    font-size: 14px;
    font-weight: 400;
    color: #9FB0B8;
}
.label-text {
    font-size: 13px;
    font-weight: 500;
    color: #CBD5E1;
}
.error-title {
    font-size: 14px;
    font-weight: 500;
    color: #FFE4E6;
}
.error-text {
    font-size: 14px;
    font-weight: 400;
    color: #FECDD3;
}
.ok-text {
    font-size: 13px;
    font-weight: 500;
    color: #6EE7B7;
}
.neural-orb {
    min-width: 14px;
    min-height: 14px;
    border-radius: 999px;
    background-image: radial-gradient(circle at 35% 30%, #E0F2FE, #38BDF8 45%, #1D4ED8 100%);
    box-shadow: 0 0 12px rgba(56, 189, 248, 0.55);
}
.neural-orb.ready {
    background-image: radial-gradient(circle at 35% 30%, #ECFDF5, #34D399 48%, #047857 100%);
    box-shadow: 0 0 14px rgba(52, 211, 153, 0.72);
}
.neural-orb.running {
    background-image: radial-gradient(circle at 35% 30%, #FFFFFF, #38BDF8 40%, #0EA5E9 100%);
    box-shadow: 0 0 16px rgba(56, 189, 248, 0.88);
    animation: orb-pulse 1.2s ease-in-out infinite;
}
.neural-orb.waiting {
    background-image: radial-gradient(circle at 35% 30%, #FEFCE8, #FBBF24 48%, #B45309 100%);
    box-shadow: 0 0 12px rgba(251, 191, 36, 0.70);
    animation: orb-pulse 1.8s ease-in-out infinite;
}
.neural-orb.error {
    background-image: radial-gradient(circle at 35% 30%, #FFF1F2, #FB7185 45%, #BE123C 100%);
    box-shadow: 0 0 14px rgba(244, 63, 94, 0.75);
}
entry, passwordentry {
    background: rgba(255, 255, 255, 0.03);
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 999px;
    padding: 0 16px;
    min-height: 44px;
    font-size: 14px;
    caret-color: #34D399;
    box-shadow: inset 0 1px 4px rgba(0, 0, 0, 0.35);
    transition: border-color 140ms ease, background-color 140ms ease;
}
entry:focus-within, passwordentry:focus-within {
    background: rgba(255, 255, 255, 0.05);
    border-color: rgba(167, 243, 208, 0.56);
    box-shadow: inset 0 1px 4px rgba(0, 0, 0, 0.35), 0 0 12px rgba(16, 185, 129, 0.18);
}
entry > text {
    color: #F8FAFC;
}
button.ctrl {
    background: rgba(255, 255, 255, 0.045);
    color: #F1F5F9;
    border: 1px solid rgba(255, 255, 255, 0.18);
    border-radius: 999px;
    padding: 0 16px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.10);
    transition: border-color 120ms ease, background-color 120ms ease;
}
button.ctrl.icon-btn {
    padding: 0;
}
button.ctrl:hover {
    background: rgba(255, 255, 255, 0.10);
    border-color: rgba(167, 243, 208, 0.42);
}
button.ctrl:active {
    background: rgba(255, 255, 255, 0.15);
}
button.ctrl:disabled {
    background: rgba(255, 255, 255, 0.02);
    color: #64748B;
    border-color: rgba(255, 255, 255, 0.08);
}
button.preset-chip {
    background: rgba(255, 255, 255, 0.035);
    color: #CBD5E1;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 999px;
    padding: 0 12px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
}
button.preset-chip:hover {
    background: rgba(255, 255, 255, 0.08);
    border-color: rgba(167, 243, 208, 0.36);
    color: #F8FAFC;
}
button.preset-chip.active {
    background-image: linear-gradient(180deg, rgba(16, 48, 38, 0.88), rgba(10, 28, 22, 0.92));
    border-color: rgba(52, 211, 153, 0.78);
    color: #F8FAFC;
    box-shadow: 0 0 14px rgba(16, 185, 129, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
button.primary {
    background-image: linear-gradient(180deg, #FFFFFF, #E2E8F0);
    color: #090C10;
    border: 1px solid #FFFFFF;
    border-radius: 999px;
    padding: 0 24px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: 0 0 16px rgba(255, 255, 255, 0.20), 0 4px 12px rgba(16, 185, 129, 0.18);
}
button.primary:hover {
    background-image: linear-gradient(180deg, #FFFFFF, #F1F5F9);
    box-shadow: 0 0 20px rgba(255, 255, 255, 0.30), 0 4px 14px rgba(16, 185, 129, 0.26);
}
button.primary:active {
    background-image: linear-gradient(180deg, #E2E8F0, #CBD5E1);
}
button.primary:disabled {
    background: rgba(255, 255, 255, 0.08);
    color: #64748B;
    border-color: rgba(255, 255, 255, 0.12);
    box-shadow: none;
}
button.danger {
    background-image: linear-gradient(180deg, #EF4444, #BE123C);
    color: #FFFFFF;
    border: 1px solid rgba(253, 164, 175, 0.60);
    border-radius: 999px;
    padding: 0 24px;
    min-height: 44px;
    min-width: 44px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: 0 0 14px rgba(244, 63, 94, 0.32);
}
button.danger:hover {
    background-image: linear-gradient(180deg, #F87171, #E11D48);
}
.badge {
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 13px;
    font-weight: 500;
    border: 1px solid rgba(255, 255, 255, 0.16);
    background: rgba(255, 255, 255, 0.05);
    color: #E2E8F0;
}
.badge.ok {
    background: rgba(16, 56, 42, 0.85);
    border-color: rgba(52, 211, 153, 0.55);
    color: #6EE7B7;
}
.badge.warn {
    background: rgba(56, 40, 12, 0.85);
    border-color: rgba(251, 191, 36, 0.55);
    color: #FDE68A;
}
.badge.run {
    background: rgba(12, 42, 58, 0.88);
    border-color: rgba(56, 189, 248, 0.60);
    color: #7DD3FC;
}
.badge.err {
    background: rgba(58, 16, 24, 0.88);
    border-color: rgba(251, 113, 133, 0.60);
    color: #FDA4AF;
}
.seg-group {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 999px;
    padding: 4px;
}
button.seg-btn {
    background: transparent;
    color: #9FB0B8;
    border: 1px solid transparent;
    border-radius: 999px;
    padding: 0 16px;
    min-height: 44px;
    font-size: 13px;
    font-weight: 500;
}
button.seg-btn:hover {
    color: #F8FAFC;
}
button.seg-btn.active {
    background-image: linear-gradient(180deg, rgba(16, 48, 38, 0.90), rgba(10, 28, 22, 0.95));
    color: #F8FAFC;
    border-color: rgba(52, 211, 153, 0.68);
    box-shadow: 0 0 12px rgba(16, 185, 129, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
progressbar trough {
    min-height: 4px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.08);
}
progressbar progress {
    min-height: 4px;
    border-radius: 999px;
    background-image: linear-gradient(90deg, #059669, #34D399, #6EE7B7);
    box-shadow: 0 0 10px rgba(52, 211, 153, 0.45);
}
scale trough {
    min-height: 6px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.10);
}
scale highlight {
    min-height: 6px;
    border-radius: 999px;
    background-image: linear-gradient(90deg, #059669, #34D399);
}
scale slider {
    min-width: 22px;
    min-height: 22px;
    border-radius: 999px;
    background: #FFFFFF;
    border: 2px solid #34D399;
    box-shadow: 0 0 10px rgba(52, 211, 153, 0.55);
}
.skeleton-line {
    background-image: linear-gradient(90deg, rgba(255, 255, 255, 0.06), rgba(52, 211, 153, 0.14), rgba(255, 255, 255, 0.06));
    border-radius: 999px;
    min-height: 16px;
    animation: shimmer 1.4s ease-in-out infinite;
}
.skeleton-wide {
    background-image: linear-gradient(90deg, rgba(255, 255, 255, 0.04), rgba(255, 255, 255, 0.09), rgba(255, 255, 255, 0.04));
    border-radius: 999px;
    min-height: 16px;
    animation: shimmer 1.4s ease-in-out infinite;
}
dropdown > button {
    background: rgba(255, 255, 255, 0.035);
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 999px;
    padding: 0 16px;
    min-height: 44px;
    font-size: 14px;
}
dropdown > button:hover {
    border-color: rgba(167, 243, 208, 0.48);
}
spinbutton {
    background: rgba(255, 255, 255, 0.035);
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 999px;
    min-height: 44px;
    padding: 0 8px;
}
spinbutton button {
    min-width: 44px;
    min-height: 44px;
    border-radius: 999px;
    color: #E2E8F0;
}
spinbutton button:hover {
    background: rgba(255, 255, 255, 0.08);
}
"""


def _svg_image(svg: str, size: int = 16) -> Gtk.Image:
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.set_size(size * 2, size * 2)
    loader.write(svg.encode("utf-8"))
    loader.close()
    tex = Gdk.Texture.new_for_pixbuf(loader.get_pixbuf())
    img = Gtk.Image.new_from_paintable(tex)
    img.set_pixel_size(size)
    return img


_ICON_PLANE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#F8FAFC"><path d="M2 11.4 21.5 2.5 14.3 21.5l-3.3-7.6L2 11.4z"/></svg>'
_ICON_SPARKLE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#E2E8F0"><path d="M12 2l2.1 6.9L21 11l-6.9 2.1L12 20l-2.1-6.9L3 11l6.9-2.1L12 2zm7 14 .9 2.1L22 19l-2.1.9L19 22l-.9-2.1L16 19l2.1-.9L19 16z"/></svg>'
_ICON_BOLT = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#F8FAFC"><path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z"/></svg>'
_ICON_PLAY = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#090C10"><path d="M6 4l14 8-14 8V4z"/></svg>'
_ICON_STOP = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#FFFFFF"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>'
_ICON_GEAR = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#E2E8F0" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09c-.658.003-1.25.396-1.51 1z"/></svg>'
_ICON_CLOSE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#F8FAFC" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>'


def _make_skeleton_rows(count: int = 3) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    for idx in range(count):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("card")
        top = Gtk.Box()
        top.add_css_class("skeleton-line")
        top.set_size_request(220 if idx % 2 == 0 else 160, 16)
        top.set_halign(Gtk.Align.START)
        bottom = Gtk.Box()
        bottom.add_css_class("skeleton-wide")
        bottom.set_size_request(420 if idx % 2 == 0 else 320, 16)
        bottom.set_halign(Gtk.Align.START)
        card.append(top)
        card.append(bottom)
        box.append(card)
    return box


class SkyDeskApp(Gtk.Application):
    def __init__(self, initial_goal: str = "", start_visible: bool = True) -> None:
        super().__init__(application_id="dev.skydesk.desktop")
        self._initial_goal = initial_goal
        self._start_visible = start_visible
        self.cfg: Config = load_config()
        self.window: Gtk.ApplicationWindow | None = None
        self.ipc: IPCServer | None = None
        self._drawer_open = False
        self._active_tab = "activity"
        self._toast_source: int | None = None
        self._models_loading = False
        self._editing_provider: str = self.cfg.provider
        self._models_list: list[str] = list(
            self.cfg.provider_caches.get(self.cfg.provider) or self.cfg.cached_models or ([self.cfg.model] if self.cfg.model else [])
        )
        self._error_message = ""
        self._approval_entry: StepEntry | None = None
        self._done_message = ""
        self._probe_state: tuple[str, str] | None = None  # ("loading"|"ok"|"err", detail)
        self._preset_buttons: dict[str, Gtk.Button] = {}
        self._size_buttons: dict[int, Gtk.Button] = {}
        self._suppress_dropdown = False
        self._drag_origin: tuple[int, int, int, int] | None = None
        self._last_drag_ts = 0.0
        self._mon_w = 1920
        self._mon_h = 1080
        self._drawer_above = False

        self.agent = AgentController(
            config=self.cfg,
            on_event=self._on_agent_event_bg,
            hide_bar=self._hide_sync,
            show_bar=self._show_async,
        )

    def _hide_sync(self) -> None:
        done = threading.Event()

        def do_hide() -> bool:
            if self.window and self.window.is_visible():
                self.window.set_visible(False)
            done.set()
            return False

        GLib.idle_add(do_hide)
        done.wait(0.25)

    def _show_async(self) -> None:
        def do_show() -> bool:
            if self.window:
                self.window.set_visible(True)
            return False

        GLib.idle_add(do_show)

    def _on_agent_event_bg(self, event: dict[str, Any]) -> None:
        GLib.idle_add(self._handle_event, event)

    def _handle_ipc(self, cmd: str) -> str:
        low = cmd.strip()
        if low == "status":
            return self.agent.state
        if low == "toggle":
            GLib.idle_add(self._toggle_bar)
            return "ok"
        if low == "show":
            GLib.idle_add(self._show_bar)
            return "ok"
        if low == "hide":
            GLib.idle_add(self._hide_bar)
            return "ok"
        if low == "providers":
            GLib.idle_add(lambda: (self._show_bar(), self._toggle_drawer(True), self._switch_tab("settings"), False)[-1])
            return "ok"
        if low == "activity":
            GLib.idle_add(lambda: (self._show_bar(), self._toggle_drawer(True), self._switch_tab("activity"), False)[-1])
            return "ok"
        if low == "collapse":
            GLib.idle_add(lambda: (self._toggle_drawer(False), False)[-1])
            return "ok"
        if low == "stop":
            self.agent.stop()
            GLib.idle_add(self._show_toast, "Stopped.")
            return "ok"
        if low == "quit":
            self.agent.stop()
            GLib.idle_add(self.quit)
            return "ok"
        if low.startswith("run "):
            goal = low[4:].strip()
            if goal:
                GLib.idle_add(self._start_goal_from_ipc, goal)
            return "ok"
        return "unknown"

    def _start_goal_from_ipc(self, goal: str) -> bool:
        self._show_bar()
        self.goal_entry.set_text(goal)
        self._start_task()
        return False

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _active_ready(self) -> bool:
        return not url_requires_key(self.cfg.base_url, self.cfg.provider) or bool(get_api_key(self.cfg.provider))

    def do_activate(self) -> None:
        if self.window is not None:
            self._show_bar()
            return

        self._refresh_monitor_size()
        win = Gtk.ApplicationWindow(application=self)
        win.set_title("SkyDesk")
        win.set_decorated(False)
        win.set_resizable(False)
        win.set_default_size(self.cfg.bar_width, -1)

        Gtk4LayerShell.init_for_window(win)
        Gtk4LayerShell.set_namespace(win, "skydesk")
        Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.LEFT, True)
        Gtk4LayerShell.set_keyboard_mode(win, Gtk4LayerShell.KeyboardMode.ON_DEMAND)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        win.add_controller(key_ctrl)

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.root.add_css_class("skydesk-root")
        self.root.set_size_request(self.cfg.bar_width, -1)

        # Transparent wrapper gives the outer capsule glow breathing room without clipping.
        self.bar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.bar_wrap.add_css_class("bar-wrap")

        # Full-pill floating command bar matching user's sleek capsule mockup.
        self.bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.bar.add_css_class("bar-pill")

        # Drag handle wraps the glowing orb + SkyDesk wordmark so users can place the bar anywhere.
        self._drag_handle = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._drag_handle.set_cursor(Gdk.Cursor.new_from_name("grab"))
        self._drag_handle.set_tooltip_text("Drag to move SkyDesk anywhere on screen")
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self._drag_handle.add_controller(drag)

        self.orb_ring = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.orb_ring.add_css_class("orb-ring")
        self.orb_ring.set_halign(Gtk.Align.CENTER)
        self.orb_ring.set_valign(Gtk.Align.CENTER)
        self.orb_bar = Gtk.Box()
        self.orb_bar.add_css_class("neural-orb")
        self.orb_bar.set_hexpand(True)
        self.orb_bar.set_halign(Gtk.Align.CENTER)
        self.orb_bar.set_valign(Gtk.Align.CENTER)
        self.orb_ring.append(self.orb_bar)
        self._drag_handle.append(self.orb_ring)

        sep_left = Gtk.Box()
        sep_left.add_css_class("bar-divider")
        self._drag_handle.append(sep_left)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        brand.set_valign(Gtk.Align.CENTER)
        brand.set_margin_end(4)
        brand.append(_svg_image(_ICON_PLANE, 16))
        wordmark = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        wm_sky = Gtk.Label(label="Sky")
        wm_sky.add_css_class("brand-sky")
        self.wm_desk = Gtk.Label(label="Desk")
        self.wm_desk.add_css_class("brand-desk")
        wordmark.append(wm_sky)
        wordmark.append(self.wm_desk)
        brand.append(wordmark)
        self._drag_handle.append(brand)
        self.bar.append(self._drag_handle)

        input_shell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        input_shell.add_css_class("input-shell")
        input_shell.set_hexpand(True)
        input_shell.append(_svg_image(_ICON_SPARKLE, 14))
        self.goal_entry = Gtk.Entry()
        self.goal_entry.add_css_class("bar-input")
        self.goal_entry.set_placeholder_text("Ask SkyDesk…")
        self.goal_entry.set_hexpand(True)
        self.goal_entry.connect("activate", lambda *_: self._start_task())
        input_shell.append(self.goal_entry)
        self.rpm_label = Gtk.Label(label=f"0/{self.cfg.rpm_limit}")
        self.rpm_label.add_css_class("bar-rpm")
        self.rpm_label.set_tooltip_text("Requests used in the last 60s / RPM limit")
        input_shell.append(self.rpm_label)
        self.bar.append(input_shell)

        self.mode_btn = Gtk.Button()
        self.mode_btn.connect("clicked", self._toggle_mode)
        self._mode_lbl = Gtk.Label(label="Auto")
        self._mode_dot = Gtk.Box()
        self._mode_dot.add_css_class("mode-dot")
        self._mode_dot.set_valign(Gtk.Align.CENTER)
        mode_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mode_inner.set_halign(Gtk.Align.CENTER)
        mode_inner.append(_svg_image(_ICON_BOLT, 14))
        mode_inner.append(self._mode_lbl)
        mode_inner.append(self._mode_dot)
        self.mode_btn.set_child(mode_inner)
        self._refresh_mode_btn()
        self.bar.append(self.mode_btn)

        self.run_btn = Gtk.Button()
        self.run_btn.add_css_class("bar-run")
        self._run_icon_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._run_icon_box.set_halign(Gtk.Align.CENTER)
        self._run_icon = _svg_image(_ICON_PLAY, 14)
        self._run_lbl = Gtk.Label(label="Run")
        self._run_icon_box.append(self._run_icon)
        self._run_icon_box.append(self._run_lbl)
        self.run_btn.set_child(self._run_icon_box)
        self.run_btn.connect("clicked", self._on_run_or_stop)
        self.bar.append(self.run_btn)

        sep_right = Gtk.Box()
        sep_right.add_css_class("bar-divider")
        self.bar.append(sep_right)

        self.drawer_btn = Gtk.Button()
        self.drawer_btn.add_css_class("bar-icon-plain")
        self.drawer_btn.set_size_request(44, 44)
        self.drawer_btn.set_child(_svg_image(_ICON_GEAR, 18))
        self.drawer_btn.set_tooltip_text("Toggle Activity & Providers drawer")
        self.drawer_btn.connect("clicked", lambda *_: self._toggle_drawer())
        self.bar.append(self.drawer_btn)

        close_btn = Gtk.Button()
        close_btn.add_css_class("bar-icon-circle")
        close_btn.set_size_request(44, 44)
        close_btn.set_child(_svg_image(_ICON_CLOSE, 16))
        close_btn.set_tooltip_text("Hide bar (Super+Alt+O to reopen)")
        close_btn.connect("clicked", lambda *_: self._hide_bar())
        self.bar.append(close_btn)

        self.bar_wrap.append(self.bar)
        self.root.append(self.bar_wrap)

        # Toast banner wrapped for unclipped glow.
        self.toast_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.toast_wrap.add_css_class("toast-wrap")
        self.toast_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.toast_box.add_css_class("toast-banner")
        self.toast_label = Gtk.Label(xalign=0)
        self.toast_label.add_css_class("ok-text")
        self.toast_box.append(self.toast_label)
        self.toast_wrap.append(self.toast_box)
        self.toast_wrap.set_visible(False)
        self.root.append(self.toast_wrap)

        # Expandable Obsidian-Emerald Glass drawer sheet (wrapped for unclipped glow).
        self.drawer_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.drawer_wrap.add_css_class("drawer-wrap")
        self.drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.drawer.add_css_class("drawer-sheet")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.orb_drawer = Gtk.Box()
        self.orb_drawer.add_css_class("neural-orb")
        self.orb_drawer.set_valign(Gtk.Align.CENTER)
        header.append(self.orb_drawer)

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_col.set_hexpand(True)
        title = Gtk.Label(label="SkyDesk", xalign=0)
        title.add_css_class("title-text")
        self.status_line = Gtk.Label(label=self._default_status_text(), xalign=0)
        self.status_line.add_css_class("muted-text")
        self.status_line.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        title_col.append(title)
        title_col.append(self.status_line)
        header.append(title_col)

        seg = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        seg.add_css_class("seg-group")
        seg.set_valign(Gtk.Align.CENTER)
        self.tab_activity_btn = Gtk.Button(label="Activity")
        self.tab_activity_btn.add_css_class("seg-btn")
        self.tab_activity_btn.connect("clicked", lambda *_: self._switch_tab("activity"))
        self.tab_settings_btn = Gtk.Button(label="Providers")
        self.tab_settings_btn.add_css_class("seg-btn")
        self.tab_settings_btn.connect("clicked", lambda *_: self._switch_tab("settings"))
        seg.append(self.tab_activity_btn)
        seg.append(self.tab_settings_btn)
        header.append(seg)
        self.drawer.append(header)

        # Slim live RPM utilization meter.
        self.rpm_bar = Gtk.ProgressBar()
        self.rpm_bar.set_fraction(0.0)
        self.drawer.append(self.rpm_bar)

        self.content_stack = Gtk.Stack()
        self.content_stack.add_named(self._build_activity_page(), "activity")
        self.content_stack.add_named(self._build_settings_page(), "settings")
        self.drawer.append(self.content_stack)
        self.drawer_wrap.append(self.drawer)
        self.drawer_wrap.set_visible(False)
        self.root.append(self.drawer_wrap)

        self._set_visual_state("ready" if self._active_ready() else "waiting")
        self._switch_tab("activity")
        self._render_activity()

        win.set_child(self.root)
        self.window = win
        self._apply_bar_position()

        self.ipc = IPCServer(self._handle_ipc)
        self.ipc.start()

        if self._start_visible:
            win.present()
            self.goal_entry.grab_focus()
        if self._initial_goal:
            self.goal_entry.set_text(self._initial_goal)
            GLib.idle_add(self._start_task)

    def _build_activity_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_max_content_height(380)
        scroll.set_propagate_natural_height(True)
        self.activity_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll.set_child(self.activity_box)
        return scroll

    def _build_settings_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_max_content_height(560)
        scroll.set_propagate_natural_height(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        privacy_note = Gtk.Label(
            label="Each step sends a compressed screenshot and active-window details to the selected provider. The default NVIDIA provider is cloud-hosted; use a trusted local model for sensitive screens.",
            xalign=0,
        )
        privacy_note.add_css_class("label-text")
        privacy_note.set_wrap(True)
        box.append(privacy_note)

        # 2x4 universal provider preset chip grid.
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        for idx, (pid, preset) in enumerate(PROVIDERS.items()):
            btn = Gtk.Button(label=preset.label)
            btn.add_css_class("preset-chip")
            btn.connect("clicked", lambda _b, p=pid: self._select_provider_preset(p))
            self._preset_buttons[pid] = btn
            grid.attach(btn, idx % 4, idx // 4, 1, 1)
        box.append(grid)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.add_css_class("card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        hint_col.set_hexpand(True)
        self.provider_title_lbl = Gtk.Label(xalign=0)
        self.provider_title_lbl.add_css_class("body-text")
        self.provider_hint_lbl = Gtk.Label(xalign=0)
        self.provider_hint_lbl.add_css_class("label-text")
        hint_col.append(self.provider_title_lbl)
        hint_col.append(self.provider_hint_lbl)
        top_row.append(hint_col)

        self.key_badge = Gtk.Label()
        self.key_badge.add_css_class("badge")
        self.key_badge.set_valign(Gtk.Align.CENTER)
        top_row.append(self.key_badge)
        card.append(top_row)

        lbl_url = Gtk.Label(label="API Base URL", xalign=0)
        lbl_url.add_css_class("label-text")
        self.url_entry = Gtk.Entry()
        self.url_entry.set_placeholder_text("https://.../v1")
        card.append(lbl_url)
        card.append(self.url_entry)

        lbl_key = Gtk.Label(label="API Key (stored per provider in GNOME Keyring)", xalign=0)
        lbl_key.add_css_class("label-text")
        self.key_entry = Gtk.PasswordEntry()
        self.key_entry.set_show_peek_icon(True)
        card.append(lbl_key)
        card.append(self.key_entry)

        model_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_model = Gtk.Label(label="Model (auto-discovered — type to filter or enter custom ID)", xalign=0)
        lbl_model.add_css_class("label-text")
        lbl_model.set_hexpand(True)
        self.model_count_badge = Gtk.Label(label="0 models")
        self.model_count_badge.add_css_class("badge")
        model_header.append(lbl_model)
        model_header.append(self.model_count_badge)
        card.append(model_header)

        model_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.model_entry = Gtk.Entry()
        self.model_entry.set_placeholder_text("Select below or type any model ID…")
        self.model_entry.set_hexpand(True)
        self.refresh_models_btn = Gtk.Button(label="Refresh")
        self.refresh_models_btn.add_css_class("ctrl")
        self.refresh_models_btn.connect("clicked", lambda *_: self._refresh_models())
        self.probe_btn = Gtk.Button(label="Test")
        self.probe_btn.add_css_class("ctrl")
        self.probe_btn.set_tooltip_text("Probe selected model with a tiny test image")
        self.probe_btn.connect("clicked", lambda *_: self._probe_selected_model())
        model_row.append(self.model_entry)
        model_row.append(self.refresh_models_btn)
        model_row.append(self.probe_btn)
        card.append(model_row)

        self.model_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.append(self.model_list_box)

        self.probe_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.append(self.probe_box)

        steppers = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        rpm_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        rpm_lbl = Gtk.Label(label="Rate Limit (RPM)", xalign=0)
        rpm_lbl.add_css_class("label-text")
        self.rpm_spin = Gtk.SpinButton.new_with_range(1, 300, 1)
        self.rpm_spin.set_value(self.cfg.rpm_limit)
        rpm_box.append(rpm_lbl)
        rpm_box.append(self.rpm_spin)
        steppers.append(rpm_box)

        steps_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        steps_lbl = Gtk.Label(label="Max Steps", xalign=0)
        steps_lbl.add_css_class("label-text")
        self.steps_spin = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.steps_spin.set_value(self.cfg.max_steps)
        steps_box.append(steps_lbl)
        steps_box.append(self.steps_spin)
        steppers.append(steps_box)

        card.append(steppers)
        box.append(card)

        # Bar size & position card (matching obsidian-emerald finish).
        layout_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        layout_card.add_css_class("card")

        layout_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        layout_title = Gtk.Label(label="Flow Bar Size & Position", xalign=0)
        layout_title.add_css_class("body-text")
        layout_title.set_hexpand(True)
        self.bar_width_badge = Gtk.Label(label=f"{self.cfg.bar_width} px")
        self.bar_width_badge.add_css_class("badge")
        self.bar_width_badge.add_css_class("ok")
        layout_hdr.append(layout_title)
        layout_hdr.append(self.bar_width_badge)
        layout_card.append(layout_hdr)

        self.width_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 560, 1300, 20)
        self.width_scale.set_draw_value(False)
        self.width_scale.set_value(self.cfg.bar_width)
        self.width_scale.connect("value-changed", self._on_width_scale_changed)
        layout_card.append(self.width_scale)

        size_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, px in (("S · 640", 640), ("M · 740", 740), ("L · 940", 940), ("XL · 1120", 1120)):
            sbtn = Gtk.Button(label=label)
            sbtn.add_css_class("preset-chip")
            if self.cfg.bar_width == px:
                sbtn.add_css_class("active")
            sbtn.set_hexpand(True)
            sbtn.connect("clicked", lambda _b, w=px: self._set_bar_width(w))
            self._size_buttons[px] = sbtn
            size_row.append(sbtn)
        reset_pos = Gtk.Button(label="Center")
        reset_pos.add_css_class("ctrl")
        reset_pos.set_tooltip_text("Snap bar back to top center (or drag the orb/title anytime)")
        reset_pos.connect("clicked", lambda *_: self._reset_bar_position())
        size_row.append(reset_pos)
        layout_card.append(size_row)

        drag_hint = Gtk.Label(label="Drag the orb or SkyDesk logo to move the bar anywhere on screen.", xalign=0)
        drag_hint.add_css_class("label-text")
        drag_hint.set_wrap(True)
        layout_card.append(drag_hint)
        box.append(layout_card)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        quit_btn = Gtk.Button(label="Quit SkyDesk")
        quit_btn.add_css_class("ctrl")
        quit_btn.connect("clicked", lambda *_: self.quit())
        save_btn = Gtk.Button(label="Save & Use Provider")
        save_btn.add_css_class("primary")
        save_btn.connect("clicked", lambda *_: self._save_settings())
        actions.append(quit_btn)
        actions.append(save_btn)
        box.append(actions)

        self._populate_provider_fields(self.cfg.provider, auto_fetch=False)
        scroll.set_child(box)
        return scroll

    def _select_provider_preset(self, pid: str) -> None:
        self._editing_provider = pid
        self._probe_state = None
        self._populate_provider_fields(pid, auto_fetch=True)

    def _populate_provider_fields(self, pid: str, auto_fetch: bool) -> None:
        preset = PROVIDERS[pid]
        for k, btn in self._preset_buttons.items():
            if k == pid:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")

        self.provider_title_lbl.set_text(preset.label)
        self.provider_hint_lbl.set_text(preset.hint)

        url = self.cfg.custom_base_url if pid == "custom" else preset.base_url
        if pid == self.cfg.provider and self.cfg.base_url:
            url = self.cfg.base_url
        self.url_entry.set_text(url)

        has_key = bool(get_api_key(pid))
        for cls in ("ok", "warn", "run", "err"):
            self.key_badge.remove_css_class(cls)
        if has_key:
            self.key_badge.set_text("Key saved")
            self.key_badge.add_css_class("ok")
            self.key_entry.set_property("placeholder-text", "Saved in keyring — enter to replace")
        elif not preset.needs_key:
            self.key_badge.set_text("Key optional")
            self.key_badge.add_css_class("run")
            self.key_entry.set_property("placeholder-text", "Optional for local/custom endpoints")
        else:
            self.key_badge.set_text("Key needed")
            self.key_badge.add_css_class("warn")
            self.key_entry.set_property("placeholder-text", "Paste API key…")
        self.key_entry.set_text("")

        self._models_list = list(self.cfg.provider_caches.get(pid) or [])
        preferred = self.cfg.provider_models.get(pid) or preset.default_model
        if not preferred and self._models_list:
            preferred = self._models_list[0]
        self.model_entry.set_text(preferred)
        self.rpm_spin.set_value(self.cfg.rpm_limit if pid == self.cfg.provider else preset.default_rpm)
        self._rebuild_model_dropdown()
        self._render_probe_card()

        # Auto-discover models whenever switching to a preset with a URL and key (or local URL).
        if auto_fetch and url and (has_key or not preset.needs_key) and not self._models_list:
            self._refresh_models(quiet=True)

    def _rebuild_model_dropdown(self) -> None:
        while (child := self.model_list_box.get_first_child()) is not None:
            self.model_list_box.remove(child)
        if self._models_loading:
            self.model_count_badge.set_text("Loading…")
            self.model_list_box.append(_make_skeleton_rows(2))
            return
        options = list(self._models_list)
        current = self.model_entry.get_text().strip()
        if current and current not in options:
            options.insert(0, current)
        self.model_count_badge.set_text(f"{len(self._models_list)} models" if self._models_list else "Manual")
        if not options:
            empty = Gtk.Label(label="Click Refresh (or add a key) to auto-load models.", xalign=0)
            empty.add_css_class("muted-text")
            self.model_list_box.append(empty)
            return
        store = Gtk.StringList.new(options)
        dd = Gtk.DropDown(model=store)
        dd.set_enable_search(True)
        dd.set_selected(options.index(current) if current in options else 0)
        dd.connect("notify::selected", lambda d, *_: self._on_dropdown_picked(d, options))
        self.model_list_box.append(dd)

    def _on_dropdown_picked(self, dd: Gtk.DropDown, options: list[str]) -> None:
        if self._suppress_dropdown:
            return
        idx = dd.get_selected()
        if 0 <= idx < len(options):
            self.model_entry.set_text(options[idx])

    def _render_probe_card(self) -> None:
        while (child := self.probe_box.get_first_child()) is not None:
            self.probe_box.remove(child)
        if self._probe_state is None:
            return
        kind, detail = self._probe_state
        if kind == "loading":
            self.probe_box.append(_make_skeleton_rows(1))
            return
        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        card.add_css_class("probe-ok-card" if kind == "ok" else "error-card")
        lbl = Gtk.Label(label=detail, xalign=0)
        lbl.add_css_class("ok-text" if kind == "ok" else "error-text")
        lbl.set_wrap(True)
        card.append(lbl)
        self.probe_box.append(card)

    def _refresh_models(self, quiet: bool = False) -> None:
        pid = self._editing_provider
        try:
            url = normalize_base_url(self.url_entry.get_text())
            new_key = self.key_entry.get_text().strip()
            if new_key:
                set_api_key(new_key, pid)
                self.key_entry.set_text("")
                self.key_entry.set_property("placeholder-text", "Saved in keyring — enter to replace")
                self.key_badge.set_text("Key saved")
                self.key_badge.remove_css_class("warn")
                self.key_badge.add_css_class("ok")
            effective_key = get_api_key(pid)
            if url_requires_key(url, pid) and not effective_key:
                if not quiet:
                    self._show_toast("Paste your API key first to load models.")
                return
        except Exception as exc:
            self._probe_state = ("err", str(exc))
            self._render_probe_card()
            return
        self.refresh_models_btn.set_sensitive(False)
        self.agent.fetch_models(pid, url, api_key=effective_key)

    def _probe_selected_model(self) -> None:
        pid = self._editing_provider
        try:
            url = normalize_base_url(self.url_entry.get_text())
            model = self.model_entry.get_text().strip()
            if not model:
                self._probe_state = ("err", "Select or type a model ID first.")
                self._render_probe_card()
                return
            new_key = self.key_entry.get_text().strip()
            if new_key:
                set_api_key(new_key, pid)
                self.key_entry.set_text("")
            self.probe_btn.set_sensitive(False)
            self.agent.probe_model(pid, url, model, api_key=get_api_key(pid))
        except Exception as exc:
            self._probe_state = ("err", str(exc))
            self._render_probe_card()

    def _save_settings(self) -> None:
        pid = self._editing_provider
        try:
            preset = PROVIDERS[pid]
            base = normalize_base_url(self.url_entry.get_text() or preset.base_url or DEFAULT_BASE_URL)
            model = self.model_entry.get_text().strip() or preset.default_model
            new_key = self.key_entry.get_text().strip()
            if new_key:
                set_api_key(new_key, pid)
                self.key_entry.set_text("")
            self.cfg.provider = pid
            self.cfg.base_url = base
            self.cfg.model = model
            self.cfg.rpm_limit = int(self.rpm_spin.get_value())
            self.cfg.max_steps = int(self.steps_spin.get_value())
            if self._models_list:
                self.cfg.cached_models = list(self._models_list)
                self.cfg.provider_caches[pid] = list(self._models_list)
            save_config(self.cfg)
            self.agent.update_config(self.cfg)
            self._populate_provider_fields(pid, auto_fetch=False)
            self._update_rpm()
            self._set_visual_state("ready" if self._active_ready() else "waiting")
            self.status_line.set_text(self._default_status_text())
            self._show_toast(f"Active: {preset.label} · {model or 'auto'}")
            self._render_activity()
        except Exception as exc:
            self._probe_state = ("err", str(exc))
            self._render_probe_card()

    def _default_status_text(self) -> str:
        preset = PROVIDERS.get(self.cfg.provider, PROVIDERS["custom"])
        mode = "Hands-free" if self.cfg.mode == "hands_free" else "Ask first"
        model_label = self.cfg.model or "No model set"
        return f"{preset.label} · {model_label} · {mode} · {self.cfg.rpm_limit} RPM"

    def _set_visual_state(self, state: str) -> None:
        for cls in ("ready", "running", "waiting", "error"):
            self.orb_bar.remove_css_class(cls)
            self.orb_ring.remove_css_class(cls)
            self.wm_desk.remove_css_class(cls)
            self.orb_drawer.remove_css_class(cls)
            self.bar.remove_css_class(f"state-{cls}")
        self.orb_bar.add_css_class(state)
        self.orb_ring.add_css_class(state)
        self.wm_desk.add_css_class(state)
        self.orb_drawer.add_css_class(state)
        self.bar.add_css_class(f"state-{state}")
        if self.window:
            # Release keyboard grab while autonomously running so wtype hits the target app.
            kb_mode = Gtk4LayerShell.KeyboardMode.NONE if state == "running" else Gtk4LayerShell.KeyboardMode.ON_DEMAND
            Gtk4LayerShell.set_keyboard_mode(self.window, kb_mode)

    def _refresh_mode_btn(self) -> None:
        self.mode_btn.remove_css_class("bar-mode-hands")
        self.mode_btn.remove_css_class("bar-mode-ask")
        self._mode_dot.remove_css_class("ask")
        if self.cfg.mode == "hands_free":
            self._mode_lbl.set_label("Auto")
            self.mode_btn.set_tooltip_text("Hands-free: actions execute automatically")
            self.mode_btn.add_css_class("bar-mode-hands")
        else:
            self._mode_lbl.set_label("Ask")
            self._mode_dot.add_css_class("ask")
            self.mode_btn.set_tooltip_text("Ask first: pause before each action")
            self.mode_btn.add_css_class("bar-mode-ask")

    def _toggle_mode(self, *_: Any) -> None:
        self.cfg.mode = "ask_first" if self.cfg.mode == "hands_free" else "hands_free"
        save_config(self.cfg)
        self.agent.update_config(self.cfg)
        self._refresh_mode_btn()
        self.status_line.set_text(self._default_status_text())
        self._show_toast(
            "Hands-free active — actions run automatically."
            if self.cfg.mode == "hands_free"
            else "Ask first active — actions pause for approval."
        )

    def _switch_tab(self, name: str) -> None:
        self._active_tab = name
        self.content_stack.set_visible_child_name(name)
        self.tab_activity_btn.remove_css_class("active")
        self.tab_settings_btn.remove_css_class("active")
        (self.tab_activity_btn if name == "activity" else self.tab_settings_btn).add_css_class("active")

    def _refresh_monitor_size(self) -> None:
        try:
            mon = get_primary_monitor()
            self._mon_w, self._mon_h = mon.width, mon.height
        except Exception:
            pass

    @staticmethod
    def _read_cursor_pos() -> tuple[int, int] | None:
        try:
            out = subprocess.check_output(["hyprctl", "-j", "cursorpos"], timeout=0.5)
            pos = json.loads(out)
            return int(pos["x"]), int(pos["y"])
        except Exception:
            return None

    def _current_bar_x(self) -> int:
        if self.cfg.bar_x is not None:
            return max(0, min(self._mon_w - self.cfg.bar_width, self.cfg.bar_x))
        return max(0, (self._mon_w - self.cfg.bar_width) // 2)

    def _apply_bar_position(self) -> None:
        if not self.window:
            return
        bx = self._current_bar_x()
        by = max(0, min(self._mon_h - 80, int(self.cfg.bar_y)))
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.LEFT, bx)
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.TOP, by)
        self._apply_drawer_side(by)

    def _apply_drawer_side(self, by: int) -> None:
        above = by > int(self._mon_h * 0.55)
        if above == self._drawer_above:
            return
        self._drawer_above = above
        if above:
            self.root.reorder_child_after(self.drawer_wrap, None)
            self.root.reorder_child_after(self.toast_wrap, self.drawer_wrap)
            self.root.reorder_child_after(self.bar_wrap, self.toast_wrap)
        else:
            self.root.reorder_child_after(self.bar_wrap, None)
            self.root.reorder_child_after(self.toast_wrap, self.bar_wrap)
            self.root.reorder_child_after(self.drawer_wrap, self.toast_wrap)

    def _on_drag_begin(self, _gesture: Gtk.GestureDrag, _sx: float, _sy: float) -> None:
        self._refresh_monitor_size()
        pos = self._read_cursor_pos()
        if not pos:
            return
        self._drag_origin = (pos[0], pos[1], self._current_bar_x(), int(self.cfg.bar_y))
        self._drag_handle.set_cursor(Gdk.Cursor.new_from_name("grabbing"))

    def _on_drag_update(self, _gesture: Gtk.GestureDrag, _ox: float, _oy: float) -> None:
        if not self._drag_origin or not self.window:
            return
        now = time.monotonic()
        if now - self._last_drag_ts < 0.018:
            return
        self._last_drag_ts = now
        pos = self._read_cursor_pos()
        if not pos:
            return
        scx, scy, sbx, sby = self._drag_origin
        nx = max(0, min(self._mon_w - self.cfg.bar_width, sbx + (pos[0] - scx)))
        ny = max(0, min(self._mon_h - 80, sby + (pos[1] - scy)))
        self.cfg.bar_x = nx
        self.cfg.bar_y = ny
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.LEFT, nx)
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.TOP, ny)

    def _on_drag_end(self, _gesture: Gtk.GestureDrag, _ox: float, _oy: float) -> None:
        self._drag_handle.set_cursor(Gdk.Cursor.new_from_name("grab"))
        if not self._drag_origin:
            return
        pos = self._read_cursor_pos()
        if pos:
            scx, scy, sbx, sby = self._drag_origin
            self.cfg.bar_x = max(0, min(self._mon_w - self.cfg.bar_width, sbx + (pos[0] - scx)))
            self.cfg.bar_y = max(0, min(self._mon_h - 80, sby + (pos[1] - scy)))
        self._drag_origin = None
        self._apply_bar_position()
        save_config(self.cfg)

    def _on_width_scale_changed(self, scale: Gtk.Scale) -> None:
        self._set_bar_width(int(round(scale.get_value() / 20) * 20), sync_scale=False)

    def _set_bar_width(self, width: int, sync_scale: bool = True) -> None:
        w = max(560, min(1300, int(width)))
        self.cfg.bar_width = w
        if self.window:
            self.window.set_default_size(w, -1)
        self.root.set_size_request(w, -1)
        if hasattr(self, "bar_width_badge"):
            self.bar_width_badge.set_text(f"{w} px")
        if sync_scale and hasattr(self, "width_scale") and int(self.width_scale.get_value()) != w:
            self.width_scale.set_value(w)
        for px, btn in self._size_buttons.items():
            if px == w:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")
        self._apply_bar_position()
        save_config(self.cfg)

    def _reset_bar_position(self) -> None:
        self._refresh_monitor_size()
        self.cfg.bar_x = None
        self.cfg.bar_y = 4
        self._apply_bar_position()
        save_config(self.cfg)
        self._show_toast("Bar centered at top.")

    def _toggle_drawer(self, force: bool | None = None) -> None:
        self._drawer_open = (not self._drawer_open) if force is None else force
        self.drawer_wrap.set_visible(self._drawer_open)

    def _show_bar(self) -> None:
        if not self.window:
            return
        self.window.set_visible(True)
        self.window.present()
        self.goal_entry.grab_focus()

    def _hide_bar(self) -> None:
        if self.window:
            self.window.set_visible(False)

    def _toggle_bar(self) -> None:
        if self.window and self.window.is_visible():
            self._hide_bar()
        else:
            self._show_bar()

    def _on_key_pressed(self, _ctrl: Any, keyval: int, _keycode: int, _state: Any) -> bool:
        if keyval == Gdk.KEY_Escape:
            if self.agent.is_running():
                self.agent.stop()
            elif self._drawer_open:
                self._toggle_drawer(False)
            else:
                self._hide_bar()
            return True
        return False

    def _on_run_or_stop(self, *_: Any) -> None:
        if self.agent.is_running():
            self.agent.stop()
        else:
            self._start_task()

    def _start_task(self) -> None:
        goal = self.goal_entry.get_text().strip()
        if not goal:
            self._toggle_drawer(True)
            self._switch_tab("activity")
            return
        if not self._active_ready():
            self._toggle_drawer(True)
            self._switch_tab("settings")
            self._show_toast("Add an API key (or pick a local provider) to begin.")
            self.key_entry.grab_focus()
            return
        self._error_message = ""
        self._done_message = ""
        self._approval_entry = None
        self._run_lbl.set_label("Stop")
        self._run_icon_box.remove(self._run_icon)
        self._run_icon = _svg_image(_ICON_STOP, 14)
        self._run_icon_box.prepend(self._run_icon)
        self.run_btn.remove_css_class("bar-run")
        self.run_btn.add_css_class("bar-stop")
        self._set_visual_state("running")
        self._toggle_drawer(True)
        self._switch_tab("activity")
        self.agent.start(goal)
        self._render_activity()

    def _reset_run_btn(self) -> None:
        self._run_lbl.set_label("Run")
        self._run_icon_box.remove(self._run_icon)
        self._run_icon = _svg_image(_ICON_PLAY, 14)
        self._run_icon_box.prepend(self._run_icon)
        self.run_btn.remove_css_class("bar-stop")
        self.run_btn.add_css_class("bar-run")

    def _update_rpm(self, used: int | None = None, limit: int | None = None) -> None:
        u = self.agent.limiter.used() if used is None else used
        l = max(1, self.cfg.rpm_limit if limit is None else limit)
        self.rpm_label.set_label(f"{u}/{l}")
        self.rpm_bar.set_fraction(min(1.0, u / float(l)))

    def _show_toast(self, text: str) -> None:
        if self._toast_source is not None:
            GLib.source_remove(self._toast_source)
            self._toast_source = None
        self.toast_label.set_text(text)
        self.toast_wrap.set_visible(True)

        def hide_later() -> bool:
            self.toast_wrap.set_visible(False)
            self._toast_source = None
            return False

        self._toast_source = GLib.timeout_add(3000, hide_later)

    def _handle_event(self, event: dict[str, Any]) -> bool:
        self._update_rpm(event.get("rpm_used"), event.get("rpm_limit"))
        kind = event.get("type")

        if kind == "models_loading":
            if event.get("provider_id") == self._editing_provider:
                self._models_loading = True
                self._rebuild_model_dropdown()
        elif kind == "models_loaded":
            self.refresh_models_btn.set_sensitive(True)
            pid = event.get("provider_id", self._editing_provider)
            models = list(event.get("models") or [])
            if models:
                self.cfg.provider_caches[pid] = models
                if pid == self.cfg.provider:
                    self.cfg.cached_models = models
                save_config(self.cfg)
            if pid == self._editing_provider:
                self._models_loading = False
                self._models_list = models
                if models and not self.model_entry.get_text().strip():
                    self.model_entry.set_text(models[0])
                self._rebuild_model_dropdown()
                self._show_toast(f"Discovered {len(models)} models for {PROVIDERS[pid].label}.")
        elif kind == "models_error":
            self.refresh_models_btn.set_sensitive(True)
            if event.get("provider_id") == self._editing_provider:
                self._models_loading = False
                self._rebuild_model_dropdown()
                self._probe_state = ("err", event.get("message", "Could not load models."))
                self._render_probe_card()
        elif kind == "probe_loading":
            self._probe_state = ("loading", "")
            self._render_probe_card()
        elif kind == "probe_result":
            self.probe_btn.set_sensitive(True)
            self._probe_state = ("ok" if event.get("ok") else "err", event.get("detail", ""))
            self._render_probe_card()
        elif kind == "status":
            self.status_line.set_text(event.get("message", ""))
            self._render_activity()
        elif kind == "step":
            self._approval_entry = None
            self._render_activity()
        elif kind == "approval":
            self._approval_entry = event["entry"]
            self._set_visual_state("waiting")
            self._toggle_drawer(True)
            self._switch_tab("activity")
            self.status_line.set_text("Waiting for your approval…")
            self._render_activity()
        elif kind == "error":
            self._reset_run_btn()
            self._approval_entry = None
            self._error_message = event.get("message", "Action failed.")
            self._set_visual_state("error")
            self._toggle_drawer(True)
            self._switch_tab("activity")
            self.status_line.set_text("Paused due to an error.")
            self._render_activity()
        elif kind == "state":
            st = event.get("state")
            msg = event.get("message", "")
            self.status_line.set_text(msg or self._default_status_text())
            if st in ("done", "stopped"):
                self._reset_run_btn()
                self._approval_entry = None
                self._done_message = msg if st == "done" else ""
                self._set_visual_state("ready" if self._active_ready() else "waiting")
            elif st == "running":
                self._set_visual_state("running")
            self._render_activity()
        return False

    def _run_quick_prompt(self, text: str) -> None:
        self.goal_entry.set_text(text)
        self._start_task()

    def _retry_goal(self, goal: str) -> None:
        if goal:
            self.goal_entry.set_text(goal)
            self._start_task()

    def _render_activity(self) -> None:
        while (child := self.activity_box.get_first_child()) is not None:
            self.activity_box.remove(child)

        if self._error_message:
            ecard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            ecard.add_css_class("error-card")
            et = Gtk.Label(label="Request Failed", xalign=0)
            et.add_css_class("error-title")
            em = Gtk.Label(label=self._error_message, xalign=0)
            em.add_css_class("error-text")
            em.set_wrap(True)
            erow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            retry = Gtk.Button(label="Retry")
            retry.add_css_class("primary")
            retry_goal = self.agent.last_goal or self.goal_entry.get_text().strip()
            retry.set_sensitive(bool(retry_goal))
            retry.connect("clicked", lambda *_, goal=retry_goal: self._retry_goal(goal))
            switch = Gtk.Button(label="Switch Provider")
            switch.add_css_class("ctrl")
            switch.connect("clicked", lambda *_: self._switch_tab("settings"))
            erow.append(retry)
            erow.append(switch)
            ecard.append(et)
            ecard.append(em)
            ecard.append(erow)
            self.activity_box.append(ecard)

        if self._approval_entry is not None:
            acard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            acard.add_css_class("approval-card")
            at = Gtk.Label(label=f"Step {self._approval_entry.index}: {self._approval_entry.summary}", xalign=0)
            at.add_css_class("body-text")
            at.set_wrap(True)
            acard.append(at)
            if self._approval_entry.thought:
                th = Gtk.Label(label=self._approval_entry.thought, xalign=0)
                th.add_css_class("muted-text")
                th.set_wrap(True)
                acard.append(th)
            arow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            approve = Gtk.Button(label="Approve")
            approve.add_css_class("primary")
            approve.connect("clicked", lambda *_: self.agent.resolve_approval("approve"))
            skip = Gtk.Button(label="Skip")
            skip.add_css_class("ctrl")
            skip.connect("clicked", lambda *_: self.agent.resolve_approval("skip"))
            stop = Gtk.Button(label="Stop")
            stop.add_css_class("danger")
            stop.connect("clicked", lambda *_: self.agent.resolve_approval("stop"))
            arow.append(approve)
            arow.append(skip)
            arow.append(stop)
            acard.append(arow)
            self.activity_box.append(acard)

        if self._done_message and not self.agent.is_running():
            dcard = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            dcard.add_css_class("probe-ok-card")
            dl = Gtk.Label(label=self._done_message, xalign=0)
            dl.add_css_class("body-text")
            dl.set_wrap(True)
            dl.set_hexpand(True)
            clear = Gtk.Button(label="Clear")
            clear.add_css_class("ctrl")
            clear.connect("clicked", lambda *_: self._clear_activity())
            dcard.append(dl)
            dcard.append(clear)
            self.activity_box.append(dcard)

        for entry in reversed(self.agent.steps):
            scard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            scard.add_css_class("card")
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            badge_cls = {
                "ok": "ok",
                "done": "ok",
                "running": "run",
                "pending": "warn",
                "skipped": "warn",
                "error": "err",
            }.get(entry.status, "")
            badge = Gtk.Label(label=entry.status.upper())
            badge.add_css_class("badge")
            if badge_cls:
                badge.add_css_class(badge_cls)
            top.append(badge)
            if entry.fallback_json:
                jb = Gtk.Label(label="JSON")
                jb.add_css_class("badge")
                top.append(jb)
            summary = Gtk.Label(label=f"#{entry.index}  {entry.summary}", xalign=0)
            summary.add_css_class("body-text")
            summary.set_wrap(True)
            summary.set_hexpand(True)
            top.append(summary)
            scard.append(top)
            if entry.thought:
                th = Gtk.Label(label=entry.thought, xalign=0)
                th.add_css_class("muted-text")
                th.set_wrap(True)
                scard.append(th)
            self.activity_box.append(scard)

        if self.agent.is_running() and not self._approval_entry:
            self.activity_box.append(_make_skeleton_rows(2 if self.agent.steps else 3))

        if not self.agent.steps and not self.agent.is_running() and not self._error_message and not self._done_message:
            hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            hero.add_css_class("hero-card")
            glyph = Gtk.Label(label="✦", xalign=0.5)
            glyph.add_css_class("hero-glyph")
            line = Gtk.Label(
                label="Connect any AI provider to start controlling your desktop."
                if not self._active_ready()
                else "Ready on your desktop. Run a command or pick a quick action.",
                xalign=0.5,
            )
            line.add_css_class("muted-text")
            line.set_wrap(True)
            hero.append(glyph)
            hero.append(line)

            if not self._active_ready():
                cta = Gtk.Button(label="Choose Provider")
                cta.add_css_class("primary")
                cta.set_halign(Gtk.Align.CENTER)
                cta.connect("clicked", lambda *_: self._switch_tab("settings"))
                hero.append(cta)
            else:
                chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                chips.set_halign(Gtk.Align.CENTER)
                for text in ("Open Brave", "Scroll down once", "Open terminal"):
                    cbtn = Gtk.Button(label=text)
                    cbtn.add_css_class("preset-chip")
                    cbtn.connect("clicked", lambda _b, t=text: self._run_quick_prompt(t))
                    chips.append(cbtn)
                hero.append(chips)
            self.activity_box.append(hero)

            recent = load_history()
            if recent:
                recent_hdr = Gtk.Label(label="Recent runs", xalign=0)
                recent_hdr.add_css_class("label-text")
                recent_hdr.set_margin_top(4)
                self.activity_box.append(recent_hdr)
                for entry in recent[:4]:
                    row = Gtk.Button()
                    row.add_css_class("ctrl")
                    row.set_tooltip_text(f"Run again · {entry.status} · {entry.steps} steps · {format_age(entry.finished_at)}")
                    inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                    badge = Gtk.Label(label=entry.status.upper())
                    badge.add_css_class("badge")
                    badge.add_css_class("ok" if entry.status == "done" else ("err" if entry.status == "error" else "warn"))
                    goal_lbl = Gtk.Label(label=entry.goal, xalign=0)
                    goal_lbl.add_css_class("body-text")
                    goal_lbl.set_ellipsize(3)
                    goal_lbl.set_hexpand(True)
                    age_lbl = Gtk.Label(label=format_age(entry.finished_at))
                    age_lbl.add_css_class("muted-text")
                    inner.append(badge)
                    inner.append(goal_lbl)
                    inner.append(age_lbl)
                    row.set_child(inner)
                    row.connect("clicked", lambda _b, g=entry.goal: self._run_quick_prompt(g))
                    self.activity_box.append(row)

    def _clear_activity(self) -> None:
        self.agent.steps = []
        self._done_message = ""
        self._error_message = ""
        self.status_line.set_text(self._default_status_text())
        self._render_activity()

    def do_shutdown(self) -> None:
        self.agent.stop()
        if self.ipc:
            self.ipc.close()
        Gtk.Application.do_shutdown(self)


def run_app(initial_goal: str = "", start_visible: bool = True) -> int:
    app = SkyDeskApp(initial_goal=initial_goal, start_visible=start_visible)
    return int(app.run([]))
