# -*- coding: utf-8 -*-
"""Зимний рабочий стол в стиле macOS для Windows.

Что делает: ставит свои обои, прячет панель задач, добавляет верхнюю панель,
док, снег и снегоуборщики. При выходе всё возвращается как было.
Запуск: двойной клик (нужен Python 3).
Выход: меню со снежинкой -> «Выход» или Ctrl+Alt+Q.
"""
import ctypes
import json
import math
import os
import random
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
import webbrowser

# ---------- НАСТРОЙКИ (можно менять) ----------
SNOWFLAKES = 250          # сколько снежинок
PLOWS = 2                 # сколько снегоуборщиков
MAX_SNOW = 260            # максимальная высота сугроба, пиксели
SNOW_GROW = 9.0           # как быстро растут сугробы
CHANGE_WALLPAPER = True   # ставить свои обои
HIDE_TASKBAR = True       # прятать панель задач Windows
GLASS = 35                # стекло: 0 - прозрачное, 100 - матовое
AUTOHIDE = True           # док опускается, когда им не пользуются
# ----------------------------------------------

WIN = sys.platform == "win32"
KEY = "#010203"           # этот цвет становится прозрачным
STEP = 8                  # ширина одного столбика сугроба
BAR = 28                  # высота верхней панели
DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "MacZima")
STATE = os.path.join(DATA, "state.json")
WALL = os.path.join(DATA, "wallpaper.bmp")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

if WIN:
    import winreg
    from ctypes import wintypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetParent.restype = wintypes.HWND
    user32.GetForegroundWindow.restype = wintypes.HWND

    class APPBARDATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                    ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                    ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


