import tkinter as tk
from tkinter import ttk
import psutil
import platform
import time

BG = "#0b1020"
PANEL = "#141c2f"
PANEL_HOVER = "#1a2740"
TEXT = "#edf2ff"
MUTED = "#8995ad"
ACCENT = "#7c9cff"
GREEN = "#45d6a0"
ORANGE = "#ffbd69"
RED = "#ff6b7a"

def fmt_bytes(value):
    units = ("Б", "КБ", "МБ", "ГБ", "ТБ", "ПБ")
    size = float(value)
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

class DiskCard(tk.Frame):
    def __init__(self, master, drive):
        super().__init__(master, bg=PANEL, highlightthickness=1,
                         highlightbackground="#24314b")
        self.pack(fill="x", padx=2, pady=7)
        self.configure(padx=18, pady=15)

        top = tk.Frame(self, bg=PANEL)
        top.pack(fill="x")

        icon = tk.Canvas(top, width=42, height=42, bg=PANEL,
                         highlightthickness=0)
        icon.pack(side="left", padx=(0, 13))
        icon.create_rounded = None
        icon.create_rectangle(5, 9, 37, 33, fill="#263958",
                              outline="#40577e", width=1)
        icon.create_line(10, 15, 32, 15, fill=ACCENT, width=2)
        icon.create_oval(28, 25, 32, 29, fill=GREEN, outline="")
        icon.create_line(10, 27, 22, 27, fill="#7085aa", width=2)

        info = tk.Frame(top, bg=PANEL)
        info.pack(side="left", fill="x", expand=True)
        self.name_label = tk.Label(info, text=drive["name"],
            font=("Segoe UI", 13, "bold"), bg=PANEL, fg=TEXT)
        self.name_label.pack(anchor="w")
        self.sub_label = tk.Label(info, text=f'{drive["device"]}  •  {drive["fstype"]}',
            font=("Segoe UI", 9), bg=PANEL, fg=MUTED)
        self.sub_label.pack(anchor="w", pady=(3, 0))

        self.percent_label = tk.Label(top, text="", font=("Segoe UI", 15, "bold"),
                                      bg=PANEL, fg=ACCENT)
        self.percent_label.pack(side="right", padx=(8, 0))

        self.bar = tk.Canvas(self, height=8, bg="#26324a",
                             highlightthickness=0)
        self.bar.pack(fill="x", pady=(17, 12))

        bottom = tk.Frame(self, bg=PANEL)
        bottom.pack(fill="x")
        self.used_label = tk.Label(bottom, text="", font=("Segoe UI", 9),
                                   bg=PANEL, fg=TEXT)
        self.used_label.pack(side="left")
        self.free_label = tk.Label(bottom, text="", font=("Segoe UI", 9),
                                   bg=PANEL, fg=GREEN)
        self.free_label.pack(side="right")
        self.update_drive(drive)

    def update_drive(self, drive):
        percent = drive["percent"]
        self.percent_label.config(text=f"{percent:.0f}%")
        self.used_label.config(text=f'Занято: {fmt_bytes(drive["used"])} из {fmt_bytes(drive["total"])}')
        self.free_label.config(text=f'Свободно: {fmt_bytes(drive["free"])}')
        self.bar.delete("all")
        width = max(self.bar.winfo_width(), 300)
        self.bar.create_rectangle(0, 0, width, 8, fill="#26324a", outline="")
        color = GREEN if percent < 75 else ORANGE if percent < 90 else RED
        self.bar.create_rectangle(0, 0, width * percent / 100, 8,
                                  fill=color, outline="")
        self.bar.bind("<Configure>", lambda _e: self._redraw(percent, color))

    def _redraw(self, percent, color):
        width = self.bar.winfo_width()
        self.bar.delete("all")
        self.bar.create_rectangle(0, 0, width, 8, fill="#26324a", outline="")
        self.bar.create_rectangle(0, 0, width * percent / 100, 8,
                                  fill=color, outline="")

class DiskMonitor:
    def __init__(self, root):
        self.root = root
        root.title("SPACE // Диски")
        root.geometry("720x650")
        root.minsize(520, 420)
        root.configure(bg=BG)

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=28, pady=(25, 18))
        title_area = tk.Frame(header, bg=BG)
        title_area.pack(side="left")
        tk.Label(title_area, text="SPACE", font=("Segoe UI", 22, "bold"),
                 bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(title_area, text="МОНИТОРИНГ ХРАНИЛИЩА",
                 font=("Segoe UI", 8, "bold"), bg=BG, fg=ACCENT).pack(anchor="w")

        self.refresh_btn = tk.Button(header, text="↻  Обновить",
            command=self.refresh, font=("Segoe UI", 10, "bold"),
            bg="#263958", fg=TEXT, activebackground="#354b70",
            activeforeground=TEXT, relief="flat", bd=0, padx=16, pady=9,
            cursor="hand2")
        self.refresh_btn.pack(side="right", pady=5)

        self.summary = tk.Frame(root, bg=PANEL, padx=18, pady=15,
                                highlightthickness=1, highlightbackground="#24314b")
        self.summary.pack(fill="x", padx=28, pady=(0, 14))
        self.summary_text = tk.Label(self.summary, text="Сканирование дисков...",
            font=("Segoe UI", 11), bg=PANEL, fg=TEXT)
        self.summary_text.pack(anchor="w")
        self.summary_sub = tk.Label(self.summary, text="",
            font=("Segoe UI", 9), bg=PANEL, fg=MUTED)
        self.summary_sub.pack(anchor="w", pady=(4, 0))

        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(root, orient="vertical", command=self.canvas.yview)
        self.list_frame = tk.Frame(self.canvas, bg=BG)
        self.list_frame.bind("<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.window_id = self.canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.canvas.bind("<Configure>",
            lambda e: self.canvas.itemconfigure(self.window_id, width=e.width))
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True, padx=(26, 0))
        scrollbar.pack(side="right", fill="y", padx=(0, 24))

        self.footer = tk.Label(root, text="АВТООБНОВЛЕНИЕ • КАЖДЫЕ 10 СЕКУНД",
            font=("Segoe UI", 8), bg=BG, fg="#596780")
        self.footer.pack(pady=(8, 15))
        self.refresh()
        self.schedule_refresh()

    def refresh(self):
        drives = get_drives()
        for widget in self.list_frame.winfo_children():
            widget.destroy()

        if not drives:
            tk.Label(self.list_frame, text="Подключённые диски не найдены",
                     font=("Segoe UI", 11), bg=BG, fg=MUTED).pack(pady=30)
            self.summary_text.config(text="Нет доступных дисков")
            self.summary_sub.config(text="Проверьте подключение накопителей")
            return

        total = sum(d["total"] for d in drives)
        free = sum(d["free"] for d in drives)
        used = total - free
        self.summary_text.config(text=f'{len(drives)}  ДИСК(А)  •  {fmt_bytes(total)} ВСЕГО')
        self.summary_sub.config(text=f'Свободно {fmt_bytes(free)}     ·     Занято {fmt_bytes(used)}')

        for drive in drives:
            DiskCard(self.list_frame, drive)

        self.footer.config(text=f"ОБНОВЛЕНО В {time.strftime('%H:%M:%S')}  •  АВТООБНОВЛЕНИЕ КАЖДЫЕ 10 СЕКУНД")

    def schedule_refresh(self):
        self.root.after(10000, self._auto_refresh)

    def _auto_refresh(self):
        self.refresh()
        self.schedule_refresh()

if __name__ == "__main__":
    root = tk.Tk()
    app = DiskMonitor(root)
    root.mainloop()
