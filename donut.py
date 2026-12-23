import math
import tkinter as tk
import colorsys

# SPACE DONUT: вращающийся 3D-бублик из символов.
# Никаких сторонних библиотек: достаточно Python и tkinter.

WIDTH = 76
HEIGHT = 34
BG = "#080b16"
FONT = ("Consolas", 12, "bold")
CHARS = ".,-~:;=!*#$@"

class DonutApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DONUT.exe // 3D ASCII")
        self.root.geometry("980x570")
        self.root.minsize(760, 460)
        self.root.configure(bg=BG)

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=24, pady=(18, 4))
        tk.Label(
            header, text="DONUT.exe", font=("Segoe UI", 20, "bold"),
            fg="#f2f5ff", bg=BG
        ).pack(side="left")
        tk.Label(
            header, text="REAL-TIME ASCII 3D  /  COLOR ENGINE",
            font=("Consolas", 9), fg="#7383aa", bg=BG
        ).pack(side="right", pady=9)

        self.canvas = tk.Canvas(
            root, bg=BG, highlightthickness=1,
            highlightbackground="#202a45"
        )
        self.canvas.pack(fill="both", expand=True, padx=24, pady=12)

        footer = tk.Frame(root, bg=BG)
        footer.pack(fill="x", padx=26, pady=(0, 16))
        tk.Label(
            footer, text="●  ROTATING TORUS", fg="#55e6b0",
            bg=BG, font=("Consolas", 9, "bold")
        ).pack(side="left")
        tk.Label(
            footer, text="ESC  ·  CLOSE",
            fg="#657394", bg=BG, font=("Consolas", 9)
        ).pack(side="right")

        self.angle_a = 0.0
        self.angle_b = 0.0
        self.items = []
        self.root.bind("<Escape>", lambda _event: self.root.destroy())
        self.root.bind("<Configure>", self.on_resize)
        self.root.after(100, self.animate)

    def on_resize(self, _event=None):
        # The drawing is scaled to the current window on each frame.
        pass

    def render(self):
        w = max(self.canvas.winfo_width(), 500)
        h = max(self.canvas.winfo_height(), 300)
        cell_w = max(8, min(13, w / WIDTH))
        cell_h = cell_w * 1.72
        cols = max(40, min(110, int(w / cell_w)))
        rows = max(18, min(48, int(h / cell_h)))

        zbuffer = [-1e9] * (cols * rows)
        output = [[" "] * cols for _ in range(rows)]
        colors = [[BG] * cols for _ in range(rows)]

        A, B = self.angle_a, self.angle_b
        sinA, cosA = math.sin(A), math.cos(A)
        sinB, cosB = math.sin(B), math.cos(B)

        # Parametric torus, projected with a simple perspective camera.
        for theta_i in range(0, 628, 7):
            theta = theta_i / 100
            ct, st = math.cos(theta), math.sin(theta)
            for phi_i in range(0, 628, 3):
                phi = phi_i / 100
                cp, sp = math.cos(phi), math.sin(phi)

                circle_x = 2 + ct
                circle_y = st

                x = circle_x * (cosB * cp + sinA * sinB * sp) - circle_y * cosA * sinB
                y = circle_x * (sinB * cp - sinA * cosB * sp) + circle_y * cosA * cosB
                z = cosA * circle_x * sp + circle_y * sinA
                depth = 1 / (z + 5)

                xp = int(cols / 2 + cols * 0.34 * depth * x)
                yp = int(rows / 2 - rows * 0.72 * depth * y)

                if 0 <= xp < cols and 0 <= yp < rows:
                    # Surface normal dotted with a moving light source.
                    nx = ct * (cosB * cp + sinA * sinB * sp) - st * cosA * sinB
                    ny = ct * (sinB * cp - sinA * cosB * sp) + st * cosA * cosB
                    nz = ct * cosA * sp + st * sinA
                    light = nx * 0.0 + ny * -0.7 + nz * -0.7
                    light = max(0.0, min(1.0, light * 0.8 + 0.22))

                    index = int(light * (len(CHARS) - 1))
                    if depth > zbuffer[yp * cols + xp]:
                        zbuffer[yp * cols + xp] = depth
                        output[yp][xp] = CHARS[index]
                        hue = (0.55 + theta / (2 * math.pi) * 0.32 + phi / (2 * math.pi) * 0.18 + A * 0.08) % 1.0
                        saturation = 0.72 + 0.25 * light
                        value = 0.48 + 0.52 * light
                        r, g, b = colorsys.hsv_to_rgb(hue, saturation, value)
                        colors[yp][xp] = f"#{int(r*255):02x}{int(g*255):02x}{int(b*255):02x}"

        # Create text cells once, then update them for smooth animation.
        if not self.items or len(self.items) != rows or len(self.items[0]) != cols:
            self.canvas.delete("all")
            self.items = []
            total_w = cols * cell_w
            total_h = rows * cell_h
            x0 = (w - total_w) / 2 + cell_w / 2
            y0 = (h - total_h) / 2 + cell_h / 2
            for row in range(rows):
                line = []
                for col in range(cols):
                    item = self.canvas.create_text(
                        x0 + col * cell_w, y0 + row * cell_h,
                        text=" ", fill=BG, font=FONT, anchor="center"
                    )
                    line.append(item)
                self.items.append(line)

        for row in range(rows):
            for col in range(cols):
                self.canvas.itemconfigure(
                    self.items[row][col],
                    text=output[row][col],
                    fill=colors[row][col]
                )

    def animate(self):
        if not self.root.winfo_exists():
            return
        self.render()
        self.angle_a += 0.045
        self.angle_b += 0.025
        self.root.after(45, self.animate)


if __name__ == "__main__":
    window = tk.Tk()
    DonutApp(window)
    window.mainloop()
