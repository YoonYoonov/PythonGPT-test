import csv
import os
import shutil
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from collections import deque

import psutil

# AFTERPULSE: lightweight desktop hardware overlay.
# FPS capture uses Intel PresentMon (optional). NVIDIA telemetry uses nvidia-smi.

BG = "#10141d"
PANEL = "#171e2b"
EDGE = "#2a3548"
WHITE = "#e8edf7"
MUTED = "#8996aa"
CYAN = "#63d9ff"
GREEN = "#73e0a1"
ORANGE = "#ffbd69"
RED = "#ff667a"
FONT = ("Segoe UI", 9)
MONO = ("Consolas", 10, "bold")


def fmt_bytes(value):
    value = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
        value /= 1024


class HardwareOverlay:
    def __init__(self, root):
        self.root = root
        root.title("AFTERPULSE // Performance Overlay")
        root.geometry("370x570+40+50")
        root.resizable(False, True)
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.94)

        self.running = True
        self.presentmon = None
        self.presentmon_process = None
        self.csv_path = os.path.join(tempfile.gettempdir(), "afterpulse_fps.csv")
        self.last_csv_position = 0
        self.frame_times = deque()
        self.last_net = psutil.net_io_counters()
        self.last_net_time = time.time()
        self.drag_offset = (0, 0)

        self._build_ui()
        self._find_presentmon()
        self.update_stats()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _e: self.close())

    def _build_ui(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=15, pady=(12, 8))
        tk.Label(header, text="AFTERPULSE", bg=BG, fg=WHITE,
                 font=("Segoe UI", 15, "bold")).pack(side="left")
        tk.Label(header, text="HARDWARE OSD", bg=BG, fg=CYAN,
                 font=("Consolas", 8, "bold")).pack(side="right", pady=7)

        self.fps_value = self._metric("FPS", " -- ", CYAN)
        self._separator()
        self.cpu_value = self._metric("CPU LOAD", "-- %", GREEN)
        self.cpu_temp_value = self._metric("CPU TEMP", "-- °C", ORANGE)
        self.ram_value = self._metric("MEMORY", "-- / --", WHITE)
        self.gpu_value = self._metric("GPU LOAD", "-- %", CYAN)
        self.gpu_temp_value = self._metric("GPU TEMP", "-- °C", ORANGE)
        self.vram_value = self._metric("VRAM", "-- / --", WHITE)
        self.disk_value = self._metric("SYSTEM DRIVE", "--", WHITE)
        self.net_value = self._metric("NETWORK", "↓ --  ↑ --", MUTED)

        self.status = tk.Label(self.root, text="● LIVE  ·  DRAG TO MOVE",
            bg=BG, fg=GREEN, font=("Consolas", 8, "bold"), anchor="w")
        self.status.pack(fill="x", padx=16, pady=(8, 2))

        controls = tk.Frame(self.root, bg=PANEL, highlightthickness=1,
                            highlightbackground=EDGE)
        controls.pack(fill="x", padx=12, pady=(5, 12))
        tk.Label(controls, text="FPS SOURCE  ·  PRESENTMON",
                 bg=PANEL, fg=MUTED, font=("Consolas", 8, "bold")).pack(
                     anchor="w", padx=10, pady=(8, 3))
        row = tk.Frame(controls, bg=PANEL)
        row.pack(fill="x", padx=8, pady=(0, 7))
        self.selected_process = tk.StringVar(value="Выбери процесс игры…")
        self.process_display = tk.Label(row, textvariable=self.selected_process,
            bg="#0e131c", fg=WHITE, anchor="w", font=("Consolas", 9),
            padx=7, pady=5)
        self.process_display.pack(side="left", fill="x", expand=True)
        tk.Button(row, text="▾", command=self.choose_process,
            bg="#26384b", fg=CYAN, activebackground="#344c65",
            activeforeground=WHITE, relief="flat", bd=0,
            font=("Consolas", 10, "bold"), padx=10, cursor="hand2").pack(
                side="left", padx=(4, 0), ipady=1)
        self.fps_button = tk.Button(row, text="START", command=self.toggle_fps,
            bg="#26384b", fg=CYAN, activebackground="#344c65",
            activeforeground=WHITE, relief="flat", bd=0,
            font=("Consolas", 8, "bold"), padx=9, cursor="hand2")
        self.fps_button.pack(side="left", padx=(6, 0), ipady=4)
        self.path_label = tk.Label(controls, text="PresentMon: not found",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w")
        self.path_label.pack(fill="x", padx=10, pady=(0, 7))
        tk.Button(controls, text="Choose FPS capture backend…",
            command=self.choose_presentmon, bg=PANEL, fg=MUTED,
            activebackground=PANEL, activeforeground=WHITE,
            relief="flat", bd=0, font=("Segoe UI", 8),
            cursor="hand2").pack(anchor="w", padx=8, pady=(0, 5))

        # Drag the overlay by grabbing any non-button area.
        for widget in (header, self.status):
            widget.bind("<ButtonPress-1>", self.start_drag)
            widget.bind("<B1-Motion>", self.drag)

    def _metric(self, label, initial, color):
        frame = tk.Frame(self.root, bg=PANEL, highlightthickness=1,
                         highlightbackground=EDGE)
        frame.pack(fill="x", padx=12, pady=2)
        tk.Label(frame, text=label, bg=PANEL, fg=MUTED,
                 font=("Consolas", 8, "bold")).pack(side="left", padx=10, pady=6)
        value = tk.Label(frame, text=initial, bg=PANEL, fg=color,
                         font=MONO)
        value.pack(side="right", padx=10, pady=5)
        return value

    def _separator(self):
        tk.Frame(self.root, bg=EDGE, height=1).pack(fill="x", padx=14, pady=4)

    def start_drag(self, event):
        self.drag_offset = (event.x_root - self.root.winfo_x(),
                            event.y_root - self.root.winfo_y())

    def drag(self, event):
        x = event.x_root - self.drag_offset[0]
        y = event.y_root - self.drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def _find_presentmon(self):
        found = shutil.which("PresentMon.exe") or shutil.which("PresentMon")
        if found:
            self.presentmon = found
            self.path_label.config(text=f"PresentMon: {os.path.basename(found)}")
        else:
            self.path_label.config(text="PresentMon: optional, select the .exe below")

    def choose_presentmon(self):
        path = filedialog.askopenfilename(
            title="Select PresentMon executable",
            filetypes=[("PresentMon", "PresentMon.exe"), ("Executables", "*.exe")]
        )
        if path:
            self.presentmon = path
            self.path_label.config(text=f"PresentMon: {os.path.basename(path)}")

    def choose_process(self):
        """Show running apps with their window captions, executable and PID."""
        picker = tk.Toplevel(self.root)
        picker.title("Выбор игры или процесса")
        picker.geometry("620x470")
        picker.configure(bg=BG)
        picker.transient(self.root)
        picker.grab_set()

        tk.Label(picker, text="ЗАПУЩЕННЫЕ ПРОЦЕССЫ",
                 bg=BG, fg=WHITE, font=("Segoe UI", 13, "bold")).pack(
                     anchor="w", padx=14, pady=(12, 4))
        tk.Label(picker, text="Выбери приложение по названию окна. Можно выбрать и процесс без окна.",
                 bg=BG, fg=MUTED, font=FONT).pack(anchor="w", padx=14, pady=(0, 9))

        search = tk.Entry(picker, bg="#0e131c", fg=WHITE,
                          insertbackground=WHITE, relief="flat", font=FONT)
        search.pack(fill="x", padx=14, pady=(0, 8), ipady=6)

        list_frame = tk.Frame(picker, bg=BG)
        list_frame.pack(fill="both", expand=True, padx=14)
        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side="right", fill="y")
        listing = tk.Listbox(list_frame, bg=PANEL, fg=WHITE,
            selectbackground="#294c68", selectforeground=WHITE,
            font=("Consolas", 9), relief="flat",
            yscrollcommand=scrollbar.set, activestyle="none")
        listing.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=listing.yview)

        # Map visible top-level Windows window titles to process IDs.
        window_titles = {}
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                enum_callback_type = ctypes.WINFUNCTYPE(
                    ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
                def enum_windows(hwnd, _lparam):
                    if user32.IsWindowVisible(hwnd):
                        length = user32.GetWindowTextLengthW(hwnd)
                        if length:
                            buff = ctypes.create_unicode_buffer(length + 1)
                            user32.GetWindowTextW(hwnd, buff, length + 1)
                            pid = wintypes.DWORD()
                            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                            title = buff.value.strip()
                            if title:
                                window_titles.setdefault(pid.value, []).append(title)
                    return True
                callback = enum_callback_type(enum_windows)
                user32.EnumWindows(callback, 0)
            except Exception:
                window_titles = {}

        processes = []
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                info = proc.info
                pid = info.get("pid")
                name = info.get("name") or "unknown"
                exe = os.path.basename(info.get("exe") or name)
                titles = window_titles.get(pid, [])
                caption = " | ".join(titles[:2]) if titles else "(без окна)"
                processes.append({
                    "pid": pid, "name": name, "exe": exe,
                    "caption": caption,
                    "display": f"{caption}   [{exe} | PID {pid}]"
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        processes.sort(key=lambda p: (p["caption"].startswith("(без окна)"),
                                      p["caption"].lower(), p["name"].lower()))

        visible = []
        def refill(*_):
            query = search.get().strip().lower()
            listing.delete(0, "end")
            visible.clear()
            for item in processes:
                haystack = f'{item["caption"]} {item["exe"]} {item["name"]} {item["pid"]}'.lower()
                if query in haystack:
                    visible.append(item)
                    listing.insert("end", item["display"])
        refill()
        search.bind("<KeyRelease>", refill)

        def select(_event=None):
            selection = listing.curselection()
            if not selection:
                return
            item = visible[selection[0]]
            self.selected_process.set(f'{item["exe"]}  ·  PID {item["pid"]}')
            self.selected_process_name = item["name"]
            picker.destroy()

        listing.bind("<Double-Button-1>", select)
        buttons = tk.Frame(picker, bg=BG)
        buttons.pack(fill="x", padx=14, pady=12)
        tk.Button(buttons, text="Обновить список", command=lambda: refresh_list(),
            bg="#26384b", fg=WHITE, relief="flat", bd=0,
            padx=12, pady=7).pack(side="left")
        tk.Button(buttons, text="Выбрать процесс", command=select,
            bg="#244b45", fg=GREEN, relief="flat", bd=0,
            padx=12, pady=7).pack(side="right")

        def refresh_list():
            # Reopen picker to rebuild window-title and process snapshots.
            picker.destroy()
            self.choose_process()

    def toggle_fps(self):
        if self.presentmon_process and self.presentmon_process.poll() is None:
            self.presentmon_process.terminate()
            self.presentmon_process = None
            self.fps_button.config(text="START")
            self.status.config(text="● LIVE  ·  FPS CAPTURE STOPPED", fg=GREEN)
            return

        if not self.presentmon or not os.path.isfile(self.presentmon):
            messagebox.showinfo(
                "PresentMon required",
                "FPS capture needs Intel PresentMon. Download it from "
                "github.com/GameTechDev/PresentMon, then choose PresentMon.exe."
            )
            return

        process_name = getattr(self, "selected_process_name", "")
        if not process_name:
            messagebox.showwarning("Процесс не выбран", "Открой список и выбери игру или приложение.")
            return

        try:
            if os.path.exists(self.csv_path):
                os.remove(self.csv_path)
            self.last_csv_position = 0
            self.frame_times.clear()
            command = [
                self.presentmon, "--process_name", process_name,
                "--output_file", self.csv_path
            ]
            self.presentmon_process = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            self.fps_button.config(text="STOP")
            self.status.config(text=f"● CAPTURING  ·  {process_name}", fg=CYAN)
        except Exception as exc:
            messagebox.showerror("PresentMon error", str(exc))

    def read_fps(self):
        if not os.path.exists(self.csv_path):
            return
        try:
            with open(self.csv_path, "r", encoding="utf-8-sig", errors="replace", newline="") as file:
                rows = list(csv.DictReader(file))
            if not rows:
                return
            # Use the most recent frame samples; the CSV is rewritten/read as a
            # whole so the header is never mistaken for a data row on later polls.
            samples = []
            for row in rows[-120:]:
                raw = (row.get("MsBetweenPresents") or row.get("msBetweenPresents")
                       or row.get("MsBetweenDisplayChange") or "")
                try:
                    ms = float(raw)
                    if 0.1 < ms < 1000:
                        samples.append(ms)
                except (TypeError, ValueError):
                    continue
            if samples:
                avg = sum(samples) / len(samples)
                fps = 1000 / avg if avg else 0
                self.fps_value.config(text=f"{fps:5.0f}")
        except (OSError, PermissionError):
            pass

    def read_nvidia(self):
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=1.2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            if result.returncode == 0 and result.stdout.strip():
                parts = [p.strip() for p in result.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 4:
                    load, temp, used, total = map(float, parts[:4])
                    self.gpu_value.config(text=f"{load:.0f} %")
                    self.gpu_temp_value.config(text=f"{temp:.0f} °C")
                    self.vram_value.config(text=f"{fmt_bytes(used*1024**2)} / {fmt_bytes(total*1024**2)}")
                    return
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        self.gpu_value.config(text="N/A")
        self.gpu_temp_value.config(text="N/A")
        self.vram_value.config(text="N/A")

    def update_stats(self):
        if not self.running:
            return
        try:
            self.cpu_value.config(text=f"{psutil.cpu_percent(interval=None):.0f} %")
            mem = psutil.virtual_memory()
            self.ram_value.config(text=f"{fmt_bytes(mem.used)} / {fmt_bytes(mem.total)}")
            try:
                temps = psutil.sensors_temperatures()
                cpu_temp = next((entry.current for entries in temps.values()
                                 for entry in entries if entry.current), None)
                self.cpu_temp_value.config(text=f"{cpu_temp:.0f} °C" if cpu_temp else "N/A")
            except (AttributeError, OSError):
                self.cpu_temp_value.config(text="N/A")

            root = os.environ.get("SystemDrive", "C:") + "\\"
            disk = psutil.disk_usage(root)
            self.disk_value.config(text=f"{fmt_bytes(disk.free)} FREE  ·  {disk.percent:.0f}% USED")

            current = psutil.net_io_counters()
            now = time.time()
            elapsed = max(now - self.last_net_time, 0.001)
            down = (current.bytes_recv - self.last_net.bytes_recv) / elapsed
            up = (current.bytes_sent - self.last_net.bytes_sent) / elapsed
            self.net_value.config(text=f"↓ {fmt_bytes(down)}/s  ↑ {fmt_bytes(up)}/s")
            self.last_net, self.last_net_time = current, now

            self.read_nvidia()
            self.read_fps()
        except Exception as exc:
            self.status.config(text=f"● SENSOR ERROR  ·  {exc}", fg=RED)
        self.root.after(1000, self.update_stats)

    def close(self):
        self.running = False
        if self.presentmon_process and self.presentmon_process.poll() is None:
            self.presentmon_process.terminate()
        self.root.destroy()


if __name__ == "__main__":
    psutil.cpu_percent(interval=None)
    app_root = tk.Tk()
    app = HardwareOverlay(app_root)
    app_root.mainloop()
