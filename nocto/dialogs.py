"""Dialogs: naming, confirmation, compress, open-with and properties."""

import os
import pwd
import grp
import threading

from gi.repository import Adw, Gio, GLib, Gtk

from nocto.util import (COMPRESS_FORMATS, format_full_date, pretty_path, split_ext)


def _invalid_name(name, directory, initial):
    if not name.strip():
        return ""
    if "/" in name:
        return "File names can’t contain “/”"
    if name in (".", ".."):
        return f"“{name}” is not a valid name"
    if len(name.encode()) > 255:
        return "Name is too long"
    if name != initial and directory is not None and directory.get_child(name).query_exists(None):
        return "An item with that name already exists"
    return None


def name_dialog(parent, heading, action_label, initial, directory, on_done, select_stem=True):
    dialog = Adw.AlertDialog(heading=heading)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    entry = Gtk.Entry(text=initial, activates_default=True)
    error = Gtk.Label(xalign=0, wrap=True)
    error.add_css_class("caption")
    error.add_css_class("error")
    error.set_visible(False)
    box.append(entry)
    box.append(error)
    dialog.set_extra_child(box)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", action_label)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")

    is_rename = action_label == "Rename"
    original = initial if is_rename else None

    def problem_for(name):
        problem = _invalid_name(name, directory, original)
        if problem is None and is_rename and name == initial:
            return ""  # unchanged: nothing to do, but not an error
        return problem

    def validate(*_):
        problem = problem_for(entry.get_text())
        dialog.set_response_enabled("ok", problem is None)
        error.set_visible(bool(problem))
        error.set_text(problem or "")

    entry.connect("changed", validate)
    validate()

    def on_response(_d, response):
        if response == "ok" and problem_for(entry.get_text()) is None:
            on_done(entry.get_text())

    dialog.connect("response", on_response)
    dialog.present(parent)

    def focus():
        entry.grab_focus()
        if select_stem:
            stem, _ = split_ext(initial)
            entry.select_region(0, len(stem))
        else:
            entry.select_region(0, -1)
        return GLib.SOURCE_REMOVE

    # After the dialog maps and grabs focus (which selects everything), select the stem.
    GLib.timeout_add(60, focus)
    return dialog