def rounded(canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def panel(root, x, y, w, h, bg):
    """Окно без рамки поверх всех окон."""
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{w}x{h}+{x}+{y}")
    c = tk.Canvas(win, width=w, height=h, bg=bg, highlightthickness=0)
    c.pack()
    return win, c


def open_app(target):
    try:
        if target.startswith("hwnd:"):
            show_window(int(target[5:].split("|")[0]))
        elif target.startswith("http"):
            webbrowser.open(target)
        elif target.startswith("shell:"):
            subprocess.Popen(["explorer.exe", target])
        elif WIN:
            os.startfile(target)
    except Exception as e:
        print("Не получилось открыть:", e)


class Snow:
    def __init__(self, canvas, w, h):
        self.c, self.w, self.h = canvas, w, h
        self.cols = w // STEP + 2
        # сугробы есть сразу, а не только через несколько минут
        self.depth = [90 + 35 * math.sin(i / 11) + 20 * math.sin(i / 4.3)
                      for i in range(self.cols)]
        self.drift = canvas.create_polygon(0, h, w, h, w, h, fill="#f4f8ff",
                                           outline="#c9dcf5", width=2)
        self.flakes = []
        for _ in range(SNOWFLAKES):
            r = random.choice([1, 2, 2, 3, 3, 4])
            x, y = random.uniform(0, w), random.uniform(0, h)
            item = canvas.create_oval(x - r, y - r, x + r, y + r,
                                      fill="white", outline="#cfe0f7")
            self.flakes.append([item, x, y, r, random.uniform(0, 6.28)])

    def update(self, t):
        for f in self.flakes:
            item, x, y, r, phase = f
            y += 0.6 + r * 0.45
            x = (x + math.sin(t * 1.3 + phase) * 0.8) % self.w
            col = min(self.cols - 1, int(x // STEP))
            if y >= self.h - self.depth[col]:
                for i in range(col - 2, col + 3):
                    if 0 <= i < self.cols:
                        add = SNOW_GROW * r / 3 / (1 + abs(i - col))
                        self.depth[i] = min(MAX_SNOW, self.depth[i] + add)
                x, y = random.uniform(0, self.w), random.uniform(-60, 0)
            f[1], f[2] = x, y
            self.c.coords(item, x - r, y - r, x + r, y + r)

        # сглаживаем сугробы, чтобы были мягкими
        d = self.depth
        for i in range(1, self.cols - 1):
            d[i] += ((d[i - 1] + d[i + 1]) / 2 - d[i]) * 0.12

        pts = [0, self.h]
        for i, v in enumerate(d):
            pts += [i * STEP, self.h - v]
        pts += [self.w + STEP, self.h]
        self.c.coords(self.drift, *pts)


class Plow:
    """Снегоуборщик: едет и сгребает снег перед собой."""

    def __init__(self, canvas, snow, x, direction, color):
        self.c, self.snow = canvas, snow
        self.x, self.dir, self.color = x, direction, color
        self.speed = random.uniform(2.0, 3.2)
        self.tag = f"plow{id(self)}"
        self.draw()

    def shape(self, kind, pts, **kw):
        # рисуем относительно центра, при езде влево отражаем
        out = []
        for i in range(0, len(pts), 2):
            out += [self.x + pts[i] * self.dir, self.snow.h + pts[i + 1]]
        getattr(self.c, "create_" + kind)(*out, tags=self.tag, **kw)

    def draw(self):
        self.c.delete(self.tag)
        line = "#333333"
        # кузов и кабина
        self.shape("polygon", [-40, -14, -40, -34, -2, -34, -2, -14],
                   fill=self.color, outline=line)
        self.shape("polygon", [-2, -14, -2, -48, 20, -48, 30, -30, 30, -14],
                   fill=self.color, outline=line)
        self.shape("polygon", [3, -43, 18, -43, 25, -31, 3, -31],
                   fill="#aee1ff", outline=line)
        # отвал (лопата)
        self.shape("line", [30, -18, 41, -14], fill=line, width=4)
        self.shape("polygon", [38, -32, 46, -30, 52, -2, 41, -2],
                   fill="#ff8c1a", outline=line)
        # колёса
        for wx in (-28, 17):
            self.shape("oval", [wx - 10, -20, wx + 10, 0], fill="#222222")
            self.shape("oval", [wx - 4, -14, wx + 4, -6], fill="#bbbbbb")
        # мигалка
        on = int(time.time() * 5) % 2 == 0
        self.shape("oval", [4, -56, 14, -48],
                   fill="#ffd400" if on else "#8a6d00", outline=line)

    def update(self):
        self.x += self.speed * self.dir
        if self.x > self.snow.w + 80:
            self.dir = -1
        elif self.x < -80:
            self.dir = 1

        d, n = self.snow.depth, self.snow.cols
        blade = int((self.x + 46 * self.dir) // STEP)
        ahead = blade + 2 * self.dir
        carried = 0.0
        for k in range(12):                 # всё под машиной расчищаем
            i = blade - k * self.dir
            if 0 <= i < n and d[i] > 30:
                carried += d[i] - 30
                d[i] = 30
        if 0 <= ahead < n:                  # и сдвигаем кучу вперёд
            d[ahead] = min(MAX_SNOW, d[ahead] + carried * 0.7)
        self.draw()


# ---------- обои ----------
def make_wallpaper(path, w, h):
    """Рисует свои обои (закат и горы) и сохраняет в BMP."""
    def mix(a, b, t):
        return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

    def px(c):
        return bytes((c[2], c[1], c[0]))

    sky = [(0.0, (24, 22, 70)), (0.45, (108, 70, 150)),
           (0.7, (236, 130, 140)), (1.0, (255, 196, 140))]
    rows = []
    for y in range(h):
        t = y / h
        for (t1, c1), (t2, c2) in zip(sky, sky[1:]):
            if t1 <= t <= t2:
                rows.append(bytearray(px(mix(c1, c2, (t - t1) / (t2 - t1))) * w))
                break
    hills = [(0.60, 0.10, (120, 90, 160)), (0.70, 0.09, (70, 70, 140)),
             (0.80, 0.07, (40, 52, 105)), (0.90, 0.05, (22, 32, 72))]
    for n, (base, amp, color) in enumerate(hills):
        pixel = px(color)
        for x in range(w):
            u = x / w * 6.28
            wave = math.sin(u * 1.3 + n * 2) * 0.6 + math.sin(u * 3.1 + n * 5) * 0.4
            for y in range(int(h * (base + amp * wave)), h):
                rows[y][x * 3:x * 3 + 3] = pixel
    pad = b"\0" * (-w * 3 % 4)
    size = (w * 3 + len(pad)) * h
    with open(path, "wb") as f:
        f.write(struct.pack("<2sIHHI", b"BM", 54 + size, 0, 0, 54))
        f.write(struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, size, 0, 0, 0, 0))
        for row in reversed(rows):
            f.write(row + pad)


def set_wallpaper(path):
    user32.SystemParametersInfoW(20, 0, path, 3)


def get_wallpaper():
    buf = ctypes.create_unicode_buffer(520)
    user32.SystemParametersInfoW(0x73, 520, buf, 0)
    return buf.value


# ---------- панель задач ----------
def appbar(message, data=None):
    data = data or APPBARDATA()
    data.cbSize = ctypes.sizeof(data)
    return shell32.SHAppBarMessage(message, ctypes.byref(data))


def taskbar_state(value):
    data = APPBARDATA()
    data.hWnd = user32.FindWindowW("Shell_TrayWnd", None)
    data.lParam = value
    appbar(10, data)


def show_taskbar(show):
    cmd = 5 if show else 0
    main_bar = user32.FindWindowW("Shell_TrayWnd", None)
    if main_bar:
        user32.ShowWindow(main_bar, cmd)
    other = None
    while True:   # панели на других мониторах
        other = user32.FindWindowExW(None, other, "Shell_SecondaryTrayWnd", None)
        if not other:
            break
        user32.ShowWindow(other, cmd)


def change_windows(w, h):
    """Запоминает как было и меняет оформление."""
    os.makedirs(DATA, exist_ok=True)
    if os.path.exists(STATE):      # прошлый раз закрылись неправильно
        with open(STATE, encoding="utf-8") as f:
            old = json.load(f)
    else:
        old = {"wallpaper": get_wallpaper(), "taskbar": appbar(4)}
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(old, f)
    if CHANGE_WALLPAPER:
        make_wallpaper(WALL, w, h)
        set_wallpaper(WALL)
    if HIDE_TASKBAR:
        taskbar_state(1)           # автоскрытие, чтобы освободить место
        show_taskbar(False)


def restore_windows():
    if not os.path.exists(STATE):
        return
    with open(STATE, encoding="utf-8") as f:
        old = json.load(f)
    show_taskbar(True)
    taskbar_state(old.get("taskbar", 0))
    if CHANGE_WALLPAPER:
        set_wallpaper(old.get("wallpaper", ""))
    os.remove(STATE)


def reserve_top(win, w, height):
    """Чтобы развёрнутые окна не залезали под верхнюю панель."""
    win.update_idletasks()
    data = APPBARDATA()
    data.hWnd = user32.GetParent(win.winfo_id())
    appbar(0, data)
    data.uEdge = 1
    data.rc = wintypes.RECT(0, 0, w, height)
    appbar(3, data)
    return data


# ---------- автозапуск ----------
def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "MacZima")
        return True
    except OSError:
        return False


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            exe = sys.executable.replace("python.exe", "pythonw.exe")
            winreg.SetValueEx(k, "MacZima", 0, winreg.REG_SZ,
                              f'"{exe}" "{os.path.abspath(__file__)}"')
        else:
            try:
                winreg.DeleteValue(k, "MacZima")
            except OSError:
                pass


def active_title():
    """Название активной программы для верхней панели."""
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(200)
    user32.GetWindowTextW(hwnd, buf, 200)
    name = buf.value.split(" - ")[-1].split(" — ")[-1].strip()
    return name[:30]


# ---------- Liquid Glass ----------
Image = ImageChops = ImageDraw = ImageEnhance = ImageFilter = None
ImageFont = ImageGrab = ImageTk = None


def load_pillow():
    """Подключает Pillow, а если её нет - предлагает установить."""
    global Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter
    global ImageFont, ImageGrab, ImageTk
    for attempt in (1, 2):
        try:
            from PIL import (Image, ImageChops, ImageDraw, ImageEnhance,
                             ImageFilter, ImageFont, ImageGrab, ImageTk)
            return True
        except ImportError:
            from tkinter import messagebox
            if attempt == 2 or not messagebox.askyesno(
                    "Мак Зима", "Для стекла нужна библиотека Pillow.\n"
                    "Установить сейчас? (нужен интернет, около минуты)"):
                return False
            exe = sys.executable.replace("pythonw.exe", "python.exe")
            subprocess.call([exe, "-m", "pip", "install", "pillow"])
            import importlib
            import site
            sys.path.append(site.getusersitepackages())
            importlib.invalidate_caches()
    return False


def round_mask(w, h, r):
    big = Image.new("L", (w * 3, h * 3), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * 3 - 1, h * 3 - 1), r * 3, fill=255)
    return big.resize((w, h), Image.LANCZOS)


def make_glass(back, radius, tint):
    """back - то, что находится за стеклом. tint: 0 - прозрачное, 1 - матовое."""
    w, h = back.size
    soft = back.filter(ImageFilter.GaussianBlur(1.5 + 14 * tint))
    soft = ImageEnhance.Color(soft).enhance(1.5)
    # преломление: по краям картинка изгибается, как в линзе
    edge = max(6, min(w, h) // 6)
    if w > edge * 3 and h > edge * 3:
        lens = soft.crop((edge, edge, w - edge, h - edge)).resize((w, h), Image.BICUBIC)
        inner = Image.new("L", (w, h), 0)
        ImageDraw.Draw(inner).rounded_rectangle(
            (edge, edge, w - edge, h - edge), max(1, radius - edge // 2), fill=255)
        soft = Image.composite(soft, lens, inner.filter(ImageFilter.GaussianBlur(edge / 2)))
    soft = Image.blend(soft, Image.new("RGB", (w, h), (246, 247, 252)), 0.14 + 0.6 * tint)
    # блики на кромке: ярче слева сверху и справа снизу
    rim = Image.new("L", (w, h), 0)
    ImageDraw.Draw(rim).rounded_rectangle((0, 0, w - 1, h - 1), radius, outline=255, width=2)
    light = Image.new("L", (2, 2))
    light.putdata([255, 90, 90, 210])
    rim = ImageChops.multiply(rim, light.resize((w, h), Image.BILINEAR))
    if not radius:      # верхняя панель во всю ширину - без рамки
        return soft
    return Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), soft, rim)


ICON_COLORS = {"windows": ((120, 190, 255), (90, 80, 210)),
               "launchpad": ((235, 237, 245), (170, 176, 196)),
               "files": ((110, 200, 255), (20, 110, 235)),
               "web": ((100, 230, 160), (15, 150, 110)),
               "notes": ((255, 224, 110), (245, 165, 20)),
               "calc": ((130, 135, 150), (45, 48, 60)),
               "paint": ((255, 140, 180), (215, 60, 130)),
               "settings": ((185, 190, 200), (105, 110, 125)),
               "trash": ((245, 247, 252), (180, 188, 205))}


def make_icon(kind):
    """Свой значок в стеклянном стиле, 256x256."""
    s = 512
    top, bottom = ICON_COLORS[kind]
    grad = Image.new("RGB", (1, 2))
    grad.putdata([top, bottom])
    img = grad.resize((s, s), Image.BILINEAR).convert("RGBA")
    d = ImageDraw.Draw(img)

    def p(*a):
        return [s / 2 + v * s / 54.0 for v in a]

    white, dark = (255, 255, 255, 245), (105, 112, 130, 255)
    t = int(3 * s / 54)
    if kind == "files":
        d.rounded_rectangle(p(-16, -13, -1, -3), 20, fill=(255, 255, 255, 190))
        d.rounded_rectangle(p(-16, -7, 16, 14), 34, fill=white)
    elif kind == "web":
        d.ellipse(p(-17, -17, 17, 17), outline=white, width=t)
        d.ellipse(p(-8, -17, 8, 17), outline=white, width=t)
        d.line(p(-16, 0, 16, 0), fill=white, width=t)
    elif kind == "notes":
        d.rounded_rectangle(p(-14, -18, 14, 18), 30, fill=white)
        for y in (-8, 0, 8):
            d.line(p(-8, y, 8, y), fill=bottom, width=t)
    elif kind == "calc":
        d.rounded_rectangle(p(-13, -17, 13, -7), 20, fill=white)
        for x in (-9, 0, 9):
            for y in (1, 11):
                d.ellipse(p(x - 4, y - 4, x + 4, y + 4),
                          fill=(255, 165, 40) if x == 9 else white)
    elif kind == "paint":
        d.ellipse(p(-19, -15, 19, 16), fill=white)
        for x, y, col in ((-10, -2, (229, 57, 53)), (0, -8, (30, 136, 229)),
                          (10, -2, (67, 160, 71))):
            d.ellipse(p(x - 4, y - 4, x + 4, y + 4), fill=col)
    elif kind == "settings":
        for i in range(8):
            a = i * math.pi / 4
            d.line(p(0, 0, 18 * math.cos(a), 18 * math.sin(a)), fill=white, width=t * 2)
        d.ellipse(p(-13, -13, 13, 13), fill=white)
        d.ellipse(p(-6, -6, 6, 6), fill=bottom)
    elif kind == "launchpad":
        cols = ((255, 95, 87), (255, 165, 40), (255, 205, 50), (52, 199, 89),
                (40, 170, 240), (60, 110, 240), (150, 90, 220), (235, 80, 160),
                (120, 130, 150))
        for i, col in enumerate(cols):
            x, y = (i % 3 - 1) * 12, (i // 3 - 1) * 12
            d.rounded_rectangle(p(x - 5, y - 5, x + 5, y + 5), 26, fill=col)
    elif kind == "windows":
        d.rounded_rectangle(p(-18, -15, 7, 5), 26, fill=(255, 255, 255, 150))
        d.rounded_rectangle(p(-8, -5, 19, 17), 26, fill=white)
        d.line(p(-4, 0, 15, 0), fill=bottom, width=t)
    elif kind == "trash":
        d.polygon(p(-13, -10, 13, -10, 10, 18, -10, 18), fill=(120, 128, 148, 190))
        d.line(p(-17, -13, 17, -13), fill=dark, width=t)
        d.line(p(-5, -18, 5, -18), fill=dark, width=t)
    gloss = Image.new("L", (s, s), 0)
    ImageDraw.Draw(gloss).ellipse((-s // 4, -s * 3 // 4, s * 5 // 4, s * 2 // 5), fill=60)
    img = Image.composite(Image.new("RGBA", (s, s), (255, 255, 255, 255)), img, gloss)
    ImageDraw.Draw(img).rounded_rectangle((3, 3, s - 4, s - 4), int(s * 0.25),
                                          outline=(255, 255, 255, 180), width=7)
    img.putalpha(round_mask(s, s, int(s * 0.26)))
    return img.resize((256, 256), Image.LANCZOS)


APPS = [("Программы", "launchpad", "launchpad"),
        ("Все окна", "windows", "windows"),
        ("Файлы", "files", "explorer.exe"),
        ("Интернет", "web", "https://www.google.com"),
        ("Блокнот", "notes", "notepad.exe"),
        ("Калькулятор", "calc", "calc.exe"),
        ("Рисование", "paint", "mspaint.exe"),
        ("Настройки", "settings", "ms-settings:"),
        ("Корзина", "trash", "shell:RecycleBinFolder")]


# ---------- программы компьютера ----------
PINNED = os.path.join(DATA, "dock.json")


def list_programs():
    """Все программы: [(название, чем запускать)]."""
    found = {}
    try:
        script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                  "Get-StartApps | ConvertTo-Json -Compress")
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", script], timeout=40,
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(out.decode("utf-8-sig"))
        for item in data if isinstance(data, list) else [data]:
            found[item["Name"]] = "shell:AppsFolder\\" + item["AppID"]
    except Exception:       # запасной способ: ярлыки из меню «Пуск»
        for base in (os.environ.get("PROGRAMDATA"), os.environ.get("APPDATA")):
            if not base:
                continue
            menu = os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs")
            for folder, _, files in os.walk(menu):
                for file in files:
                    name, ext = os.path.splitext(file)
                    if ext.lower() in (".lnk", ".url"):
                        found[name] = os.path.join(folder, file)
    return sorted(((n, t) for n, t in found.items()
                   if "uninstall" not in n.lower() and "удал" not in n.lower()),
                  key=lambda a: a[0].lower())


def windows_icon(target, n=128):
    """Настоящий значок программы из Windows."""
    gdi = ctypes.windll.gdi32
    shell = ctypes.windll.shell32
    ctypes.windll.ole32.CoInitialize(None)
    iid = (ctypes.c_byte * 16).from_buffer_copy(
        uuid.UUID("bcc18b79-ba16-442f-80c4-8a59c30c463b").bytes_le)
    item = ctypes.c_void_p()
    if shell.SHCreateItemFromParsingName(ctypes.c_wchar_p(target), None,
                                         ctypes.byref(iid), ctypes.byref(item)) != 0:
        return None
    table = ctypes.cast(item, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    get_image = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.SIZE,
                                   ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(table[3])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])
    bitmap = ctypes.c_void_p()
    result = get_image(item, wintypes.SIZE(n, n), 0x4, ctypes.byref(bitmap))
    release(item)
    if result != 0:
        return None
    # читаем пиксели картинки (32 бита, сверху вниз)
    header = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, n, -n, 1,
                                                     32, 0, 0, 0, 0, 0, 0), 1064)
    pixels = ctypes.create_string_buffer(n * n * 4)
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                              ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_uint]
    gdi.DeleteObject.argtypes = [ctypes.c_void_p]
    screen = user32.GetDC(None)
    lines = gdi.GetDIBits(screen, bitmap, 0, n, pixels, header, 0)
    user32.ReleaseDC(None, screen)
    gdi.DeleteObject(bitmap)
    if not lines:
        return None
    img = Image.frombuffer("RGBa", (n, n), pixels.raw, "raw", "BGRa", 0, 1).convert("RGBA")
    if img.getchannel("A").getextrema()[1] == 0:
        img = Image.frombuffer("RGB", (n, n), pixels.raw, "raw", "BGRX", 0, 1).convert("RGBA")
    return img


