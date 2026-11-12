"""Noctalia palette bridge.

Noctalia renders `data/noctalia-palette.json` (registered as a user template in
~/.config/noctalia/config.toml) to $XDG_CONFIG_HOME/nocto/palette.json every time
the palette or light/dark mode changes. We watch that file and restyle live.
Without a palette we fall back to plain libadwaita, which still follows the
portal color-scheme that Noctalia syncs.
"""

import json
import os

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from nocto.settings import config_dir

PALETTE_PATH = os.path.join(config_dir(), "palette.json")
STYLE_PATH = os.path.join(os.path.dirname(__file__), "style.css")


def _hex_to_rgb(value):
    value = value.lstrip("#")
    if len(value) == 8:
        value = value[:6]
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _rgba(value, alpha):
    r, g, b = _hex_to_rgb(value)
    return f"rgba({r}, {g}, {b}, {alpha})"


class ThemeManager(GObject.Object):
    __gtype_name__ = "NoctoThemeManager"
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__()
        self.palette = None
        self._display = Gdk.Display.get_default()
        self._base = Gtk.CssProvider()
        self._base.load_from_path(STYLE_PATH)
        Gtk.StyleContext.add_provider_for_display(
            self._display, self._base, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._palette_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self._display, self._palette_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self._reload_id = 0
        os.makedirs(config_dir(), exist_ok=True)
        gfile = Gio.File.new_for_path(PALETTE_PATH)
        self._monitor = gfile.monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self._monitor.connect("changed", self._on_changed)
        # Also watch the directory: some writers replace the file atomically.
        self._dir_monitor = Gio.File.new_for_path(config_dir()).monitor_directory(
            Gio.FileMonitorFlags.WATCH_MOVES, None)
        self._dir_monitor.connect("changed", self._on_dir_changed)
        self.reload()

    def _on_changed(self, *_):
        self._queue_reload()

    def _on_dir_changed(self, _mon, gfile, other, _event):
        for f in (gfile, other):
            if f is not None and f.get_basename() == "palette.json":
                self._queue_reload()
                return

    def _queue_reload(self):
        if self._reload_id:
            GLib.source_remove(self._reload_id)
        self._reload_id = GLib.timeout_add(120, self._do_reload)

    def _do_reload(self):
        self._reload_id = 0
        self.reload()
        return GLib.SOURCE_REMOVE

    def reload(self):
        style = Adw.StyleManager.get_default()
        try:
            with open(PALETTE_PATH, encoding="utf-8") as fh:
                palette = json.load(fh)
            if not isinstance(palette.get("primary"), str):
                raise ValueError("palette has no primary color")
        except (OSError, ValueError):
            self.palette = None
            self._palette_provider.load_from_string("")
            style.set_color_scheme(Adw.ColorScheme.DEFAULT)
            self.emit("changed")
            return
        self.palette = palette
        dark = palette.get("mode", "dark") != "light"
        style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
        self._palette_provider.load_from_string(self.build_css(palette, dark))
        self.emit("changed")

    @staticmethod
    def build_css(p, dark):
        def c(name, fallback="#808080"):
            value = p.get(name)
            return value if isinstance(value, str) and value.startswith("#") else fallback

        shade = "rgba(0, 0, 0, 0.36)" if dark else "rgba(0, 0, 0, 0.07)"
        lines = [
            ":root {",
            # libadwaita named colors
            f"  --accent-color: {c('primary')};",
            f"  --accent-bg-color: {c('primary')};",
            f"  --accent-fg-color: {c('on_primary')};",
            f"  --destructive-color: {c('error')};",
            f"  --destructive-bg-color: {c('error')};",
            f"  --destructive-fg-color: {c('on_error')};",
            f"  --error-color: {c('error')};",
            f"  --error-bg-color: {c('error')};",
            f"  --error-fg-color: {c('on_error')};",
            f"  --window-bg-color: {c('surface')};",
            f"  --window-fg-color: {c('on_surface')};",
            f"  --view-bg-color: {c('surface')};",
            f"  --view-fg-color: {c('on_surface')};",
            f"  --headerbar-bg-color: {c('surface')};",
            f"  --headerbar-fg-color: {c('on_surface')};",
            f"  --headerbar-backdrop-color: {c('surface')};",
            f"  --headerbar-border-color: {c('outline_variant')};",
            f"  --headerbar-shade-color: {shade};",
            f"  --headerbar-darker-shade-color: {shade};",
            f"  --sidebar-bg-color: {c('surface_container_low')};",
            f"  --sidebar-fg-color: {c('on_surface')};",
            f"  --sidebar-backdrop-color: {c('surface_container_low')};",
            f"  --sidebar-border-color: {c('outline_variant')};",
            f"  --sidebar-shade-color: {shade};",
            f"  --secondary-sidebar-bg-color: {c('surface_container_lowest')};",
            f"  --secondary-sidebar-fg-color: {c('on_surface')};",
            f"  --secondary-sidebar-backdrop-color: {c('surface_container_lowest')};",
            f"  --card-bg-color: {c('surface_container')};",
            f"  --card-fg-color: {c('on_surface')};",
            f"  --card-shade-color: {shade};",
            f"  --dialog-bg-color: {c('surface_container')};",
            f"  --dialog-fg-color: {c('on_surface')};",
            f"  --popover-bg-color: {c('surface_container_high')};",
            f"  --popover-fg-color: {c('on_surface')};",
            f"  --popover-shade-color: {shade};",
            f"  --overview-bg-color: {c('surface_container_lowest')};",
            f"  --overview-fg-color: {c('on_surface')};",
            f"  --thumbnail-bg-color: {c('surface_container_high')};",
            f"  --thumbnail-fg-color: {c('on_surface')};",
            f"  --shade-color: {shade};",
            f"  --border-color: {_rgba(c('outline'), 0.25)};",
            # Noctalia roles used by style.css
            f"  --nocto-primary: {c('primary')};",
            f"  --nocto-on-primary: {c('on_primary')};",
            f"  --nocto-primary-container: {c('primary_container')};",
            f"  --nocto-on-primary-container: {c('on_primary_container')};",
            f"  --nocto-secondary: {c('secondary')};",
            f"  --nocto-secondary-container: {c('secondary_container')};",
            f"  --nocto-on-secondary-container: {c('on_secondary_container')};",
            f"  --nocto-tertiary: {c('tertiary')};",
            f"  --nocto-surface: {c('surface')};",
            f"  --nocto-on-surface: {c('on_surface')};",
            f"  --nocto-on-surface-variant: {c('on_surface_variant')};",
            f"  --nocto-surface-container-lowest: {c('surface_container_lowest')};",
            f"  --nocto-surface-container-low: {c('surface_container_low')};",
            f"  --nocto-surface-container: {c('surface_container')};",
            f"  --nocto-surface-container-high: {c('surface_container_high')};",
            f"  --nocto-surface-container-highest: {c('surface_container_highest')};",
            f"  --nocto-outline: {c('outline')};",
            f"  --nocto-outline-variant: {c('outline_variant')};",
            f"  --nocto-hover: {_rgba(c('on_surface'), 0.08)};",
            f"  --nocto-selection: {_rgba(c('primary'), 0.22)};",
            f"  --nocto-selection-strong: {_rgba(c('primary'), 0.34)};",
            "}",
        ]
        return "\n".join(lines)