def confirm(parent, heading, body, action_label, on_yes, destructive=False):
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", action_label)
    dialog.set_response_appearance(
        "ok", Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("cancel" if destructive else "ok")
    dialog.set_close_response("cancel")
    dialog.connect("response", lambda _d, r: on_yes() if r == "ok" else None)
    dialog.present(parent)
    return dialog


def compress_dialog(parent, default_name, on_done):
    dialog = Adw.AlertDialog(heading="Create Archive")
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    stem, _ = split_ext(default_name)
    entry = Gtk.Entry(text=stem, activates_default=True, hexpand=True)
    formats = Gtk.DropDown.new_from_strings([ext for ext, _ in COMPRESS_FORMATS])
    formats.set_tooltip_text(", ".join(f"{e}: {label}" for e, label in COMPRESS_FORMATS))
    box.append(entry)
    box.append(formats)
    dialog.set_extra_child(box)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", "Create")
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")
    entry.connect("changed", lambda e: dialog.set_response_enabled(
        "ok", bool(e.get_text().strip()) and "/" not in e.get_text()))

    def on_response(_d, response):
        if response == "ok":
            on_done(entry.get_text().strip(), COMPRESS_FORMATS[formats.get_selected()][0])

    dialog.connect("response", on_response)
    dialog.present(parent)
    GLib.idle_add(lambda: (entry.grab_focus(), entry.select_region(0, -1)) and GLib.SOURCE_REMOVE)


# ---------------------------------------------------------------- open with

class OpenWithDialog(Adw.Dialog):
    def __init__(self, app, files, content_type):
        super().__init__(title="Open With", content_width=420, content_height=560)
        self.app = app
        self.files = files
        self.content_type = content_type
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        view.add_top_bar(header)
        self.search = Gtk.SearchEntry(placeholder_text="Search apps")
        self.search.set_margin_start(12)
        self.search.set_margin_end(12)
        self.search.set_margin_bottom(6)
        view.add_top_bar(self.search)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        self.listbox.set_margin_start(12)
        self.listbox.set_margin_end(12)
        self.listbox.set_margin_top(6)
        self.listbox.set_margin_bottom(12)
        self.listbox.set_valign(Gtk.Align.START)
        self.listbox.set_filter_func(self._filter)
        self.listbox.connect("row-activated", self._on_row)
        scroll = Gtk.ScrolledWindow(child=self.listbox, vexpand=True,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        view.set_content(scroll)
        desc = Gio.content_type_get_description(content_type) if content_type else "this type"
        self.default_switch = Adw.SwitchRow(title=f"Always use for {desc}")
        bottom = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        bottom.add_css_class("boxed-list")
        bottom.set_margin_start(12)
        bottom.set_margin_end(12)
        bottom.set_margin_bottom(12)
        bottom.append(self.default_switch)
        view.add_bottom_bar(bottom)
        self.set_child(view)
        self.search.connect("search-changed", lambda *_: self.listbox.invalidate_filter())
        self.search.set_key_capture_widget(self)

        seen = set()
        recommended = Gio.AppInfo.get_recommended_for_type(content_type) if content_type else []
        default = Gio.AppInfo.get_default_for_type(content_type, False) if content_type else None
        apps = []
        if default is not None:
            apps.append((default, "Default"))
            seen.add(default.get_id())
        for a in recommended:
            if a.get_id() not in seen:
                apps.append((a, "Recommended"))
                seen.add(a.get_id())
        others = sorted((a for a in Gio.AppInfo.get_all()
                         if a.should_show() and a.get_id() not in seen),
                        key=lambda a: a.get_display_name().casefold())
        apps += [(a, None) for a in others]
        for app_info, tag in apps:
            row = Adw.ActionRow(title=GLib.markup_escape_text(app_info.get_display_name()),
                                activatable=True)
            if tag:
                row.set_subtitle(tag)
            icon = Gtk.Image.new_from_gicon(app_info.get_icon() or
                                            Gio.ThemedIcon.new("application-x-executable"))
            icon.set_pixel_size(32)
            row.add_prefix(icon)
            row.app_info = app_info
            self.listbox.append(row)

    def _filter(self, row):
        text = self.search.get_text().casefold().strip()
        return not text or text in row.app_info.get_display_name().casefold()

    def _on_row(self, _lb, row):
        app_info = row.app_info
        if self.default_switch.get_active() and self.content_type:
            try:
                app_info.set_as_default_for_type(self.content_type)
            except GLib.Error:
                pass
        self.app.launch_with(app_info, self.files, self.get_root())
        self.close()


# ---------------------------------------------------------------- properties

FILE_LEVELS = [("None", 0), ("Read-only", 4), ("Read and Write", 6)]
DIR_LEVELS = [("None", 0), ("List Files Only", 4), ("Access Files", 5),
              ("Create and Delete Files", 7)]


class PropertiesDialog(Adw.Dialog):
    def __init__(self, app, files):
        super().__init__(content_width=440, content_height=640)
        self.app = app
        self.files = files
        self._cancel = threading.Event()
        self.connect("closed", lambda *_: self._cancel.set())
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.page = Adw.PreferencesPage()
        view.set_content(self.page)
        self.set_child(view)
        if len(files) == 1:
            self._build_single(files[0])
        else:
            self._build_multi(files)

    def _row(self, group, title, value, copyable=False):
        row = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(value or "—"))
        row.add_css_class("property")
        row.set_subtitle_selectable(True)
        group.add(row)
        return row

    def _header(self, gicon, name, subtitle):
        group = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER)
        image = Gtk.Image.new_from_gicon(gicon) if gicon else Gtk.Image(icon_name="text-x-generic")
        image.set_pixel_size(96)
        box.append(image)
        title = Gtk.Label(label=name, wrap=True, justify=Gtk.Justification.CENTER,
                          max_width_chars=30)
        title.add_css_class("title-2")
        box.append(title)
        sub = Gtk.Label(label=subtitle)
        sub.add_css_class("dim-label")
        box.append(sub)
        group.add(box)
        self.page.add(group)
        return image

    def _build_single(self, gfile):
        try:
            info = gfile.query_info("standard::*,time::*,unix::*,owner::*,access::*,"
                                    "thumbnail::path,filesystem::*", Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error as err:
            self.set_title("Properties")
            group = Adw.PreferencesGroup()
            self._row(group, "Error", err.message)
            self.page.add(group)
            return
        name = info.get_display_name()
        self.set_title(name)
        is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
        ctype = info.get_content_type() or ""
        desc = "Folder" if is_dir else (Gio.content_type_get_description(ctype) or "File")
        image = self._header(info.get_icon(), name, desc)
        if is_dir and self.app.settings.tint_folders:
            texture = self.app.folder_icons.texture(gfile, 96, image.get_scale_factor())
            if texture is not None:
                image.set_from_paintable(texture)
        thumb = info.get_attribute_byte_string("thumbnail::path")
        if thumb:
            try:
                from gi.repository import Gdk
                image.set_from_paintable(Gdk.Texture.new_from_filename(thumb))
            except GLib.Error:
                pass

        general = Adw.PreferencesGroup(title="General")
        self.page.add(general)
        self._row(general, "Type", f"{desc} ({ctype})" if ctype else desc)
        self.size_row = self._row(general, "Size", "Calculating…" if is_dir else
                                  f"{GLib.format_size(info.get_size())} "
                                  f"({info.get_size():,} bytes)")
        parent = gfile.get_parent()
        if parent is not None:
            loc = self._row(general, "Parent Folder", pretty_path(parent))
            btn = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER,
                             tooltip_text="Open Parent Folder")
            btn.add_css_class("flat")
            btn.connect("clicked", lambda *_: (self.app.open_location(parent, select=[gfile]),
                                               self.close()))
            loc.add_suffix(btn)
        if info.get_is_symlink():
            self._row(general, "Link Target", info.get_symlink_target())
        for title, attr in (("Modified", "time::modified"), ("Accessed", "time::access"),
                            ("Created", "time::created")):
            if info.has_attribute(attr):
                self._row(general, title, format_full_date(info.get_attribute_uint64(attr)))
        if is_dir:
            self._start_size([gfile])
            try:
                fs = gfile.query_filesystem_info("filesystem::*", None)
                size = fs.get_attribute_uint64("filesystem::size")
                free = fs.get_attribute_uint64("filesystem::free")
                if size:
                    row = self._row(general, "Free Space",
                                    f"{GLib.format_size(free)} free of {GLib.format_size(size)}"
                                    f" ({fs.get_attribute_string('filesystem::type') or '?'})")
                    bar = Gtk.LevelBar(min_value=0, max_value=1, value=(size - free) / size,
                                       valign=Gtk.Align.CENTER, width_request=90)
                    row.add_suffix(bar)
            except GLib.Error:
                pass

        path = gfile.get_path()
        if path and info.has_attribute("unix::mode"):
            self._build_permissions(path, info, is_dir)
        if not is_dir and ctype:
            self._build_open_with(ctype)

    def _build_permissions(self, path, info, is_dir):
        group = Adw.PreferencesGroup(title="Permissions")
        self.page.add(group)
        mode = info.get_attribute_uint32("unix::mode")
        uid = info.get_attribute_uint32("unix::uid")
        gid = info.get_attribute_uint32("unix::gid")
        try:
            owner = pwd.getpwuid(uid).pw_name
        except KeyError:
            owner = str(uid)
        try:
            group_name = grp.getgrgid(gid).gr_name
        except KeyError:
            group_name = str(gid)
        mine = uid == os.getuid()
        levels = DIR_LEVELS if is_dir else FILE_LEVELS
        state = {"mode": mode & 0o7777}

        def level_index(bits):
            if is_dir:
                for i, (_, v) in reversed(list(enumerate(levels))):
                    if bits & v == v and v:
                        return i
                return 0
            bits &= 6
            return {6: 2, 4: 1}.get(bits, 0)

        def apply(shift, value):
            m = state["mode"]
            keep_x = 0 if is_dir else (m >> shift) & 1
            m = (m & ~(7 << shift)) | ((value | keep_x) << shift)
            try:
                os.chmod(path, m)
                state["mode"] = m
            except OSError as exc:
                self.app.error_dialog(self.get_root(), "Could Not Change Permissions", str(exc))

        for title, who, shift in (("Owner", owner, 6), ("Group", group_name, 3),
                                  ("Others", None, 0)):
            row = Adw.ComboRow(title=title, subtitle=who or "",
                               model=Gtk.StringList.new([label for label, _ in levels]))
            row.set_selected(level_index((mode >> shift) & 7))
            row.set_sensitive(mine)
            row.connect("notify::selected",
                        lambda r, _p, s=shift: apply(s, levels[r.get_selected()][1]))
            group.add(row)
        if not is_dir:
            exe = Adw.SwitchRow(title="Executable as Program", active=bool(mode & 0o111))
            exe.set_sensitive(mine)

            def on_exe(row, _p):
                m = state["mode"]
                if row.get_active():
                    m |= (m & 0o444) >> 2
                else:
                    m &= ~0o111
                try:
                    os.chmod(path, m)
                    state["mode"] = m
                except OSError as exc:
                    self.app.error_dialog(self.get_root(), "Could Not Change Permissions", str(exc))

            exe.connect("notify::active", on_exe)
            group.add(exe)

    def _build_open_with(self, ctype):
        apps = Gio.AppInfo.get_all_for_type(ctype)
        if not apps:
            return
        group = Adw.PreferencesGroup(title="Open With")
        self.page.add(group)
        default = Gio.AppInfo.get_default_for_type(ctype, False)
        names = [a.get_display_name() for a in apps]
        row = Adw.ComboRow(title="Default App", model=Gtk.StringList.new(names))
        if default is not None:
            for i, a in enumerate(apps):
                if a.get_id() == default.get_id():
                    row.set_selected(i)
                    break

        def on_selected(r, _p):
            try:
                apps[r.get_selected()].set_as_default_for_type(ctype)
            except GLib.Error:
                pass

        row.connect("notify::selected", on_selected)
        group.add(row)

    def _build_multi(self, files):
        self.set_title(f"{len(files)} Items")
        self._header(Gio.ThemedIcon.new("folder-documents"), f"{len(files)} items", "Selection")
        general = Adw.PreferencesGroup(title="General")
        self.page.add(general)
        self.size_row = self._row(general, "Total Size", "Calculating…")
        parent = files[0].get_parent()
        if parent is not None:
            self._row(general, "Parent Folder", pretty_path(parent))
        self._start_size(files)

    def _start_size(self, files):
        cancel = self._cancel

        def work():
            total = 0
            count = 0
            unreadable = 0
            for gfile in files:
                path = gfile.get_path()
                if path is None:
                    continue
                if not os.path.isdir(path) or os.path.islink(path):
                    try:
                        total += os.lstat(path).st_size
                        count += 1
                    except OSError:
                        unreadable += 1
                    continue
                for root, dirs, names in os.walk(path, onerror=lambda e: None):
                    if cancel.is_set():
                        return
                    count += len(dirs) + len(names)
                    for n in names:
                        try:
                            total += os.lstat(os.path.join(root, n)).st_size
                        except OSError:
                            unreadable += 1
                    if count % 2000 < len(names) + len(dirs):
                        GLib.idle_add(self._set_size, total, count, unreadable, False)
            GLib.idle_add(self._set_size, total, count, unreadable, True)

        threading.Thread(target=work, daemon=True).start()

    def _set_size(self, total, count, unreadable, done):
        if self._cancel.is_set():
            return GLib.SOURCE_REMOVE
        text = f"{GLib.format_size(total)} — {count:,} item{'s' if count != 1 else ''}"
        if unreadable:
            text += f" ({unreadable} unreadable)"
        if not done:
            text += " …"
        self.size_row.set_subtitle(text)
        return GLib.SOURCE_REMOVE