ICON_CACHE = {}


def app_icon(name, target):
    """Значок программы 256x256. Если не нашёлся - первая буква названия."""
    if target not in ICON_CACHE:
        img = None
        if WIN:
            try:
                img = windows_icon(target.split("|")[-1])
            except Exception:
                img = None
        if img is None:
            img = Image.new("RGBA", (256, 256), (90, 120, 200, 255))
            try:
                font = ImageFont.truetype("segoeui.ttf", 130)
            except OSError:
                font = ImageFont.load_default()
            ImageDraw.Draw(img).text((128, 128), name[:1].upper(), font=font,
                                     fill="white", anchor="mm")
            img.putalpha(round_mask(256, 256, 62))
        ICON_CACHE[target] = img.resize((256, 256), Image.LANCZOS)
    return ICON_CACHE[target]


def load_pinned():
    try:
        with open(PINNED, encoding="utf-8") as f:
            return [tuple(a) for a in json.load(f)]
    except (OSError, ValueError):
        return []


def save_pinned(items):
    os.makedirs(DATA, exist_ok=True)
    with open(PINNED, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)


def list_windows():
    """Открытые окна: [(заголовок, "hwnd:номер|путь к программе")]."""
    if not WIN:
        return []
    found = []
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]

    def check(hwnd, _):
        hwnd = wintypes.HWND(hwnd)
        style = user32.GetWindowLongW(hwnd, -20)
        length = user32.GetWindowTextLengthW(hwnd)
        if not user32.IsWindowVisible(hwnd) or not length or style & 0x80:
            return True
        if user32.GetWindow(hwnd, 4) and not style & 0x40000:    # диалоги программ
            return True
        hidden = ctypes.c_int(0)           # скрытые окна приложений из Store
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(hidden), 4)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if hidden.value or pid.value == os.getpid():
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        if title.value == "Program Manager":
            return True
        path = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        process = kernel.OpenProcess(0x1000, False, pid.value)
        if process:
            kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
            kernel.CloseHandle(process)
        found.append((title.value, f"hwnd:{hwnd.value}|{path.value}"))
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(check)
    user32.EnumWindows(callback, 0)
    return found


