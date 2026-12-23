import os
import math
import queue
import shutil
import stat
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
import psutil
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.path import Path as MplPath
from mpl_toolkits.mplot3d import proj3d
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

BG = "#0b1020"
PANEL = "#141c2f"
PANEL_ALT = "#19243a"
TEXT = "#edf2ff"
MUTED = "#8995ad"
ACCENT = "#7c9cff"
GREEN = "#45d6a0"
ORANGE = "#ffbd69"
RED = "#ff6b7a"
BORDER = "#263550"

TOP_ITEMS = 30
AUTO_REFRESH_MS = 15000


def fmt_bytes(value):
    units = ("Б", "КБ", "МБ", "ГБ", "ТБ", "ПБ")
    size = float(max(0, value))
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}"
        size /= 1024


def get_drives():
    drives = []
    seen = set()
    for part in psutil.disk_partitions(all=False):
        mount = part.mountpoint
        if mount in seen:
            continue
        seen.add(mount)
        try:
            usage = psutil.disk_usage(mount)
            drives.append({
                "name": mount,
                "device": part.device,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": usage.percent,
                "fstype": part.fstype or "Диск",
            })
        except (PermissionError, OSError):
            continue
    return sorted(drives, key=lambda item: item["name"].lower())


def is_reparse_or_link(path, entry=None):
    """Do not follow symlinks, junctions or other Windows reparse points."""
    try:
        info = entry.stat(follow_symlinks=False) if entry else os.lstat(path)
        attrs = getattr(info, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        return stat.S_ISLNK(info.st_mode) or bool(attrs & reparse_flag)
    except OSError:
        return True


def scan_directory(path, cancel_event, progress_callback):
    """
    Return immediate children and their recursive sizes.
    Traversal is iterative, skips links/junctions and tolerates access errors.
    """
    items = []
    try:
        with os.scandir(path) as iterator:
            entries = list(iterator)
    except (PermissionError, OSError) as exc:
        return [], str(exc)

    dirs = []
    for entry in entries:
        if cancel_event.is_set():
            return [], "Сканирование отменено"
        try:
            if is_reparse_or_link(entry.path, entry):
                continue
            if entry.is_dir(follow_symlinks=False):
                dirs.append(entry.path)
            elif entry.is_file(follow_symlinks=False):
                try:
                    size = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    size = 0
                items.append({
                    "name": entry.name,
                    "path": entry.path,
                    "size": size,
                    "is_dir": False,
                })
        except (PermissionError, OSError):
            continue

    total_dirs = len(dirs)
    for index, folder in enumerate(dirs, 1):
        if cancel_event.is_set():
            return [], "Сканирование отменено"
        size, _ = directory_size(folder, cancel_event)
        if cancel_event.is_set():
            return [], "Сканирование отменено"
        items.append({
            "name": os.path.basename(folder.rstrip("\\/")) or folder,
            "path": folder,
            "size": size,
            "is_dir": True,
        })
        progress_callback(index, total_dirs, folder)

    items.sort(key=lambda item: (not item["is_dir"], -item["size"], item["name"].lower()))
    return items, None


def directory_size(root, cancel_event):
    total = 0
    stack = [root]
    while stack:
        if cancel_event.is_set():
            break
        current = stack.pop()
        try:
            with os.scandir(current) as iterator:
                for entry in iterator:
                    if cancel_event.is_set():
                        break
                    try:
                        if is_reparse_or_link(entry.path, entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except (PermissionError, OSError):
                        continue
        except (PermissionError, OSError):
            continue
    return total, None


class DiskMonitor:
    def __init__(self, root):
        self.root = root
        self.root.title("SPACE // Анализатор дисков")
        self.root.geometry("1120x760")
        self.root.minsize(820, 580)
        self.root.configure(bg=BG)

        self.drives = []
        self.selected_drive = None
        self.current_path = None
        self.scan_thread = None
        self.cancel_event = None
        self.events = queue.Queue()
        self.items = []
        self.sort_by_size = True
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Готово")
        self.path_var = tk.StringVar(value="Выберите диск")
        self.scan_started = 0

        self._build_ui()
        self.refresh_drives()
        self.root.after(100, self._poll_events)
        self.root.after(AUTO_REFRESH_MS, self._auto_refresh)

    def _build_ui(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=26, pady=(22, 16))

        title_area = tk.Frame(header, bg=BG)
        title_area.pack(side="left")
        tk.Label(title_area, text="SPACE", font=("Segoe UI", 24, "bold"),
                 bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(title_area, text="АНАЛИЗАТОР ХРАНИЛИЩА",
                 font=("Segoe UI", 8, "bold"), bg=BG, fg=ACCENT).pack(anchor="w")

        self.refresh_btn = self._button(header, "↻  Обновить диски",
                                        self.refresh_drives)
        self.refresh_btn.pack(side="right", padx=(8, 0), pady=5)
        self.cancel_btn = self._button(header, "Отменить сканирование",
                                       self.cancel_scan, bg="#51313d")
        self.cancel_btn.pack(side="right", pady=5)
        self.cancel_btn.configure(state="disabled")

        self.summary = tk.Frame(self.root, bg=PANEL, padx=18, pady=14,
                                highlightthickness=1, highlightbackground=BORDER)
        self.summary.pack(fill="x", padx=26, pady=(0, 14))
        self.summary_title = tk.Label(self.summary, text="Поиск дисков...",
            font=("Segoe UI", 12, "bold"), bg=PANEL, fg=TEXT)
        self.summary_title.pack(anchor="w")
        self.summary_sub = tk.Label(self.summary, text="",
            font=("Segoe UI", 9), bg=PANEL, fg=MUTED)
        self.summary_sub.pack(anchor="w", pady=(4, 0))

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=26, pady=(0, 8))

        left = tk.Frame(body, bg=BG, width=330)
        left.pack(side="left", fill="y", padx=(0, 16))
        left.pack_propagate(False)
        tk.Label(left, text="НАКОПИТЕЛИ", font=("Segoe UI", 9, "bold"),
                 bg=BG, fg=MUTED).pack(anchor="w", pady=(0, 8))

        self.drive_canvas = tk.Canvas(left, bg=BG, highlightthickness=0, width=330)
        self.drive_scroll = ttk.Scrollbar(left, orient="vertical",
                                          command=self.drive_canvas.yview)
        self.drive_list = tk.Frame(self.drive_canvas, bg=BG)
        self.drive_list.bind("<Configure>", lambda _e: self.drive_canvas.configure(
            scrollregion=self.drive_canvas.bbox("all")))
        self.drive_window = self.drive_canvas.create_window(
            (0, 0), window=self.drive_list, anchor="nw", width=310)
        self.drive_canvas.configure(yscrollcommand=self.drive_scroll.set)
        self.drive_canvas.pack(side="left", fill="both", expand=True)
        self.drive_scroll.pack(side="right", fill="y")

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        nav = tk.Frame(right, bg=BG)
        nav.pack(fill="x", pady=(0, 8))
        self.back_btn = self._button(nav, "←  Назад", self.go_back, bg="#263958")
        self.back_btn.pack(side="left")
        self.back_btn.configure(state="disabled")
        self.delete_btn = self._button(nav, "Удалить выбранное", self.delete_selected,
                                       bg="#633744")
        self.delete_btn.pack(side="right", padx=(0, 7))
        self.open_btn = self._button(nav, "Открыть в проводнике",
                                     self.open_in_explorer, bg="#263958")
        self.open_btn.pack(side="right", padx=(0, 7))
        self.path_label = tk.Label(right, textvariable=self.path_var,
            font=("Segoe UI", 9), bg=BG, fg=MUTED, anchor="w")
        self.path_label.pack(fill="x", pady=(0, 9))

        content = tk.Frame(right, bg=BG)
        content.pack(fill="both", expand=True)

        chart_panel = tk.Frame(content, bg=PANEL, padx=14, pady=14,
                               highlightthickness=1, highlightbackground=BORDER)
        chart_panel.pack(side="left", fill="y", padx=(0, 12))
        tk.Label(chart_panel, text="ИСПОЛЬЗОВАНИЕ", font=("Segoe UI", 9, "bold"),
                 bg=PANEL, fg=MUTED).pack(anchor="w")
        self.chart_figure = Figure(figsize=(3.05, 3.05), dpi=170, facecolor=PANEL)
        self.chart_axes = self.chart_figure.add_subplot(111, projection="3d")
        self.chart_canvas = FigureCanvasTkAgg(self.chart_figure, master=chart_panel)
        self.chart_widget = self.chart_canvas.get_tk_widget()
        self.chart_widget.configure(bg=PANEL, highlightthickness=0, bd=0)
        self.chart_widget.pack(pady=(2, 6))
        self.chart_canvas.mpl_connect("motion_notify_event", self.on_chart_motion)
        self.chart_canvas.mpl_connect("figure_leave_event", self.on_chart_leave)
        self.chart_canvas.mpl_connect("button_press_event", self.on_chart_click)
        self.chart_slices = []
        self.chart_hover_index = None
        self.chart_animation = None
        self.chart_canvas.draw()
        self.legend = tk.Frame(chart_panel, bg=PANEL)
        self.legend.pack(fill="x", anchor="w")

        list_panel = tk.Frame(content, bg=PANEL, padx=14, pady=14,
                              highlightthickness=1, highlightbackground=BORDER)
        list_panel.pack(side="left", fill="both", expand=True)
        list_header = tk.Frame(list_panel, bg=PANEL)
        list_header.pack(fill="x", pady=(0, 10))
        tk.Label(list_header, text="ПАПКИ И ФАЙЛЫ",
                 font=("Segoe UI", 9, "bold"), bg=PANEL, fg=MUTED).pack(side="left")
        self.count_label = tk.Label(list_header, text="",
                 font=("Segoe UI", 8), bg=PANEL, fg=MUTED)
        self.count_label.pack(side="right")

        search_row = tk.Frame(list_panel, bg=PANEL)
        search_row.pack(fill="x", pady=(0, 8))
        self.search_entry = tk.Entry(search_row, textvariable=self.search_var,
            font=("Segoe UI", 9), bg=PANEL_ALT, fg=TEXT, insertbackground=TEXT,
            relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 7))
        self.search_entry.insert(0, "")
        self.search_var.trace_add("write", lambda *_: self.render_items())
        self.sort_btn = self._button(search_row, "Размер ↓", self.toggle_sort,
                                     bg="#263958")
        self.sort_btn.pack(side="right")

        columns = ("kind", "name", "size", "share")
        self.tree = ttk.Treeview(list_panel, columns=columns, show="headings",
                                 selectmode="browse")
        self.tree.heading("kind", text="Тип")
        self.tree.heading("name", text="Название")
        self.tree.heading("size", text="Размер")
        self.tree.heading("share", text="Доля")
        self.tree.column("kind", width=55, anchor="center", stretch=False)
        self.tree.column("name", width=220, anchor="w")
        self.tree.column("size", width=100, anchor="e", stretch=False)
        self.tree.column("share", width=65, anchor="e", stretch=False)
        tree_scroll = ttk.Scrollbar(list_panel, orient="vertical",
                                    command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tree_scroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.open_selected_item)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=PANEL_ALT, foreground=TEXT,
                        fieldbackground=PANEL_ALT, rowheight=29,
                        borderwidth=0, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background="#263958",
                        foreground=TEXT, relief="flat",
                        font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", "#354b70")],
                  foreground=[("selected", TEXT)])

        footer = tk.Frame(self.root, bg=BG)
        footer.pack(fill="x", padx=26, pady=(4, 14))
        self.progress = ttk.Progressbar(footer, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(0, 6))
        tk.Label(footer, textvariable=self.status_var, font=("Segoe UI", 8),
                 bg=BG, fg=MUTED, anchor="w").pack(fill="x")

    def _button(self, parent, text, command, bg="#263958"):
        return tk.Button(parent, text=text, command=command,
            font=("Segoe UI", 9, "bold"), bg=bg, fg=TEXT,
            activebackground="#354b70", activeforeground=TEXT,
            relief="flat", bd=0, padx=12, pady=8, cursor="hand2")

    def refresh_drives(self):
        self.drives = get_drives()
        for widget in self.drive_list.winfo_children():
            widget.destroy()

        if not self.drives:
            tk.Label(self.drive_list, text="Диски не найдены",
                     bg=BG, fg=MUTED).pack(anchor="w", pady=12)
            self.summary_title.config(text="Нет доступных дисков")
            self.summary_sub.config(text="Проверьте подключение накопителей")
            return

        total = sum(d["total"] for d in self.drives)
        used = sum(d["used"] for d in self.drives)
        free = sum(d["free"] for d in self.drives)
        self.summary_title.config(
            text=f'{len(self.drives)} накопителя  •  {fmt_bytes(total)} общего объёма')
        self.summary_sub.config(
            text=f'Занято {fmt_bytes(used)}     ·     Свободно {fmt_bytes(free)}')

        for drive in self.drives:
            card = tk.Frame(self.drive_list, bg=PANEL, padx=12, pady=12,
                            highlightthickness=1, highlightbackground=BORDER,
                            cursor="hand2")
            card.pack(fill="x", pady=(0, 8))
            top = tk.Frame(card, bg=PANEL, cursor="hand2")
            top.pack(fill="x")
            tk.Label(top, text="▰", font=("Segoe UI", 17), bg=PANEL,
                     fg=ACCENT).pack(side="left", padx=(0, 9))
            info = tk.Frame(top, bg=PANEL)
            info.pack(side="left", fill="x", expand=True)
            tk.Label(info, text=drive["name"], font=("Segoe UI", 12, "bold"),
                     bg=PANEL, fg=TEXT).pack(anchor="w")
            tk.Label(info, text=f'{drive["fstype"]} · {fmt_bytes(drive["total"])}',
                     font=("Segoe UI", 8), bg=PANEL, fg=MUTED).pack(anchor="w")
            tk.Label(top, text=f'{drive["percent"]:.0f}%',
                     font=("Segoe UI", 12, "bold"), bg=PANEL,
                     fg=self._usage_color(drive["percent"])).pack(side="right")
            bar = tk.Canvas(card, height=7, bg="#26324a", highlightthickness=0)
            bar.pack(fill="x", pady=(10, 8))
            bar.bind("<Configure>", lambda e, c=bar, p=drive["percent"]:
                     self._draw_bar(c, p))
            self._draw_bar(bar, drive["percent"])
            tk.Label(card, text=f'Свободно {fmt_bytes(drive["free"])}',
                     font=("Segoe UI", 8), bg=PANEL, fg=GREEN).pack(anchor="w")

            def choose(_event=None, d=drive):
                self.select_drive(d)
            for widget in (card, top, info):
                widget.bind("<Button-1>", choose)
            for child in top.winfo_children():
                child.bind("<Button-1>", choose)
            for child in info.winfo_children():
                child.bind("<Button-1>", choose)

        self.status_var.set(f'Список дисков обновлён · {time.strftime("%H:%M:%S")}')

    def _draw_bar(self, canvas, percent):
        canvas.delete("all")
        width = max(canvas.winfo_width(), 20)
        canvas.create_rectangle(0, 0, width, 7, fill="#26324a", outline="")
        canvas.create_rectangle(0, 0, width * percent / 100, 7,
                                fill=self._usage_color(percent), outline="")

    def _usage_color(self, percent):
        return GREEN if percent < 75 else ORANGE if percent < 90 else RED

    def select_drive(self, drive):
        self.cancel_scan(silent=True)
        self.selected_drive = drive
        self.current_path = drive["name"]
        self.path_var.set(f'{drive["name"]}  ·  {drive["device"]}')
        self.back_btn.configure(state="disabled")
        self.start_scan(self.current_path, drive_root=True)

    def start_scan(self, path, drive_root=False):
        self.cancel_scan(silent=True)
        self.current_path = path
        self.path_var.set(path)
        self.items = []
        self.render_items()
        self.progress.configure(value=0, maximum=100)
        self.status_var.set("Подготовка сканирования...")
        self.cancel_btn.configure(state="normal")
        self.scan_started = time.time()
        cancel_event = threading.Event()
        self.cancel_event = cancel_event

        def worker():
            def progress(done, total, current):
                self.events.put(("progress", done, total, current))
            items, error = scan_directory(path, cancel_event, progress)
            self.events.put(("complete", path, items, error, drive_root))

        self.scan_thread = threading.Thread(target=worker, daemon=True)
        self.scan_thread.start()

    def cancel_scan(self, silent=False):
        if self.cancel_event and self.scan_thread and self.scan_thread.is_alive():
            self.cancel_event.set()
            if not silent:
                self.status_var.set("Отмена сканирования...")
        self.cancel_btn.configure(state="disabled")

    def _poll_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    _, done, total, current = event
                    percent = done / total * 100 if total else 0
                    self.progress.configure(value=percent)
                    short_path = current if len(current) < 55 else "..." + current[-52:]
                    self.status_var.set(
                        f"Подсчёт папок: {done}/{total} · {short_path}")
                elif event[0] == "complete":
                    _, path, items, error, drive_root = event
                    if path != self.current_path:
                        continue
                    self.items = items
                    self.cancel_btn.configure(state="disabled")
                    self.progress.configure(value=100)
                    self.render_items()
                    elapsed = time.time() - self.scan_started
                    if error:
                        self.status_var.set(f"{error} · найдено элементов: {len(items)}")
                    else:
                        self.status_var.set(
                            f"Сканирование завершено за {elapsed:.1f} сек. · "
                            f"{len(items)} элементов")
                    self.draw_chart()
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def render_items(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        query = self.search_var.get().strip().lower()
        visible = [item for item in self.items
                   if query in item["name"].lower()]
        visible.sort(key=lambda item: (
            not item["is_dir"],
            -item["size"] if self.sort_by_size else item["name"].lower()
        ))
        total_size = sum(item["size"] for item in self.items)
        for item in visible:
            share = item["size"] / total_size * 100 if total_size else 0
            self.tree.insert("", "end", iid=item["path"],
                values=("Папка" if item["is_dir"] else "Файл",
                        item["name"], fmt_bytes(item["size"]), f"{share:.1f}%"))
        self.count_label.config(text=f"{len(visible)} из {len(self.items)}")

    def _shade(self, color, factor=0.62):
        color = color.lstrip("#")
        rgb = tuple(int(color[i:i+2], 16) for i in (0, 2, 4))
        return "#" + "".join(f"{max(0, min(255, int(v * factor))):02x}" for v in rgb)

    def draw_chart(self):
        for widget in self.legend.winfo_children():
            widget.destroy()
        ax = self.chart_axes
        ax.clear()
        ax.set_facecolor(PANEL)
        ax.set_xlim(-1.18, 1.18)
        ax.set_ylim(-1.18, 1.18)
        ax.set_zlim(-0.34, 0.72)
        ax.set_box_aspect((1.0, 1.0, 0.42))
        ax.view_init(elev=28, azim=-58)
        ax.set_axis_off()
        self.chart_slices = []
        self.chart_hover_index = None
        if not self.items:
            ax.text2D(0.5, 0.5, "Выберите диск", transform=ax.transAxes,
                     color=TEXT, ha="center", va="center", fontsize=11, weight="bold")
            self.chart_canvas.draw_idle()
            return
        sorted_items = sorted(self.items, key=lambda item: item["size"], reverse=True)
        total_items = sum(item["size"] for item in sorted_items)
        if total_items <= 0:
            ax.text2D(0.5, 0.5, "Пусто", transform=ax.transAxes,
                     color=MUTED, ha="center", va="center")
            self.chart_canvas.draw_idle()
            return
        palette = [ACCENT, GREEN, ORANGE, RED, "#b18cff", "#55c5d8",
                   "#e58bb5", "#a6c36f", "#d28c62", "#7793b8"]
        shown = sorted_items[:TOP_ITEMS]
        rest_size = sum(item["size"] for item in sorted_items[TOP_ITEMS:])
        slices = [(item["name"], item["size"], palette[i % len(palette)],
                   item.get("path"), item.get("is_dir", False))
                  for i, item in enumerate(shown)]
        chart_total = total_items
        if rest_size:
            slices.append(("Остальные", rest_size, "#596780", None, False))
        if self.selected_drive and self.current_path:
            drive_root = os.path.normcase(os.path.abspath(self.selected_drive["name"]))
            shown_path = os.path.normcase(os.path.abspath(self.current_path))
            if shown_path == drive_root:
                unaccounted = max(0, self.selected_drive["used"] - total_items)
                if unaccounted:
                    slices.append(("Системное / недоступно", unaccounted,
                                   "#596780", None, False))
                    chart_total += unaccounted
        self.chart_total = chart_total
        start_angle = 90.0
        for name, size, color, path, is_dir in slices:
            extent = size / chart_total * 360.0
            if extent <= 0:
                continue
            theta1, theta2 = start_angle - extent, start_angle
            self.chart_slices.append({
                "name": name, "size": size, "color": color, "path": path,
                "is_dir": is_dir, "theta1": theta1, "theta2": theta2,
                "mid": (theta1 + theta2) / 2.0, "lift": 0.0,
                "collection": None, "hit_path": None
            })
            start_angle = theta1
        self._render_chart()
        for name, size, color, _path, _is_dir in slices[:8]:
            row = tk.Frame(self.legend, bg=PANEL)
            row.pack(fill="x", pady=2)
            tk.Label(row, text="●", fg=color, bg=PANEL,
                     font=("Segoe UI", 9)).pack(side="left")
            label = name if len(name) <= 16 else name[:14] + "…"
            tk.Label(row, text=label, fg=TEXT, bg=PANEL,
                     font=("Segoe UI", 8)).pack(side="left", padx=(5, 0))
            tk.Label(row, text=fmt_bytes(size), fg=MUTED, bg=PANEL,
                     font=("Segoe UI", 8)).pack(side="right")

    def _slice_mesh(self, item, lift=0.0):
        """Create an extruded 3D pie slice with top, curved and radial walls."""
        radius = 1.0
        thickness = 0.22
        count = max(8, int((item["theta2"] - item["theta1"]) / 3.0) + 1)
        angles = [math.radians(item["theta1"] +
                   (item["theta2"] - item["theta1"]) * i / count)
                  for i in range(count + 1)]
        arc = [(radius * math.cos(a), radius * math.sin(a)) for a in angles]
        z0, z1 = lift - thickness, lift
        faces = []
        colors = []
        faces.append([(0.0, 0.0, z1)] + [(x, y, z1) for x, y in arc])
        colors.append(item["color"])
        side_color = self._shade(item["color"], 0.53)
        for i in range(count):
            x1, y1 = arc[i]
            x2, y2 = arc[i + 1]
            faces.append([(x1, y1, z0), (x2, y2, z0),
                          (x2, y2, z1), (x1, y1, z1)])
            colors.append(side_color)
        for x, y in (arc[0], arc[-1]):
            faces.append([(0.0, 0.0, z0), (x, y, z0),
                          (x, y, z1), (0.0, 0.0, z1)])
            colors.append(self._shade(item["color"], 0.42))
        return faces, colors

    def _render_chart(self):
        ax = self.chart_axes
        ax.clear()
        ax.set_facecolor(PANEL)
        ax.set_xlim(-1.18, 1.18)
        ax.set_ylim(-1.18, 1.18)
        ax.set_zlim(-0.34, 0.72)
        ax.set_box_aspect((1.0, 1.0, 0.42))
        ax.view_init(elev=28, azim=-58)
        ax.set_axis_off()
        for item in self.chart_slices:
            faces, colors = self._slice_mesh(item, item["lift"])
            collection = Poly3DCollection(
                faces, facecolors=colors, edgecolors=PANEL,
                linewidths=0.35, antialiased=True)
            ax.add_collection3d(collection)
            item["collection"] = collection
            self._update_slice_hit_path(item)
        ax.text2D(0.5, 0.47, fmt_bytes(self.chart_total),
                  transform=ax.transAxes, color=TEXT,
                  ha="center", va="center", fontsize=9, weight="bold",
                  bbox=dict(boxstyle="round,pad=0.45", facecolor=PANEL,
                            edgecolor=PANEL, alpha=0.96))
        self.chart_canvas.draw()

    def _update_slice_hit_path(self, item):
        count = max(8, int((item["theta2"] - item["theta1"]) / 3.0) + 1)
        angles = [math.radians(item["theta1"] +
                   (item["theta2"] - item["theta1"]) * i / count)
                  for i in range(count + 1)]
        points = [(0.0, 0.0, item["lift"])] + [
            (math.cos(a), math.sin(a), item["lift"]) for a in angles]
        projected = []
        matrix = self.chart_axes.get_proj()
        for x, y, z in points:
            px, py, _ = proj3d.proj_transform(x, y, z, matrix)
            projected.append(self.chart_axes.transData.transform((px, py)))
        item["hit_path"] = MplPath(projected)

    def _update_chart_positions(self):
        for item in self.chart_slices:
            faces, _colors = self._slice_mesh(item, item["lift"])
            item["collection"].set_verts(faces)
            self._update_slice_hit_path(item)
        self.chart_canvas.draw_idle()

    def on_chart_motion(self, event):
        if event.inaxes != self.chart_axes:
            self._animate_chart(None)
            return
        hit = None
        for index, item in enumerate(self.chart_slices):
            hit_path = item.get("hit_path")
            if hit_path is not None and hit_path.contains_point((event.x, event.y)):
                hit = index
                break
        if hit != self.chart_hover_index:
            self._animate_chart(hit)
        if hit is not None:
            item = self.chart_slices[hit]
            self.show_slice_info(item["name"], item["size"], item["is_dir"])

    def on_chart_click(self, event):
        if event.inaxes != self.chart_axes:
            return
        for item in self.chart_slices:
            hit_path = item.get("hit_path")
            if hit_path is not None and hit_path.contains_point((event.x, event.y)):
                self.open_chart_slice(item["path"], item["is_dir"])
                return

    def _animate_chart(self, target_index):
        if target_index == self.chart_hover_index:
            return
        self.chart_hover_index = target_index
        if self.chart_animation is not None:
            try:
                self.root.after_cancel(self.chart_animation)
            except tk.TclError:
                pass
            self.chart_animation = None

        starts = [item["lift"] for item in self.chart_slices]
        # Pure vertical lift: no radial offset, so the slice never slides sideways.
        targets = [0.24 if i == target_index else 0.0
                   for i in range(len(self.chart_slices))]
        duration_ms = 180
        frame_ms = 1000 / 60
        steps = max(1, round(duration_ms / frame_ms))

        def frame(step=1):
            t = min(1.0, step / steps)
            eased = t * t * (3.0 - 2.0 * t)
            for item, start, target in zip(self.chart_slices, starts, targets):
                item["lift"] = start + (target - start) * eased
            self._update_chart_positions()
            if step < steps:
                self.chart_animation = self.root.after(16, lambda: frame(step + 1))
            else:
                self.chart_animation = None

        frame()

    def show_slice_info(self, name, size, is_dir):
        kind = "Папка" if is_dir else "Файл / данные"
        self.status_var.set(f"{kind}: {name} · {fmt_bytes(size)}" +
                            (" · нажмите, чтобы открыть" if is_dir else ""))

    def on_chart_leave(self, _event=None):
        self._animate_chart(None)
        if self.current_path:
            self.status_var.set(self.current_path)

    def open_chart_slice(self, path, is_dir):
        if path and is_dir and os.path.isdir(path):
            self.back_btn.configure(state="normal")
            self.start_scan(path)

    def delete_selected(self):
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Ничего не выбрано", "Сначала выберите папку или файл в списке.")
            return
        path = selection[0]
        item = next((entry for entry in self.items if entry["path"] == path), None)
        if not item:
            return
        root_path = os.path.normcase(os.path.abspath(self.selected_drive["name"])) if self.selected_drive else None
        target = os.path.normcase(os.path.abspath(path))
        if not root_path or target == root_path or not target.startswith(root_path.rstrip("\\\\") + os.sep):
            messagebox.showerror("Удаление запрещено", "Нельзя удалить корень диска или объект вне выбранного диска.")
            return
        kind = "папку со всем содержимым" if item["is_dir"] else "файл"
        answer = messagebox.askyesno(
            "Подтверждение удаления",
            f"Удалить {kind}?\n\n{path}\n\nРазмер: {fmt_bytes(item['size'])}\n\nЭто действие нельзя отменить.")
        if not answer:
            return
        try:
            self.cancel_scan(silent=True)
            if item["is_dir"]:
                shutil.rmtree(path)
            else:
                os.remove(path)
            self.status_var.set(f"Удалено: {item['name']}")
            self.start_scan(self.current_path)
        except (PermissionError, OSError) as exc:
            messagebox.showerror("Не удалось удалить", str(exc))

    def open_selected_item(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        path = selection[0]
        item = next((entry for entry in self.items if entry["path"] == path), None)
        if item and item["is_dir"]:
            self.back_btn.configure(state="normal")
            self.start_scan(path)

    def go_back(self):
        if not self.current_path or not self.selected_drive:
            return
        root_path = os.path.normcase(os.path.abspath(self.selected_drive["name"]))
        current = os.path.normcase(os.path.abspath(self.current_path))
        if current == root_path:
            return
        parent = os.path.dirname(self.current_path.rstrip("\\/"))
        if not parent or len(parent) < len(root_path):
            parent = self.selected_drive["name"]
        self.start_scan(parent, drive_root=(os.path.normcase(os.path.abspath(parent)) == root_path))
        self.back_btn.configure(
            state="disabled" if os.path.normcase(os.path.abspath(parent)) == root_path
            else "normal")

    def open_in_explorer(self):
        if self.current_path and os.path.isdir(self.current_path):
            try:
                os.startfile(self.current_path)
            except OSError as exc:
                messagebox.showerror("Не удалось открыть папку", str(exc))

    def toggle_sort(self):
        self.sort_by_size = not self.sort_by_size
        self.sort_btn.configure(text="Размер ↓" if self.sort_by_size else "Имя ↑")
        self.render_items()

    def _auto_refresh(self):
        # Refresh drive capacity values without interrupting a folder scan.
        if not (self.scan_thread and self.scan_thread.is_alive()):
            previous = self.selected_drive["name"] if self.selected_drive else None
            self.refresh_drives()
            if previous:
                self.selected_drive = next(
                    (drive for drive in self.drives if drive["name"] == previous), None)
        self.root.after(AUTO_REFRESH_MS, self._auto_refresh)


if __name__ == "__main__":
    root = tk.Tk()
    app = DiskMonitor(root)
    root.mainloop()
