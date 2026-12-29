"""
ui_theme.py - Shared commercial blue-and-white visual design system for SecureExam.

Centralizes colors, typography, card builders, status pill badges, and
modal dialog helpers so Teacher Dashboard and Student Portal look unified.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple
import customtkinter as ctk


# Commercial Blue & White Palette
COLORS = {
    "bg_app": "#F1F5F9",
    "bg_card": "#FFFFFF",
    "bg_subtle": "#F8FAFC",
    "bg_blue_tint": "#EFF6FF",
    "bg_blue_soft": "#DBEAFE",
    "sidebar_bg": "#0F2957",
    "sidebar_hover": "#173A7A",
    "sidebar_active": "#2563EB",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_dark": "#1E3A8A",
    "accent": "#0EA5E9",
    "border": "#E2E8F0",
    "border_strong": "#CBD5E1",
    "border_blue": "#93C5FD",
    "text_primary": "#0F172A",
    "text_secondary": "#475569",
    "text_muted": "#64748B",
    "text_white": "#FFFFFF",
    "text_sidebar": "#CBD5E1",
    "success": "#16A34A",
    "success_bg": "#DCFCE7",
    "success_text": "#166534",
    "warning": "#D97706",
    "warning_bg": "#FEF3C7",
    "warning_text": "#92400E",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "danger_bg": "#FEE2E2",
    "danger_text": "#991B1B",
    "info": "#2563EB",
    "info_bg": "#DBEAFE",
    "info_text": "#1E40AF",
    "neutral": "#64748B",
    "neutral_bg": "#F1F5F9",
    "neutral_text": "#334155",
}

FONTS = {
    "hero": ("Segoe UI", 24, "bold"),
    "title": ("Segoe UI", 19, "bold"),
    "section": ("Segoe UI", 15, "bold"),
    "subhead": ("Segoe UI", 13, "bold"),
    "body": ("Segoe UI", 13),
    "body_bold": ("Segoe UI", 13, "bold"),
    "small": ("Segoe UI", 11),
    "small_bold": ("Segoe UI", 11, "bold"),
    "kpi": ("Segoe UI", 26, "bold"),
    "timer": ("Consolas", 22, "bold"),
    "mono": ("Consolas", 12),
    "mono_bold": ("Consolas", 12, "bold"),
}


STATUS_STYLES: Dict[str, Tuple[str, str]] = {
    "IDLE": (COLORS["neutral_bg"], COLORS["neutral_text"]),
    "READY": (COLORS["info_bg"], COLORS["info_text"]),
    "RUNNING": (COLORS["success_bg"], COLORS["success_text"]),
    "IN PROGRESS": (COLORS["info_bg"], COLORS["info_text"]),
    "WAITING": (COLORS["warning_bg"], COLORS["warning_text"]),
    "PAUSED": (COLORS["warning_bg"], COLORS["warning_text"]),
    "ENDED": (COLORS["neutral_bg"], COLORS["neutral_text"]),
    "SUBMITTED": (COLORS["success_bg"], COLORS["success_text"]),
    "PASS": (COLORS["success_bg"], COLORS["success_text"]),
    "FAIL": (COLORS["danger_bg"], COLORS["danger_text"]),
    "VIOLATION_LIMIT": (COLORS["danger_bg"], COLORS["danger_text"]),
    "TERMINATED": (COLORS["danger_bg"], COLORS["danger_text"]),
    "DISCONNECTED": (COLORS["danger_bg"], COLORS["danger_text"]),
    "NOT STARTED": (COLORS["neutral_bg"], COLORS["neutral_text"]),
    "FLAGGED": (COLORS["warning_bg"], COLORS["warning_text"]),
}


def init_ctk_theme() -> None:
    """Apply uniform CustomTkinter light mode and default color theme."""
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")


def create_card(
    parent: ctk.CTkBaseClass,
    corner_radius: int = 12,
    border_width: int = 1,
    fg_color: Optional[str] = None,
    border_color: Optional[str] = None,
) -> ctk.CTkFrame:
    """Create a white rounded elevated container card."""
    return ctk.CTkFrame(
        parent,
        fg_color=fg_color or COLORS["bg_card"],
        border_color=border_color or COLORS["border"],
        border_width=border_width,
        corner_radius=corner_radius,
    )


def create_status_pill(
    parent: ctk.CTkBaseClass,
    text: str,
    style_key: Optional[str] = None,
) -> ctk.CTkLabel:
    """Create a compact rounded pill badge for status labels."""
    key = (style_key or text).strip().upper()
    bg_color, fg_color = STATUS_STYLES.get(key, (COLORS["neutral_bg"], COLORS["neutral_text"]))
    return ctk.CTkLabel(
        parent,
        text=f"  {text}  ",
        fg_color=bg_color,
        text_color=fg_color,
        corner_radius=12,
        font=FONTS["small_bold"],
        height=24,
    )


def update_status_pill(label: ctk.CTkLabel, text: str, style_key: Optional[str] = None) -> None:
    """Update text and semantic colors of an existing status pill."""
    key = (style_key or text).strip().upper()
    bg_color, fg_color = STATUS_STYLES.get(key, (COLORS["neutral_bg"], COLORS["neutral_text"]))
    label.configure(text=f"  {text}  ", fg_color=bg_color, text_color=fg_color)


class KpiCard(ctk.CTkFrame):
    """Reusable rounded metric card with accent stripe, title, large value, and subtitle."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        title: str,
        initial_value: str = "0",
        subtitle: str = "",
        accent_color: str = COLORS["primary"],
    ) -> None:
        super().__init__(
            parent,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        self.grid_columnconfigure(0, weight=1)

        top_bar = ctk.CTkFrame(self, fg_color=accent_color, height=4, corner_radius=2)
        top_bar.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))

        self.title_label = ctk.CTkLabel(
            self,
            text=title,
            font=FONTS["small_bold"],
            text_color=COLORS["text_muted"],
            anchor="w",
        )
        self.title_label.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 2))

        self.value_label = ctk.CTkLabel(
            self,
            text=initial_value,
            font=FONTS["kpi"],
            text_color=COLORS["text_primary"],
            anchor="w",
        )
        self.value_label.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 2))

        self.subtitle_label = ctk.CTkLabel(
            self,
            text=subtitle,
            font=FONTS["small"],
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.subtitle_label.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 12))

    def set_value(self, value: str, subtitle: Optional[str] = None) -> None:
        self.value_label.configure(text=value)
        if subtitle is not None:
            self.subtitle_label.configure(text=subtitle)