def show_window(number):
    hwnd = wintypes.HWND(number)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)      # развернуть свёрнутое
    user32.SetForegroundWindow(hwnd)


class Launchpad:
    """Окно со всеми программами: поиск, страницы, закрепление в доке."""

    def __init__(self, root, w, h, k, backdrop, pin, windows=False):
        self.windows = windows
        self.root, self.w, self.h, self.k = root, w, h, k
        self.backdrop, self.pin = backdrop, pin
        self.win, self.programs, self.page = None, None, 0
        self.first, self.box = None, (0, 0, 0, 0)

    def toggle(self):
        if self.win:
            self.close()
            return
        w, h, k = self.w, self.h, self.k
        pw, ph = int(min(w * 0.8, 1080 * k)), int(h * 0.76)
        px, py = (w - pw) // 2, (h - ph) // 2
        self.box = (px, py, pw, ph)

        # затемнённый экран и большая стеклянная панель посередине
        screen = self.backdrop.screen
        back = Image.blend(screen, Image.new("RGB", (w, h), (15, 15, 30)), 0.3)
        glass = make_glass(screen.crop((px, py, px + pw, py + ph)), int(34 * k), 0.8)
        back.paste(glass, (px, py), round_mask(pw, ph, int(34 * k)))

        # капсула поиска с тенью и лупой
        sw, sh = int(min(460 * k, pw * 0.8)), int(46 * k)
        sx, sy = (w - sw) // 2, py + int(24 * k)
        shadow = Image.new("L", (w, h), 0)
        ImageDraw.Draw(shadow).rounded_rectangle(
            (sx, sy + int(4 * k), sx + sw, sy + sh + int(4 * k)), sh // 2, fill=70)
        shadow = shadow.filter(ImageFilter.GaussianBlur(9 * k))
        back.paste(Image.new("RGB", (w, h), (30, 30, 60)), (0, 0), shadow)
        field = (252, 251, 255)
        back.paste(Image.new("RGB", (sw, sh), field), (sx, sy),
                   round_mask(sw, sh, sh // 2))
        lens = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        d = ImageDraw.Draw(lens)
        d.ellipse((12, 12, 64, 64), outline=(120, 120, 140, 255), width=10)
        d.line((58, 58, 84, 84), fill=(120, 120, 140, 255), width=12)
        lens = lens.resize((int(22 * k), int(22 * k)), Image.LANCZOS)
        back.paste(lens, (sx + int(18 * k), sy + (sh - lens.height) // 2), lens)
        ImageDraw.Draw(back).line(
            (px + int(30 * k), sy + sh + int(22 * k),
             px + pw - int(30 * k), sy + sh + int(22 * k)), fill=(200, 198, 212))

        self.win, self.c = panel(self.root, 0, 0, w, h, "#222233")
        self.c.photo = ImageTk.PhotoImage(back)
        self.c.create_image(0, 0, anchor="nw", image=self.c.photo)
        self.query = tk.StringVar()
        color = "#%02x%02x%02x" % field
        entry = tk.Entry(self.win, textvariable=self.query, font=("Segoe UI", 14),
                         relief="flat", bd=0, highlightthickness=0, bg=color,
                         fg="#1d1d24", insertbackground="#2f7cf6")
        ex, ew = sx + int(52 * k), sw - int(78 * k)
        self.c.create_window(ex, sy + sh // 2, window=entry, anchor="w", width=ew)
        hint = tk.Label(self.win, text="Поиск окна" if self.windows else "Поиск программ", font=("Segoe UI", 14),
                        bg=color, fg="#9a98a8", bd=0, padx=0, pady=0)
        hint.bind("<Button-1>", lambda e: entry.focus_set())
        place_hint = lambda: hint.place(x=ex + int(5 * k), y=sy + sh // 2, anchor="w")
        place_hint()

        def typed(*args):
            hint.place_forget() if self.query.get() else place_hint()
            self.show(0)

        self.query.trace_add("write", typed)
        for target in (self.win, entry):
            target.bind("<Escape>", lambda e: self.close())
        entry.bind("<Return>", lambda e: self.first and self.launch(self.first))
        self.win.bind("<MouseWheel>",
                      lambda e: self.show(self.page + (1 if e.delta < 0 else -1)))
        self.c.bind("<Button-1>", self.background_click)
        self.win.focus_force()
        entry.focus_set()
        if self.windows:
            self.programs = None        # список окон каждый раз свежий
        if self.programs is None:
            self.c.create_text(w // 2, h // 2, text="Ищу…", fill="#1d1d24",
                               font=("Segoe UI", 18), tags="grid")
            self.win.update()
            self.programs = list_windows() if self.windows else list_programs()
        if self.win:
            self.show(0)

    def close(self):
        if self.win:
            self.win.destroy()
            self.win = None

    def background_click(self, event):
        if not self.c.find_withtag("current") or "app" not in self.c.gettags("current"):
            px, py, pw, ph = self.box    # щелчок мимо панели закрывает окно
            if not (px <= event.x <= px + pw and py <= event.y <= py + ph):
                self.close()

    def show(self, page):
        if not self.win:
            return
        c, w, h, k = self.c, self.w, self.h, self.k
        text = self.query.get().lower()
        items = [a for a in (self.programs or []) if text in a[0].lower()]
        cw, ch = int(150 * k), int(132 * k)
        px, py, pw, ph = self.box
        cols = max(1, min(7, (pw - int(40 * k)) // cw))
        rows = max(1, (ph - int(150 * k)) // ch)
        pages = max(1, math.ceil(len(items) / (cols * rows)))
        self.page = max(0, min(page, pages - 1))
        c.delete("grid")
        c.photos = []
        left, top, n = (w - cols * cw) // 2, py + int(104 * k), int(72 * k)
        first = self.page * cols * rows
        self.first = items[0][1] if items and text else None
        for i, (name, target) in enumerate(items[first:first + cols * rows]):
            x = left + (i % cols) * cw + cw // 2
            y = top + (i // cols) * ch + n // 2
            photo = ImageTk.PhotoImage(app_icon(name, target).resize((n, n), Image.LANCZOS))
            c.photos.append(photo)
            tag = f"a{i}"
            c.create_image(x, y, image=photo, tags=("grid", "app", tag))
            short = name if len(name) <= 18 else name[:17] + "…"
            c.create_text(x, y + n // 2 + int(14 * k), text=short, fill="#1d1d24",
                          font=("Segoe UI", 10), tags=("grid", "app", tag))
            c.tag_bind(tag, "<Button-1>", lambda e, t=target: self.launch(t))
            if not self.windows:
                c.tag_bind(tag, "<Button-3>",
                       lambda e, a=(name, target): self.context(e, a))
        hint = "Правая кнопка мыши — добавить в док.  Esc — закрыть."
        if self.windows:
            hint = "Щёлкни по окну, чтобы открыть его.  Esc — закрыть."
        if pages > 1:
            hint = f"Страница {self.page + 1} из {pages} (колёсико мыши).  " + hint
        if not items:
            hint = "Нет открытых окон" if self.windows and not text else "Ничего не найдено"
        c.create_text(w // 2, py + ph - int(22 * k), text=hint, fill="#4a4858",
                      font=("Segoe UI", 10), tags="grid")

    def launch(self, target):
        self.close()
        open_app(target)

    def context(self, event, app):
        menu = tk.Menu(self.win, tearoff=0, font=("Segoe UI", 10))
        menu.add_command(label="Добавить в док", command=lambda: self.pin(app))
        menu.tk_popup(event.x_root, event.y_root)


class DockPainter:
    def __init__(self, k):
        self.k, self.size, self.gap = k, 54 * k, 9 * k
        self.icons = {kind: make_icon(kind) for _, kind, _ in APPS}
        try:
            self.font = ImageFont.truetype("segoeui.ttf", int(14 * k))
        except OSError:
            self.font = ImageFont.load_default()
        self.set_pinned(load_pinned())

    def set_pinned(self, pinned):
        self.pinned = pinned
        mine = []
        for name, target in pinned:
            self.icons[target] = app_icon(name, target)
            mine.append((name, target, target))
        self.apps = APPS[:-1] + mine + APPS[-1:]      # корзина остаётся последней
        self.base = len(self.apps) * (self.size + self.gap) + self.gap
        self.w, self.h = int(self.base + self.size * 2.5), int(self.size * 1.6 + 52 * self.k)

    def paint(self, back, mx, tint):
        """Возвращает картинку дока и программу под мышкой."""
        k, size, gap = self.k, self.size, self.gap
        sizes = []
        for i in range(len(self.apps)):
            cx = (self.w - self.base) / 2 + gap + size / 2 + i * (size + gap)
            near = 0 if mx is None else max(0, 1 - abs(mx - cx) / (size * 2.2))
            sizes.append(size * (1 + 0.6 * near * near * (3 - 2 * near)))
        total = sum(sizes) + gap * (len(self.apps) + 1)
        left, top = int((self.w - total) / 2), int(self.h - size - 20 * k)
        box = (left, top, int(left + total), self.h - 2)
        radius = int(27 * k)
        img, mask = back.copy(), Image.new("L", back.size, 0)
        shape = round_mask(box[2] - box[0], box[3] - box[1], radius)
        img.paste(make_glass(back.crop(box), radius, tint), box[:2], shape)
        mask.paste(255, box[:2], shape)

        x, target, label = left + gap, None, None
        for (name, kind, app), s in zip(self.apps, sizes):
            n = int(s)
            icon = self.icons[kind].resize((n, n), Image.LANCZOS)
            pos = (int(x), int(self.h - 11 * k - s))
            img.paste(icon, pos, icon)
            mask.paste(255, pos, icon)
            if mx is not None and x - gap / 2 <= mx < x + s + gap / 2:
                target, label = app, (name, x + s / 2, pos[1] - 18 * k)
            x += s + gap

        if label:
            name, cx, cy = label
            tw = ImageDraw.Draw(img).textlength(name, font=self.font)
            lw, lh = int(tw + 22 * k), int(26 * k)
            lbox = (int(cx - lw / 2), int(cy - lh / 2))
            shape = round_mask(lw, lh, lh // 2)
            glass = make_glass(back.crop(lbox + (lbox[0] + lw, lbox[1] + lh)),
                               lh // 2, max(0.6, tint))
            img.paste(glass, lbox, shape)
            mask.paste(255, lbox, shape)
            ImageDraw.Draw(img).text((cx, cy), name, font=self.font,
                                     fill=(20, 20, 28), anchor="mm")
        # всё вне стекла и значков - прозрачное
        out = Image.new("RGB", back.size, (1, 2, 3))
        out.paste(img, (0, 0), mask.point(lambda v: 255 if v > 110 else 0))
        return out, target


class Backdrop:
    """Следит за тем, что находится за стеклом."""

    def __init__(self, screen_w, screen_h):
        self.wall = Image.new("RGB", (screen_w, screen_h), (80, 80, 140))
        if CHANGE_WALLPAPER and os.path.exists(WALL):
            self.wall = Image.open(WALL).convert("RGB").resize((screen_w, screen_h))
        self.screen, self.live, self.number = self.wall, False, 1

    def start(self):
        def work():
            while True:
                if self.live:
                    try:
                        shot = ImageGrab.grab(include_layered_windows=True).convert("RGB")
                        if self.live:
                            self.screen, self.number = shot, self.number + 1
                    except Exception:
                        self.set_live(False)
                time.sleep(0.2)
        threading.Thread(target=work, daemon=True).start()

    def set_live(self, live, windows=()):
        """Живое стекло: наши панели не должны попадать в снимок за стеклом."""
        ok = True
        if WIN:
            for win in windows:
                hwnd = user32.GetParent(win.winfo_id())
                ok = bool(user32.SetWindowDisplayAffinity(hwnd, 0x11 if live else 0)) and ok
        self.live = live and ok and WIN
        if not self.live:
            self.screen, self.number = self.wall, self.number + 1

    def part(self, x, y, w, h):
        return self.screen.crop((x, y, x + w, y + h))


# ---------- верхняя панель ----------
def make_menu_bar(root, w, k, snow_on, glass, backdrop, live, set_live):
    height = int(BAR * k)
    win, c = panel(root, 0, 0, w, height, "#e9e8f0")
    mid = height // 2
    normal, bold = ("Segoe UI", 10), ("Segoe UI", 10, "bold")
    picture = c.create_image(0, 0, anchor="nw")

    def make_menu(items):
        m = tk.Menu(win, tearoff=0, font=normal, activebackground="#2f7cf6",
                    activeforeground="white", bg="#f6f5f8")
        for name, command in items:
            m.add_command(label=name, command=command)
        return m

    def glass_window():
        top = tk.Toplevel(root)
        top.title("Liquid Glass")
        top.attributes("-topmost", True)
        tk.Label(top, text="Прозрачное  ←→  Матовое", font=normal).pack(padx=20, pady=8)
        tk.Scale(top, from_=0, to=100, orient="horizontal", length=int(240 * k),
                 showvalue=False, variable=glass).pack(padx=20, pady=(0, 14))

    auto = tk.BooleanVar(value=WIN and autostart_enabled())
    main_menu = make_menu([("Настройки системы", lambda: open_app("ms-settings:")),
                           ("Настроить стекло…", glass_window)])
    win.autohide = tk.BooleanVar(value=AUTOHIDE)
    main_menu.add_checkbutton(label="Опускать док", variable=win.autohide)
    main_menu.add_checkbutton(label="Живое стекло (выключи для скриншота)",
                              variable=live, command=set_live)
    main_menu.add_checkbutton(label="Запускать вместе с Windows", variable=auto,
                              command=lambda: set_autostart(auto.get()))
    main_menu.add_separator()
    main_menu.add_command(label="Выход (вернуть как было)   Ctrl+Alt+Q",
                          command=root.destroy)

    def add_file():
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="Что добавить в док?")
        if path:
            path = os.path.normpath(path)
            win.on_add((os.path.splitext(os.path.basename(path))[0], path))

    menus = [
        ("Файл", make_menu([("Все программы", lambda: win.on_apps()),
                            ("Добавить в док свой файл…", add_file),
                            ("Открыть папки", lambda: open_app("explorer.exe")),
                            ("Документы", lambda: open_app("shell:Personal")),
                            ("Загрузки", lambda: open_app("shell:Downloads"))])),
        ("Вид", make_menu([("Все открытые окна", lambda: win.on_windows()),
                           ("Снег: вкл / выкл", lambda: snow_on.set(not snow_on.get()))])),
        ("Переход", make_menu([("Рабочий стол", lambda: open_app("shell:Desktop")),
                               ("Этот компьютер", lambda: open_app("shell:MyComputerFolder")),
                               ("Корзина", lambda: open_app("shell:RecycleBinFolder"))])),
    ]

    def button(x, text, font, menu, anchor="w"):
        item = c.create_text(x, mid, text=text, anchor=anchor, font=font, fill="#111111")
        if menu:
            c.tag_bind(item, "<Button-1>",
                       lambda e: menu.tk_popup(win.winfo_rootx() + c.bbox(item)[0], height))
        return item

    logo = button(int(14 * k), "❄", ("Segoe UI", 13), main_menu)
    title = button(c.bbox(logo)[2] + int(18 * k), "Зима", bold, None)
    items = [button(0, name, normal, menu) for name, menu in menus]
    clock = button(w - int(14 * k), "", normal, None, "e")

    def tick():
        name = (active_title() if WIN else "") or "Зима"
        if name not in ("tk", "Program Manager", "Liquid Glass"):
            c.itemconfig(title, text=name)
        x = c.bbox(title)[2] + int(20 * k)
        for item in items:
            c.coords(item, x, mid)
            x = c.bbox(item)[2] + int(20 * k)
        days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        now = time.localtime()
        c.itemconfig(clock, text=days[now.tm_wday] + time.strftime(" %d.%m   %H:%M", now))
        root.after(700, tick)

    seen = [None]

    def paint():
        state = (backdrop.number, glass.get())
        if state != seen[0]:
            seen[0] = state
            tint = 0.55 + 0.4 * glass.get() / 100    # чтобы текст читался
            c.photo = ImageTk.PhotoImage(make_glass(backdrop.part(0, 0, w, height), 0, tint))
            c.itemconfig(picture, image=c.photo)
        root.after(150, paint)

    tick()
    paint()
    return win


# ---------- док ----------
def make_dock(root, w, h, k, glass, backdrop):
    painter = DockPainter(k)
    pos = [0, 0]
    win, c = panel(root, 0, 0, painter.w, painter.h, KEY)
    if WIN:
        win.attributes("-transparentcolor", KEY)
    picture = c.create_image(0, 0, anchor="nw")
    mouse, hover, seen = [None], [None], [None]
    slide = {"down": 0.0, "left_at": 0.0}     # 0 - док поднят, 1 - опущен

    def place():
        pos[0], pos[1] = (w - painter.w) // 2, h - painter.h - int(6 * k)
        win.geometry(f"{painter.w}x{painter.h}+{pos[0]}+{pos[1]}")
        c.config(width=painter.w, height=painter.h)
        seen[0] = None
        slide["down"], slide["left_at"] = 0.0, time.time()

    def change(pinned):
        painter.set_pinned(pinned)
        save_pinned(pinned)
        mouse[0] = None
        place()

    def pin(app):
        if app[1] in [t for _, t in painter.pinned]:
            return
        if painter.w + painter.size + painter.gap > w:
            from tkinter import messagebox
            messagebox.showinfo("Мак Зима", "Док заполнен. Сначала убери что-нибудь.")
            return
        change(painter.pinned + [app])

    launchpad = Launchpad(root, w, h, k, backdrop, pin)
    overview = Launchpad(root, w, h, k, backdrop, pin, windows=True)

    def click(event):
        if hover[0] == "launchpad":
            overview.close()
            launchpad.toggle()
        elif hover[0] == "windows":
            launchpad.close()
            overview.toggle()
        elif hover[0]:
            open_app(hover[0])

    def context(event):
        target = hover[0]
        if target in [t for _, t in painter.pinned]:
            menu = tk.Menu(win, tearoff=0, font=("Segoe UI", 10))
            menu.add_command(label="Убрать из дока", command=lambda: change(
                [a for a in painter.pinned if a[1] != target]))
            menu.tk_popup(event.x_root, event.y_root)

    def draw():
        back = backdrop.part(pos[0], pos[1], painter.w, painter.h)
        image, hover[0] = painter.paint(back, mouse[0], glass.get() / 100)
        c.photo = ImageTk.PhotoImage(image)
        c.itemconfig(picture, image=c.photo)

    def move():
        x, y = win.winfo_pointerxy()
        inside = pos[0] <= x <= pos[0] + painter.w
        # опущенный док зовём нижним краем экрана, поднятый держим, пока мышка на нём
        reach = h - 3 if slide["down"] > 0.5 else h - int(painter.size * 1.9)
        now = time.time()
        if inside and y >= reach:
            slide["left_at"] = now
        hide = (win.autohide is not None and win.autohide.get()
                and now - slide["left_at"] > 0.8)
        goal = 1.0 if hide else 0.0
        if slide["down"] != goal:
            step = 0.2 if goal > slide["down"] else -0.2
            slide["down"] = round(min(1.0, max(0.0, slide["down"] + step)), 2)
            top = pos[1] + int((h - pos[1]) * slide["down"])
            win.geometry(f"{painter.w}x{painter.h}+{pos[0]}+{top}")
            if slide["down"] == 1.0:
                mouse[0] = None

    def watch():
        move()
        state = (backdrop.number, glass.get(), mouse[0])
        if state != seen[0]:
            seen[0] = state
            draw()
        root.after(40, watch)

    c.bind("<Motion>", lambda e: mouse.__setitem__(0, e.x))
    c.bind("<Leave>", lambda e: mouse.__setitem__(0, None))
    c.bind("<Button-1>", click)
    c.bind("<Button-3>", context)
    win.autohide = None
    place()
    watch()
    win.pin, win.launchpad, win.overview = pin, launchpad, overview
    return win


def click_through(win):
    """Мышь проходит сквозь окно со снегом."""
    hwnd = user32.GetParent(win.winfo_id())
    style = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80)
    win.attributes("-transparentcolor", KEY)


def main():
    if WIN:   # не даём запустить две копии
        ctypes.windll.kernel32.CreateMutexW(None, False, "MacZimaMutex")
        if ctypes.windll.kernel32.GetLastError() == 183:
            return
    root = tk.Tk()
    root.withdraw()
    w, h = root.winfo_screenwidth(), root.winfo_screenheight()
    k = root.winfo_fpixels("1i") / 96.0 if WIN else 1.0   # масштаб экрана
    if not load_pillow():
        return
    bar_data = None
    try:
        if WIN:
            change_windows(w, h)

        overlay, canvas = panel(root, 0, 0, w, h, KEY if WIN else "#1d2b4a")
        snow = Snow(canvas, w, h)
        colors = ["#e53935", "#1e88e5", "#43a047", "#8e24aa"]
        plows = [Plow(canvas, snow, w * (i + 0.5) / PLOWS, 1 if i % 2 == 0 else -1,
                      colors[i % len(colors)]) for i in range(PLOWS)]
        snow_on = tk.BooleanVar(value=True)
        glass = tk.IntVar(value=GLASS)
        live = tk.BooleanVar(value=True)
        backdrop = Backdrop(w, h)
        panels = []

        def set_live():
            backdrop.set_live(live.get(), panels)
            live.set(backdrop.live)

        menu_bar = make_menu_bar(root, w, k, snow_on, glass, backdrop, live, set_live)
        dock = make_dock(root, w, h, k, glass, backdrop)
        menu_bar.on_add = dock.pin
        dock.autohide = menu_bar.autohide
        menu_bar.on_apps = dock.launchpad.toggle
        menu_bar.on_windows = dock.overview.toggle
        panels += [menu_bar, dock]
        if WIN:
            overlay.update_idletasks()
            click_through(overlay)
            bar_data = reserve_top(menu_bar, w, int(BAR * k))
            set_live()
            backdrop.start()

        frame, visible = [0], [True]

        def loop():
            start = time.time()
            if snow_on.get() != visible[0]:
                visible[0] = snow_on.get()
                overlay.deiconify() if visible[0] else overlay.withdraw()
            if visible[0]:
                snow.update(start)
                for p in plows:
                    p.update()
            frame[0] += 1
            if frame[0] % 60 == 0:
                menu_bar.lift()
                dock.lift()
            if WIN:
                key = user32.GetAsyncKeyState
                if all(key(code) & 0x8000 for code in (0x11, 0x12, 0x51)):
                    root.destroy()
                    return
            spent = int((time.time() - start) * 1000)
            root.after(max(1, 30 - spent), loop)

        loop()
        root.mainloop()
    finally:
        if WIN:
            if bar_data:
                appbar(1, bar_data)
            restore_windows()


if __name__ == "__main__":
    main()
