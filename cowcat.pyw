# -*- coding: utf-8 -*-
"""
小麦桌宠 (Cow Cat Desktop Pet) —— 像素风
- 整个画面在 120x110 的低分辨率“像素画布”上绘制，再按整数倍最近邻放大，
  通过 Win32 UpdateLayeredWindow 逐像素透明显示。文字用宋体点阵字。
- 敲键盘：猫爪敲对应的键；动鼠标/点鼠标：鼠标垫上同步轨迹和点击
- 左键拖动，单击摸头，戳肚子，双击跳，右键设置，时不时喵喵叫
依赖：Python 3 + Pillow（tkinter / ctypes / winsound 自带）。仅支持 Windows。
本程序只统计按键次数，不记录你敲了什么内容。
"""
import ctypes
import ctypes.wintypes as wt
import datetime
import json
import math
import os
import random
import struct
import sys
import threading
import time
import traceback
import wave
import tkinter as tk
from collections import deque

from PIL import Image, ImageChops, ImageDraw, ImageFont

try:
    import winsound
except ImportError:
    winsound = None

FROZEN = getattr(sys, "frozen", False)                        # 是否是打包后的 exe
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", SCRIPT_DIR)                 # 随程序打包的资源（字体）
if FROZEN:   # exe 的临时解压目录每次都会被清掉，所以设置和声音放到 %APPDATA%\CowCatPet
    DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "CowCatPet")
else:
    DATA_DIR = SCRIPT_DIR
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except Exception:
    pass
SOUND_DIR = os.path.join(DATA_DIR, "sounds")
CFG_PATH = os.path.join(DATA_DIR, "settings.json")
LOG_PATH = os.path.join(DATA_DIR, "error.log")
DEBUG = bool(os.environ.get("COWCAT_DEBUG"))

# ====================================================================== Win32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.GetParent.restype = wt.HWND
user32.GetParent.argtypes = [wt.HWND]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.restype = wt.HBITMAP


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFOHEADER), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
                                       wt.HDC, ctypes.POINTER(wt.POINT), wt.COLORREF,
                                       ctypes.POINTER(BLENDFUNCTION), wt.DWORD]


class LayeredWindow:
    """把一张 RGBA 图片按逐像素透明贴到窗口上。"""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        ex = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, ex | 0x00080000 | 0x00000080)   # WS_EX_LAYERED | WS_EX_TOOLWINDOW
        self.size = None
        self.hdc = self.hbmp = self.old = None
        self.bits = ctypes.c_void_p()

    def _alloc(self, w, h):
        self._free()
        screen = user32.GetDC(None)
        self.hdc = gdi32.CreateCompatibleDC(screen)
        user32.ReleaseDC(None, screen)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        self.hbmp = gdi32.CreateDIBSection(self.hdc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        self.old = gdi32.SelectObject(self.hdc, self.hbmp)
        self.size = (w, h)

    def _free(self):
        if self.hdc:
            gdi32.SelectObject(self.hdc, self.old)
            gdi32.DeleteObject(self.hbmp)
            gdi32.DeleteDC(self.hdc)
            self.hdc = None

    def show(self, img, x, y, alpha=255):
        w, h = img.size
        if self.size != (w, h):
            self._alloc(w, h)
        data = img.convert("RGBa").tobytes("raw", "BGRa")
        ctypes.memmove(self.bits, data, len(data))
        blend = BLENDFUNCTION(0, 0, max(1, min(255, int(alpha))), 1)
        user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(wt.POINT(int(x), int(y))),
                                   ctypes.byref(wt.SIZE(w, h)), self.hdc, ctypes.byref(wt.POINT(0, 0)),
                                   0, ctypes.byref(blend), 2)


def cursor_pos():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def virtual_screen():
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


def work_area():
    r = wt.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


def system_dpi_scale():
    try:
        return user32.GetDpiForSystem() / 96.0
    except Exception:
        return 1.0


# ===================================================================== 键盘
def _row(chars):
    return [(ch, ord(ch), 1) for ch in chars]


KB_ROWS = [
    [("`", 0xC0, 1)] + _row("1234567890") + [("-", 0xBD, 1), ("=", 0xBB, 1), ("Back", 0x08, 2)],
    [("Tab", 0x09, 1.5)] + _row("QWERTYUIOP") + [("[", 0xDB, 1), ("]", 0xDD, 1), ("\\", 0xDC, 1.5)],
    [("Caps", 0x14, 1.75)] + _row("ASDFGHJKL") + [(";", 0xBA, 1), ("'", 0xDE, 1), ("Enter", 0x0D, 2.25)],
    [("Shift", 0xA0, 2.25)] + _row("ZXCVBNM") + [(",", 0xBC, 1), (".", 0xBE, 1), ("/", 0xBF, 1), ("Shift", 0xA1, 2.75)],
    [("Ctrl", 0xA2, 1.25), ("Win", 0x5B, 1.25), ("Alt", 0xA4, 1.25), ("Space", 0x20, 4.75),
     ("Alt", 0xA5, 1.25), ("Ctrl", 0xA3, 1.25), ("←", 0x25, 1), ("↓", 0x28, 1), ("↑", 0x26, 1), ("→", 0x27, 1)],
]
_DIGITS = [0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x30, 0xBD, 0xBB]
KEY_ALIAS = {0x1B: 0xC0, 0x2E: 0x08, 0x2D: 0x08, 0x2C: 0x08, 0x13: 0x08,
             0x24: 0xDC, 0x23: 0xDC, 0x21: 0xDC, 0x22: 0xDC, 0x5C: 0x5B, 0x5D: 0xA5,
             0x6A: 0xBF, 0x6B: 0xBB, 0x6D: 0xBD, 0x6E: 0xBE, 0x6F: 0xBF, 0x90: 0x08, 0x91: 0x08}
for _i in range(12):
    KEY_ALIAS[0x70 + _i] = _DIGITS[_i]
for _i in range(10):
    KEY_ALIAS[0x60 + _i] = 0x30 + _i
KEY_NAMES = {0x08: "Backspace", 0x1B: "Esc", 0x2E: "Del", 0x2D: "Ins", 0x24: "Home", 0x23: "End",
             0x21: "PgUp", 0x22: "PgDn", 0x2C: "PrtSc", 0x5C: "Win", 0x5D: "Menu", 0x90: "NumLk", 0x13: "Pause"}
for _r in KB_ROWS:
    for _lab, _vk, _w in _r:
        KEY_NAMES.setdefault(_vk, _lab)
for _i in range(12):
    KEY_NAMES[0x70 + _i] = "F%d" % (_i + 1)
for _i in range(10):
    KEY_NAMES[0x60 + _i] = "Num%d" % _i

MOUSE_VKS = (0x01, 0x02, 0x04)
SKIP_VKS = {0x10, 0x11, 0x12, 0xE5, 0xE7, 0xFF, 0x0A, 0x0B, 0x07, 0x05, 0x06}
SCAN_VKS = [vk for vk in range(0x08, 0xFF) if vk not in SKIP_VKS]

# ============================================================== 像素画布布局
LW, LH = 120, 110                 # 逻辑像素画布
KB = (6, 81, 69, 104)             # 键盘外框
KEY_X0, KEY_Y0 = 8, 83            # 第一颗键左上角；每单位 4px，每行 4px
PAD = (75, 81, 116, 104)          # 鼠标垫
PAD_INNER = (79, 85, 112, 100)
EYES = ((47, 46), (67, 46))       # 6x6 眼睛的左上角
SHOULDERS = ((40, 67), (80, 67))
REST_L, REST_R = (36, 58), (84, 58)
SLEEP_L, SLEEP_R = (43, 77), (77, 77)

# 调色板
C = {
    "line": (26, 20, 24), "fur": (40, 35, 40), "fur_hi": (70, 63, 72),
    "white": (250, 250, 252), "white_sh": (214, 210, 226),
    "pink": (244, 146, 166), "pink_hi": (255, 186, 198), "bean": (247, 140, 160),
    "gold": (166, 164, 84), "gold_d": (98, 98, 50), "gold_hi": (202, 198, 120),   # 橄榄黄绿色眼睛（照视频取色）
    "pupil": (24, 18, 22),
    "lid": (206, 198, 204), "nose": (66, 54, 58), "whisker": (196, 194, 200),
    "blush": (255, 158, 178), "mouth": (150, 48, 62), "tongue": (255, 136, 156),
    "wood": (226, 176, 116), "wood_hi": (246, 214, 162), "wood_ln": (206, 150, 92), "wood_d": (124, 80, 40),
    "kb": (70, 70, 92), "kb_hi": (98, 98, 122), "kb_ln": (34, 34, 46),
    "key": (246, 246, 252), "key_sh": (176, 176, 198), "key_p": (255, 146, 176), "key_pd": (196, 80, 116),
    "pad": (168, 220, 240), "pad_hi": (214, 242, 252), "pad_ln": (78, 138, 168), "pad_dk": (140, 196, 220),
    "trail": (255, 70, 120),
}


def rgba(name, a=255):
    return C[name] + (a,)


# 手绘像素图（. 为透明）
def stamp(rows, pal):
    h, w = len(rows), max(len(r) for r in rows)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = im.load()
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch in pal:
                px[x, y] = pal[ch] + (255,)
    return im


PAW_PAL = {"L": C["line"], "W": C["white"], "w": C["white_sh"], "P": C["bean"], "K": C["fur"], "g": (176, 168, 180)}
PAW_UP = stamp([
    "..LLLLL..",
    ".LWWWWWL.",
    "LWPWPWPWL",
    "LWWWWWWWL",
    "LWWPPPWWL",
    "LWPPPPPWL",
    "LwwPPPwwL",
    ".LwwwwwL.",
    "..LLLLL..",
], PAW_PAL)
PAW_DOWN = [stamp([
    "..LLLLL..",
    ".LWgWgWL.",
    "LWWgWgWWL",
    "LWWWW%sWL" % k,
    "LwWWW%s%sL" % (k, k),
    ".LwwwwwL.",
    "..LLLLL..",
], dict(PAW_PAL, **{"x": C["fur"]})) for k in ("W", "x")]       # [右爪, 左爪(带小黑点)]


HEART = stamp([
    ".RR.RR.",
    "RWRRRRR",
    "RRRRRRR",
    ".RRRRR.",
    "..RRR..",
    "...R...",
], {"R": (255, 82, 124), "W": (255, 220, 230)})
MOUSE = stamp([
    ".LLL.",
    "LWLWL",
    "LWLWL",
    "LWWWL",
    "LWWWL",
    "LwwwL",
    ".LLL.",
], {"L": (96, 96, 110), "W": (250, 250, 252), "w": (214, 214, 226)})
MOUTH_OPEN = [stamp([
    "LLLL",
    "LMML",
    "LTTL",
    ".LL.",
], {"L": C["line"], "M": C["mouth"], "T": C["tongue"]}), stamp([
    ".LLLL.",
    "LMMMML",
    "LMMMML",
    "LTTTTL",
    "LTTTTL",
    ".LLLL.",
], {"L": C["line"], "M": C["mouth"], "T": C["tongue"]})]

# ===================================================================== 文案
MEOW_FREQ = {"chatty": (30, 90), "normal": (120, 300), "rare": (480, 900), "off": None}
MEOW_TEXTS = ["喵~", "喵喵！", "喵呜~", "咪~", "喵？", "喵喵喵~"]
PET_TEXTS = ["呼噜呼噜~", "再摸摸小麦~", "好舒服喵~", "蹭蹭~", "小麦最喜欢你啦~"]
POKE_TEXTS = ["喵？！", "干嘛戳我！", "肚子不许摸！", "哼！"]
FAST_TEXTS = ["手速好快喵！", "爪子要冒烟了！", "冲冲冲！", "跟不上啦喵~"]
DRAG_TEXTS = ["放我下来喵！", "要去哪儿？", "飞起来啦~"]
VOLUMES = {"low": 0.28, "mid": 0.58, "high": 0.95}
MEOW_VARIANTS = [(0.45, 1.00), (0.62, 0.88), (0.34, 1.22)]

DEFAULT_CFG = {
    "scale": 1.0, "alpha": 1.0, "meow_freq": "normal", "sound": True, "volume": "mid",
    "show_keys": True, "show_trail": True, "topmost": True, "autostart": False,
    "x": None, "y": None, "stats": {"date": "", "keys": 0, "clicks": 0},
}


def log_error():
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + traceback.format_exc() + "\n")
    except Exception:
        pass


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


# ================================================================== 像素工具
def spline(points, steps=8):
    """开放的 Catmull-Rom 曲线（用于尾巴）。"""
    n, out = len(points), []
    for i in range(n - 1):
        p0, p1 = points[max(i - 1, 0)], points[i]
        p2, p3 = points[i + 1], points[min(i + 2, n - 1)]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    out.append(points[-1])
    return out


def dilate4(mask):
    """4 邻域膨胀一格——像素画的 1px 描边用。"""
    out = mask
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        out = ImageChops.lighter(out, ImageChops.offset(mask, dx, dy))
    return out


def outline_px(img, color):
    """给 RGBA 小图外圈加 1px 描边（原地）。"""
    a = img.getchannel("A").point(lambda v: 255 if v > 0 else 0)
    ring = ImageChops.subtract(dilate4(a), a)
    img.paste(color + (255,), mask=ring)
    return img


def paste(dst, src, x, y):
    x, y = int(x), int(y)
    if x >= dst.width or y >= dst.height or x + src.width <= 0 or y + src.height <= 0:
        return
    if x < 0 or y < 0:
        src = src.crop((max(0, -x), max(0, -y), src.width, src.height))
        x, y = max(0, x), max(0, y)
    dst.alpha_composite(src, (x, y))


def pixel_font():
    bundled = os.path.join(RES_DIR, "assets", "pixel12.ttf")   # 缝合像素字体（OFL 授权）
    for name in (bundled, "simsun.ttc", "msyh.ttc", "arial.ttf"):
        try:
            return ImageFont.truetype(name, 12)
        except Exception:
            continue
    return ImageFont.load_default()


# ===================================================================== 美术
class Art:
    def __init__(self):
        self.font = pixel_font()
        self.text_cache = {}
        self.body = [self.build_body(twitch) for twitch in (False, True)]
        self.build_desk()

    # ---- 猫：一个探出桌面的团子 + 两只耳朵，花纹照着真猫来
    def build_body(self, twitch):
        img = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
        m_body = Image.new("L", (LW, LH), 0)
        d = ImageDraw.Draw(m_body)
        d.ellipse((31, 36, 89, 88), fill=255)
        d.rectangle((31, 62, 89, 84), fill=255)
        m_ears = Image.new("L", (LW, LH), 0)
        de = ImageDraw.Draw(m_ears)
        left = [(33, 50), (36, 27), (38, 26), (52, 39)]
        right = [(87, 50), (84, 27), (82, 26), (68, 39)]
        if twitch:
            right = [(87, 50), (88, 30), (87, 29), (68, 39)]
        de.polygon(left, fill=255)
        de.polygon(right, fill=255)
        m_cat = ImageChops.lighter(m_body, m_ears)

        img.paste(rgba("fur"), mask=m_cat)
        # 头顶的毛发光泽
        hi = Image.new("L", (LW, LH), 0)
        ImageDraw.Draw(hi).ellipse((44, 38, 76, 45), fill=255)
        img.paste(rgba("fur_hi"), mask=ImageChops.multiply(hi, m_body))
        # 粉色内耳
        inner = Image.new("L", (LW, LH), 0)
        di = ImageDraw.Draw(inner)
        di.polygon([(37, 44), (38, 31), (47, 39)], fill=255)
        di.polygon([(83, 44), (85, 34) if twitch else (82, 31), (73, 39)], fill=255)
        img.paste(rgba("pink"), mask=inner)
        # 白脸：眉心白条 + 嘴套 + 胸口
        white = Image.new("L", (LW, LH), 0)
        ImageDraw.Draw(white).polygon(
            [(59, 39), (61, 39), (62, 46), (64, 51), (71, 53), (77, 57), (80, 63), (81, 86),
             (39, 86), (40, 63), (43, 57), (49, 53), (56, 51), (58, 46)], fill=255)
        white = ImageChops.multiply(white, m_body)
        img.paste(rgba("white"), mask=white)
        # 白色部分下方的阴影（带一行棋盘格抖动）
        shade = Image.new("L", (LW, LH), 0)
        ds = ImageDraw.Draw(shade)
        ds.rectangle((0, 73, LW, LH), fill=255)
        for x in range(0, LW, 2):
            ds.point((x + 1, 72), fill=255)
        img.paste(rgba("white_sh"), mask=ImageChops.multiply(shade, white))
        px = img.load()
        # 鼻子上那块偏左的“八字胡”黑斑
        for y, (x0, x1) in ((52, (56, 62)), (53, (54, 64)), (54, (53, 63)), (55, (53, 61)), (56, (54, 59)), (57, (55, 57))):
            for x in range(x0, x1 + 1):
                px[x, y] = rgba("fur")
        for x, y in ((58, 52), (59, 52), (60, 52), (59, 53)):
            px[x, y] = rgba("nose")
        # 下巴小黑点（偏右）
        for x, y in ((63, 63), (64, 63), (65, 63), (64, 64)):
            px[x, y] = rgba("fur")
        # 描边
        ring = ImageChops.subtract(dilate4(m_cat), m_cat)
        img.paste(rgba("line"), mask=ring)
        # 胡须
        dw = ImageDraw.Draw(img)
        for (ax, ay), (bx, by) in (((44, 58), (35, 56)), ((44, 60), (34, 61)), ((45, 62), (36, 65))):
            dw.line((ax, ay, bx, by), fill=rgba("whisker"))
            dw.line((120 - ax, ay, 120 - bx, by), fill=rgba("whisker"))
        return img

    # ---- 桌子、键盘、鼠标垫
    def build_desk(self):
        img = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle((0, 77, LW - 1, LH - 1), fill=rgba("wood"))
        d.line((0, 77, LW - 1, 77), fill=rgba("wood_d"))
        d.line((1, 78, LW - 2, 78), fill=rgba("wood_hi"))
        for y in (89, 99):
            d.line((1, y, LW - 2, y), fill=rgba("wood_ln"))
        d.line((0, 77, 0, LH - 1), fill=rgba("wood_d"))
        d.line((LW - 1, 77, LW - 1, LH - 1), fill=rgba("wood_d"))
        d.line((0, LH - 1, LW - 1, LH - 1), fill=rgba("wood_d"))
        # 投影
        for box in (KB, PAD):
            d.rectangle((box[0] + 1, box[1] + 1, box[2] + 1, box[3] + 1), fill=rgba("wood_ln"))
        # 键盘
        x0, y0, x1, y1 = KB
        d.rectangle(KB, fill=rgba("kb"), outline=rgba("kb_ln"))
        d.line((x0 + 1, y0 + 1, x1 - 1, y0 + 1), fill=rgba("kb_hi"))
        for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            img.putpixel((cx, cy), rgba("wood"))
        self.keys = {}
        for r, row in enumerate(KB_ROWS):
            cx = KEY_X0
            ky = KEY_Y0 + r * 4
            for lab, vk, w in row:
                wpx = int(round(w * 4))
                kx0, kx1 = cx, cx + wpx - 2
                self.keys[vk] = (kx0, ky, kx1, ky + 3)
                d.rectangle((kx0, ky, kx1, ky + 2), fill=rgba("key"))
                d.line((kx0, ky + 3, kx1, ky + 3), fill=rgba("key_sh"))
                cx += wpx
        # 鼠标垫
        x0, y0, x1, y1 = PAD
        d.rectangle(PAD, fill=rgba("pad"), outline=rgba("pad_ln"))
        d.line((x0 + 1, y0 + 1, x1 - 1, y0 + 1), fill=rgba("pad_hi"))
        for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            img.putpixel((cx, cy), rgba("wood"))
        for x, y in ((110, 100), (111, 100), (110, 101), (111, 101), (109, 98), (111, 97), (113, 98)):
            img.putpixel((x, y), rgba("pad_dk"))
        self.desk = img

    # ---- 文字（宋体点阵 + 1 像素白描边）
    def text(self, text, color, stroke=(255, 255, 255)):
        key = (text, color, stroke)
        im = self.text_cache.get(key)
        if im is None:
            l, t, r, b = self.font.getbbox(text)
            w, h = r - l + 4, b - t + 4
            m = Image.new("L", (w, h), 0)
            dm = ImageDraw.Draw(m)
            dm.fontmode = "1"
            dm.text((2 - l, 2 - t), text, font=self.font, fill=255)
            im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            if stroke:
                im.paste(stroke + (255,), mask=dilate4(m))
            im.paste(color + (255,), mask=m)
            if len(self.text_cache) > 300:
                self.text_cache.clear()
            self.text_cache[key] = im
        return im

    def bubble(self, text):
        key = ("bubble", text)
        im = self.text_cache.get(key)
        if im is None:
            t = self.text(text, C["line"], stroke=None)
            w, h = t.width + 8, t.height + 4
            im = Image.new("RGBA", (w + 1, h + 7), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rectangle((1, 1, w, h), fill=(0, 0, 0, 70))                       # 投影
            d.rectangle((0, 0, w - 1, h - 1), fill=rgba("white"), outline=rgba("line"))
            for cx, cy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
                im.putpixel((cx, cy), (0, 0, 0, 0))
            tx = min(10, w - 8)
            for i in range(4):                                                   # 向左下的小尾巴
                xl, xr, y = tx - i, tx + 3 - 2 * i, h - 1 + i
                if xr >= xl:
                    d.line((xl, y, xr, y), fill=rgba("white"))
                    im.putpixel((xl - 1, y), rgba("line"))
                    im.putpixel((xr + 1, y), rgba("line"))
                else:
                    d.line((xl - 1, y, xl, y), fill=rgba("line"))
                    break
            im.alpha_composite(t, (4, 2))
            self.text_cache[key] = im
        return im


# ===================================================================== 声音
def synth_meow(path, length, pitch, volume, seed):
    sr = 22050
    n = int(sr * length)
    rnd = random.Random(seed)
    out, phase = [], 0.0
    for i in range(n):
        u = i / n
        f = pitch * (520 + 380 * math.sin(math.pi * min(1.0, u * 1.15)) ** 0.8)
        f += 9 * math.sin(2 * math.pi * 5.5 * i / sr)
        phase += 2 * math.pi * f / sr
        fc = 850 + 1150 * math.sin(math.pi * u) ** 1.2
        s = 0.0
        for k in range(1, 9):
            w = math.exp(-((k * f - fc) / 650.0) ** 2) + 0.22 / k
            s += w * math.sin(k * phase)
        env = min(1.0, u / 0.07) * min(1.0, (1 - u) / 0.4) ** 1.3
        out.append(s * env + rnd.uniform(-1, 1) * 0.02 * env)
    peak = max(abs(v) for v in out) or 1.0
    k = 32767 * 0.95 * volume / peak
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(v * k)) for v in out))


def sound_path(variant, vol):
    return os.path.join(SOUND_DIR, "meow_%d_%s.wav" % (variant, vol))


def ensure_sounds():
    os.makedirs(SOUND_DIR, exist_ok=True)
    for vol, amp in VOLUMES.items():
        for i, (length, pitch) in enumerate(MEOW_VARIANTS):
            p = sound_path(i, vol)
            if not os.path.exists(p):
                synth_meow(p, length, pitch, amp, seed=i)


# ======================================================================= 猫
class CowCat:
    def __init__(self):
        self.cfg = load_cfg()
        self.root = tk.Tk()
        self.root.title("小麦")
        self.root.overrideredirect(True)
        self.dpi = system_dpi_scale()
        self.frame = tk.Frame(self.root, bg="black", highlightthickness=0, bd=0, cursor="hand2")
        self.frame.pack(fill="both", expand=True)

        now = time.time()
        self.down, self.mouse_down = set(), set()
        self.key_flash = {}
        self.trail = deque(maxlen=50)
        self.ripples, self.floaters = [], []
        self.key_times = deque(maxlen=30)
        self.last_mouse = cursor_pos()
        self.last_mouse_move = 0.0
        self.last_activity = now
        self.last_key = 0.0
        self.combo = 0
        self.lpaw, self.rpaw = list(REST_L), list(REST_R)
        self.lup = self.rup = True
        self.ltap = (0.0, None)
        self.rtap = (0.0, None)
        self.blink_until, self.next_blink = 0.0, now + 2
        self.ear_until, self.next_ear = 0.0, now + 5
        self.happy_until = self.surprised_until = self.mouth_until = 0.0
        self.jump_t0 = -10.0
        self.bubble = ("", 0.0)
        self.fast_cooldown = 0.0
        self.yawned = self.sleeping = self.dragging = False
        self.sleep_lock = 0.0
        self.drag = None
        self.look, self.next_look = (0, 0), now
        self.last_save = now
        self.frame_times = deque(maxlen=60)
        self._schedule_meow(now, first=True)
        self._check_date()

        self.art = Art()
        self.set_scale()
        x, y = self.cfg.get("x"), self.cfg.get("y")
        vx, vy, vw, vh = virtual_screen()
        if x is None or y is None or not (vx - self.W // 2 <= x <= vx + vw - self.W // 2
                                          and vy - self.H // 2 <= y <= vy + vh - self.H // 2):
            l, t, r, b = work_area()
            x, y = r - self.W - 30, b - self.H - 6
        self.wx, self.wy = x, y
        self.root.geometry("%dx%d+%d+%d" % (self.W, self.H, x, y))
        self.root.update_idletasks()
        hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        self.win = LayeredWindow(hwnd)
        self.root.wm_attributes("-topmost", bool(self.cfg["topmost"]))
        self.build_menu()

        for w in (self.frame, self.root):
            w.bind("<ButtonPress-1>", self.on_press)
            w.bind("<B1-Motion>", self.on_motion)
            w.bind("<ButtonRelease-1>", self.on_release)
            w.bind("<Double-Button-1>", self.on_double)
            w.bind("<Button-3>", self.on_menu)

        threading.Thread(target=self._prep_sounds, daemon=True).start()
        for vk in SCAN_VKS + list(MOUSE_VKS):
            user32.GetAsyncKeyState(vk)
        self.render(time.time())
        self.root.after(30, self.tick)

    # ---------------------------------------------------------------- helpers
    def set_scale(self):
        self.P = max(2, int(round(3 * self.cfg["scale"] * self.dpi)))     # 1 个像素格 = P 个屏幕像素
        self.T = max(1, int(round(self.P / 2.0 + 0.01)))                  # 文字像素倍率
        self.W, self.H = LW * self.P, LH * self.P

    def pad_point(self, sx, sy):
        vx, vy, vw, vh = virtual_screen()
        x0, y0, x1, y1 = PAD_INNER
        fx = min(1.0, max(0.0, (sx - vx) / max(1, vw)))
        fy = min(1.0, max(0.0, (sy - vy) / max(1, vh)))
        return int(round(x0 + fx * (x1 - x0))), int(round(y0 + fy * (y1 - y0)))

    def key_center(self, vk):
        keys = self.art.keys
        vk = vk if vk in keys else KEY_ALIAS.get(vk)
        if vk in keys:
            k = keys[vk]
            return vk, ((k[0] + k[2]) // 2, k[1] + 1)
        return None, ((KB[0] + KB[2]) // 2, (KB[1] + KB[3]) // 2)

    def say(self, text, secs=2.2):
        self.bubble = (text, time.time() + secs)

    def save_cfg(self):
        try:
            self.cfg["x"], self.cfg["y"] = int(self.wx), int(self.wy)
            with open(CFG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            log_error()

    def _check_date(self):
        today = datetime.date.today().isoformat()
        st = self.cfg.setdefault("stats", {"date": "", "keys": 0, "clicks": 0})
        if st.get("date") != today:
            st.update(date=today, keys=0, clicks=0)

    def move_to(self, x, y):
        self.wx, self.wy = int(x), int(y)
        self.root.geometry("+%d+%d" % (self.wx, self.wy))

    # ------------------------------------------------------------------ input
    def poll_input(self, now):
        gaks = user32.GetAsyncKeyState
        for vk in SCAN_VKS:
            st = gaks(vk)
            if st & 0x8000:
                if vk not in self.down:
                    self.down.add(vk)
                    self.on_key(vk, now)
            elif vk in self.down:
                self.down.discard(vk)
            elif st & 1:
                self.on_key(vk, now)
        for vk in MOUSE_VKS:
            if gaks(vk) & 0x8000:
                if vk not in self.mouse_down:
                    self.mouse_down.add(vk)
                    self.on_click(vk, now)
            else:
                self.mouse_down.discard(vk)
        pos = cursor_pos()
        if pos != self.last_mouse:
            self.last_mouse = pos
            self.last_mouse_move = now
            self.last_activity = now
            if self.cfg["show_trail"]:
                p = self.pad_point(*pos)
                if not self.trail or self.trail[-1][:2] != p:
                    self.trail.append((p[0], p[1], now))

    def on_key(self, vk, now):
        self.cfg["stats"]["keys"] += 1
        self.last_activity = now
        self.combo = self.combo + 1 if now - self.last_key < 0.6 else 1
        self.last_key = now
        self.key_times.append(now)
        lvk, (kx, ky) = self.key_center(vk)
        self.key_flash[lvk if lvk is not None else vk] = now
        mid = (KB[0] + KB[2]) // 2 + 4
        if kx > mid and now - self.last_mouse_move > 0.5 and 0x01 not in self.mouse_down:
            self.rtap = (now + 0.13, (kx, ky))
        else:
            self.ltap = (now + 0.13, (kx, ky))
        if self.cfg["show_keys"]:
            name = KEY_NAMES.get(vk)
            if name:
                self.floaters.append(("key", name, kx, ky - 3, now, 0.6))
        self.wake(now)
        if len([t for t in self.key_times if now - t < 1.5]) >= 12 and now > self.fast_cooldown:
            self.fast_cooldown = now + 25
            self.say(random.choice(FAST_TEXTS))
            self.happy_until = now + 1.2
        n = self.cfg["stats"]["keys"]
        if n % 1000 == 0:
            self.meow(1, text="今天已经敲了%d下啦！" % n)

    def on_click(self, vk, now):
        self.cfg["stats"]["clicks"] += 1
        self.last_activity = now
        self.wake(now)
        if self.cfg["show_trail"]:
            px, py = self.pad_point(*cursor_pos())
            self.ripples.append((px, py, now, {0x01: (255, 70, 120), 0x02: (70, 96, 255), 0x04: (255, 170, 0)}[vk]))

    def wake(self, now):
        if self.sleeping and now > self.sleep_lock:
            self.sleeping = self.yawned = False
            self.surprised_until = now + 0.8
            self.say("小麦醒啦~喵？")

    # -------------------------------------------------------------- behaviour
    def _schedule_meow(self, now, first=False):
        rng = MEOW_FREQ.get(self.cfg["meow_freq"])
        if rng is None:
            self.next_meow = float("inf")
        else:
            self.next_meow = now + (random.uniform(10, 25) if first else random.uniform(*rng))

    def _prep_sounds(self):
        try:
            ensure_sounds()
        except Exception:
            log_error()

    def play_meow(self):
        if not (winsound and self.cfg["sound"]):
            return
        p = sound_path(random.randrange(len(MEOW_VARIANTS)), self.cfg["volume"])
        if os.path.exists(p):
            try:
                winsound.PlaySound(p, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            except Exception:
                pass

    def meow(self, times=None, text=None):
        times = times or random.choice([1, 2, 2])
        self.say(text or ("喵喵~" if times == 2 else random.choice(MEOW_TEXTS)))
        for i in range(times):
            self.root.after(int(i * 650), self._meow_once)

    def _meow_once(self):
        self.mouth_until = time.time() + 0.4
        self.play_meow()

    def pet_head(self):
        now = time.time()
        if self.sleeping:
            self.sleeping = False
            self.last_activity = now
            self.say("嗯……喵？")
            return
        self.happy_until = now + 2.0
        for i in range(4):
            self.floaters.append(("heart", "", random.randint(46, 70), random.randint(30, 36), now + i * 0.18, 1.3))
        self.meow(1, text=random.choice(PET_TEXTS))

    def poke_body(self):
        now = time.time()
        self.surprised_until = now + 1.2
        self.jump_t0 = now
        self.meow(1, text=random.choice(POKE_TEXTS))

    def jump_offset(self, now):
        p = (now - self.jump_t0) / 0.5
        return -int(round(9 * math.sin(math.pi * p))) if 0 <= p <= 1 else 0

    def update(self, now):
        if now > self.next_blink:
            self.blink_until = now + 0.15
            self.next_blink = now + random.uniform(2, 6)
            if random.random() < 0.2:
                self.next_blink = self.blink_until + 0.15
        if now > self.next_ear:
            self.ear_until = now + 0.3
            self.next_ear = now + random.uniform(4, 12)
        idle = now - self.last_activity
        if not self.sleeping:
            if idle > 45 and not self.yawned:
                self.yawned = True
                self.mouth_until = now + 1.4
                self.say("哈~欠~", 1.6)
            if idle > 150:
                self.sleeping = True
                self.sleep_lock = now + 1.0
        if now > self.next_meow:
            if not self.sleeping and not self.dragging:
                self.meow()
            self._schedule_meow(now)
        if now > self.next_look:
            self.next_look = now + random.uniform(1.5, 4)
            self.look = (random.choice((-1, 0, 0, 1)), random.choice((-1, 0, 0)))
        if now - self.last_save > 60:
            self.last_save = now
            self._check_date()
            self.save_cfg()
        k = 0.6
        if now < self.ltap[0]:
            lt, self.lup = self.ltap[1], False
        elif self.ltap[1] and now - self.ltap[0] < 0.45:
            lt, self.lup = (self.ltap[1][0], self.ltap[1][1] - 5), True
        else:
            lt, self.lup = REST_L, True
        if now < self.rtap[0]:
            rt, self.rup = self.rtap[1], False
        elif self.rtap[1] and now - self.rtap[0] < 0.45:
            rt, self.rup = (self.rtap[1][0], self.rtap[1][1] - 5), True
        elif now - self.last_mouse_move > 4 and not self.mouse_down:
            rt, self.rup = REST_R, True
        else:
            mx, my = self.pad_point(*self.last_mouse)
            rt, self.rup = (mx, my + 2), False
        if self.sleeping:
            lt, rt = SLEEP_L, SLEEP_R
            self.lup = self.rup = False
            k = 0.15
        for paw, tgt in ((self.lpaw, lt), (self.rpaw, rt)):
            paw[0] += (tgt[0] - paw[0]) * k
            paw[1] += (tgt[1] - paw[1]) * k
        self.ripples = [r for r in self.ripples if now - r[2] < 0.45]
        self.floaters = [f for f in self.floaters if now - f[4] < f[5]]
        while self.trail and now - self.trail[0][2] > 1.2:
            self.trail.popleft()

    # ----------------------------------------------------------------- render
    def pupil_offset(self, now):
        if now - self.last_mouse_move > 6 and now - self.last_key > 3:
            return self.look
        mx, my = self.last_mouse
        ex = self.wx + 60 * self.P
        ey = self.wy + 49 * self.P
        dx, dy = mx - ex, my - ey
        th = 40 * self.P
        return (1 if dx > th else -1 if dx < -th else 0), (1 if dy > th else -1 if dy < -th * 1.5 else 0)

    def draw_eye(self, img, x, y, kind, ox, oy, idx):
        px = img.load()

        def put(pts, col):
            for a, b in pts:
                px[x + a, y + b] = col

        if kind in ("open", "surprised"):
            iris = [(a, b) for b in range(6) for a in range(6) if not ((a in (0, 5)) and (b in (0, 5)))]
            put(iris, rgba("gold"))
            put([(a, 0) for a in range(1, 5)] + [(0, 1), (5, 1)], rgba("gold_d"))
            put([(a, 5) for a in range(1, 5)] + [(0, 4), (5, 4)], rgba("gold_hi"))
            if kind == "open":
                bx, by = 2 + ox, 1 + oy
                bx, by = min(3, max(1, bx)), min(2, max(0, by))
                put([(bx + a, by + b) for a in range(2) for b in range(4)], rgba("pupil"))
                put([(bx, by)], rgba("white"))
            else:
                put([(2, 2), (3, 2), (2, 3), (3, 3)], rgba("pupil"))
                put([(2, 2)], rgba("white"))
        elif kind == "happy":
            put([(0, 4), (1, 3), (2, 2), (3, 2), (4, 3), (5, 4)], rgba("lid"))
        elif kind == "dizzy":
            pts = [(1, 1), (2, 2), (3, 3), (2, 4), (1, 5)]
            if idx == 1:
                pts = [(5 - a, b) for a, b in pts]
            put(pts, rgba("lid"))
        else:
            put([(0, 3), (1, 4), (2, 4), (3, 4), (4, 4), (5, 3)], rgba("lid"))

    def draw_arm(self, img, sx, sy, px_, py_):
        d = ImageDraw.Draw(img)
        d.line((sx, sy, px_, py_), fill=rgba("line"), width=7)
        d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=rgba("line"))
        d.line((sx, sy, px_, py_), fill=rgba("fur"), width=5)
        d.ellipse((sx - 2, sy - 2, sx + 2, sy + 2), fill=rgba("fur"))

    def render(self, now):
        art = self.art
        f = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
        jd = self.jump_offset(now)
        if self.sleeping:
            bob = 2 + (1 if math.sin(now * 1.3) > 0 else 0)
        else:
            bob = 1 if math.sin(now * 2.4) > 0.4 else 0
        hd = jd + bob

        # 尾巴
        fast = now - self.last_key < 1.0 or now < self.happy_until
        sw = math.sin(now * (4.0 if fast else 1.6)) * (0.3 if self.sleeping else 1.0)
        pts = spline([(80, 72 + jd), (92, 70 + jd), (97 + sw * 2, 60 + jd), (95 + sw * 6, 49 + jd)])
        pts = [(int(round(x)), int(round(y))) for x, y in pts]
        tail = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
        dt = ImageDraw.Draw(tail)
        dt.line(pts, fill=rgba("fur"), width=5, joint="curve")
        tx, ty = pts[-1]
        dt.ellipse((tx - 3, ty - 4, tx + 3, ty + 2), fill=rgba("fur"))
        outline_px(tail, C["line"])
        f.alpha_composite(tail)

        # 身体 + 五官
        paste(f, art.body[1 if now < self.ear_until else 0], 0, hd)
        happy = now < self.happy_until
        if self.dragging:
            eye = "dizzy"
        elif self.sleeping or now < self.blink_until:
            eye = "closed"
        elif now < self.surprised_until:
            eye = "surprised"
        elif happy:
            eye = "happy"
        else:
            eye = "open"
        ox, oy = self.pupil_offset(now)
        for i, (ex, ey) in enumerate(EYES):
            if 0 <= ey + hd and ey + hd + 6 < LH:
                self.draw_eye(f, ex, ey + hd, eye, ox, oy, i)
        fp = f.load()
        if happy or self.dragging:
            for x in (45, 46, 47, 73, 74, 75):
                fp[x, 56 + hd] = rgba("blush")
                if x in (46, 74):
                    fp[x, 57 + hd] = rgba("blush")
        else:
            for x in (45, 47, 73, 75):
                fp[x, 57 + hd] = rgba("blush")
        if now < self.mouth_until:
            big = 1 if (self.yawned and self.bubble[0].startswith("哈")) else 0
            paste(f, MOUTH_OPEN[big], 58 - big, 58 + hd)
        else:
            for x, y in ((57, 58), (58, 59), (59, 59), (60, 58), (61, 59), (62, 59), (63, 58)):
                fp[x, y + hd] = rgba("line")

        # 桌子 + 键盘
        f.alpha_composite(art.desk)
        pressed = set()
        for vk in self.down:
            pressed.add(vk if vk in art.keys else KEY_ALIAS.get(vk))
        for vk, t in self.key_flash.items():
            if now - t < 0.15:
                pressed.add(vk)
        d = ImageDraw.Draw(f)
        for vk in pressed:
            if vk in art.keys:
                x0, y0, x1, y1 = art.keys[vk]
                d.line((x0, y0, x1, y0), fill=rgba("kb"))
                d.rectangle((x0, y0 + 1, x1, y0 + 3), fill=rgba("key_p"))
                d.point((x0, y0 + 3), fill=rgba("key_pd"))
                d.point((x1, y0 + 3), fill=rgba("key_pd"))

        # 鼠标垫：轨迹 + 波纹 + 鼠标
        if self.cfg["show_trail"] and (len(self.trail) > 1 or self.ripples):
            ov = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
            do = ImageDraw.Draw(ov)
            pts = list(self.trail)
            for (x0, y0, t0), (x1, y1, t1) in zip(pts, pts[1:]):
                a = 1 - (now - t1) / 1.2
                if a > 0:
                    col = C["trail"] if a > 0.5 else (255, 150, 185)
                    do.line((x0, y0, x1, y1), fill=col + (int(120 + 135 * a),))
            for x, y, t0, col in self.ripples:
                r = 1 + int((now - t0) / 0.45 * 6)
                do.ellipse((x - r, y - r, x + r, y + r), outline=col + (255,))
            mask = Image.new("L", (LW, LH), 0)
            ImageDraw.Draw(mask).rectangle((PAD[0] + 1, PAD[1] + 1, PAD[2] - 1, PAD[3] - 1), fill=255)
            ov.putalpha(ImageChops.multiply(ov.getchannel("A"), mask))
            f.alpha_composite(ov)
        mx, my = self.pad_point(*self.last_mouse)
        paste(f, MOUSE, mx - 2, my - 3)
        if 0x01 in self.mouse_down:
            fp[mx - 1, my - 2] = (255, 90, 140, 255)
            fp[mx - 1, my - 1] = (255, 90, 140, 255)
        if 0x02 in self.mouse_down:
            fp[mx + 1, my - 2] = (90, 110, 255, 255)
            fp[mx + 1, my - 1] = (90, 110, 255, 255)

        # 手臂 + 爪子
        for (sx, sy), paw, up, left in ((SHOULDERS[0], self.lpaw, self.lup, True),
                                        (SHOULDERS[1], self.rpaw, self.rup, False)):
            px_, py_ = int(round(paw[0])), int(round(paw[1]))
            self.draw_arm(f, sx, sy + jd, px_, py_)
            spr = PAW_UP if up else PAW_DOWN[1 if left else 0]
            paste(f, spr, px_ - spr.width // 2, py_ - spr.height // 2)

        # 爱心（像素小图）
        for kind, text, x, y, t0, life in self.floaters:
            p = (now - t0) / life
            if kind == "heart" and p >= 0 and not (p > 0.75 and int(now * 12) % 2):
                paste(f, HEART, x + int(round(math.sin(p * 6) * 2)) - 3, int(y - p * 16))

        # 放大到屏幕像素
        P, T = self.P, self.T
        big = f.resize((self.W, self.H), Image.NEAREST)

        def put_text(im, x, y, center=True):
            if T > 1:
                im = im.resize((im.width * T, im.height * T), Image.NEAREST)
            sx, sy = int(x * P), int(y * P)
            if center:
                sx -= im.width // 2
                sy -= im.height // 2
            paste(big, im, sx, sy)

        for kind, text, x, y, t0, life in self.floaters:
            p = (now - t0) / life
            if kind == "key" and p >= 0:
                put_text(art.text(text, (255, 60, 115)), x, y - p * 7)
        if self.sleeping:
            for i in range(3):
                p = (now * 0.5 + i / 3.0) % 1.0
                put_text(art.text("z" if p < 0.5 else "Z", (100, 100, 255)), 80 + p * 12, 36 - p * 20)
        if now < self.surprised_until and not self.sleeping:
            put_text(art.text("!", (255, 60, 60)), 89, 34 + hd)
        if self.combo >= 5 and now - self.last_key < 1.2:
            put_text(art.text("×%d COMBO" % self.combo, (255, 130, 0)), 3, 3, center=False)
        text, until = self.bubble
        if text and now < until:
            b = art.bubble(text)
            bw = b.width * T
            x = min(64 * P, self.W - bw - P)
            if T > 1:
                b = b.resize((b.width * T, b.height * T), Image.NEAREST)
            paste(big, b, x, P)

        self.win.show(big, self.wx, self.wy, 255 * float(self.cfg["alpha"]))

    # ------------------------------------------------------------------- loop
    def tick(self):
        t0 = time.time()
        try:
            self.poll_input(t0)
            self.update(t0)
            self.render(t0)
        except Exception:
            log_error()
        dt = time.time() - t0
        self.frame_times.append(dt)
        if DEBUG and len(self.frame_times) == 60 and random.random() < 0.05:
            sys.stderr.write("avg frame %.1f ms\n" % (1000 * sum(self.frame_times) / 60))
            sys.stderr.flush()
        self.root.after(max(5, int(33 - dt * 1000)), self.tick)

    # --------------------------------------------------------------- mouse UI
    def on_press(self, e):
        self.drag = (e.x_root, e.y_root, self.wx, self.wy)
        self.dragging = False

    def on_motion(self, e):
        if not self.drag:
            return
        dx, dy = e.x_root - self.drag[0], e.y_root - self.drag[1]
        if not self.dragging and abs(dx) + abs(dy) > 4:
            self.dragging = True
            self.sleeping = False
            self.say(random.choice(DRAG_TEXTS), 1.8)
        if self.dragging:
            self.move_to(self.drag[2] + dx, self.drag[3] + dy)

    def on_release(self, e):
        if self.dragging:
            self.dragging = False
            self.jump_t0 = time.time() - 0.25
            self.save_cfg()
        elif self.drag:
            bx = (e.x_root - self.wx) / self.P
            by = (e.y_root - self.wy) / self.P
            if 30 <= bx <= 90 and 24 <= by < 57:
                self.pet_head()
            elif 30 <= bx <= 90 and 57 <= by <= 77:
                self.poke_body()
        self.drag = None

    def on_double(self, e):
        self.jump_t0 = time.time()
        self.happy_until = time.time() + 1.0
        self.say("嘿咻！")

    # ------------------------------------------------------------------- menu
    def build_menu(self):
        font = ("Microsoft YaHei UI", 10)
        m = tk.Menu(self.root, tearoff=0, font=font)
        self.menu = m
        m.add_command(label="今日统计", state="disabled")
        m.add_separator()
        m.add_command(label="🐾 喵一声", command=lambda: self.meow())
        m.add_command(label="✋ 摸摸头", command=self.pet_head)
        m.add_command(label="💤 去睡觉", command=self.toggle_sleep)
        m.add_separator()
        self.v_scale = tk.DoubleVar(value=self.cfg["scale"])
        sm = tk.Menu(m, tearoff=0, font=font)
        for lab, v in (("小", 0.7), ("中", 1.0), ("大", 1.34), ("特大", 1.67)):
            sm.add_radiobutton(label=lab, value=v, variable=self.v_scale, command=self.on_scale)
        m.add_cascade(label="大小", menu=sm)
        self.v_alpha = tk.DoubleVar(value=self.cfg["alpha"])
        am = tk.Menu(m, tearoff=0, font=font)
        for lab, v in (("100%", 1.0), ("85%", 0.85), ("70%", 0.7), ("55%", 0.55)):
            am.add_radiobutton(label=lab, value=v, variable=self.v_alpha, command=self.on_alpha)
        m.add_cascade(label="透明度", menu=am)
        self.v_freq = tk.StringVar(value=self.cfg["meow_freq"])
        fm = tk.Menu(m, tearoff=0, font=font)
        for lab, v in (("话痨（约每分钟）", "chatty"), ("偶尔（2~5 分钟）", "normal"),
                       ("很少（8~15 分钟）", "rare"), ("安静（不主动叫）", "off")):
            fm.add_radiobutton(label=lab, value=v, variable=self.v_freq, command=self.on_freq)
        m.add_cascade(label="叫声频率", menu=fm)
        self.v_vol = tk.StringVar(value=self.cfg["volume"])
        vm = tk.Menu(m, tearoff=0, font=font)
        for lab, v in (("小", "low"), ("中", "mid"), ("大", "high")):
            vm.add_radiobutton(label=lab, value=v, variable=self.v_vol, command=self.on_volume)
        m.add_cascade(label="音量", menu=vm)
        m.add_separator()
        self.v_bools = {}
        for key, lab in (("sound", "声音"), ("show_keys", "显示按键文字"), ("show_trail", "显示鼠标轨迹"),
                         ("topmost", "总在最前"), ("autostart", "开机自启")):
            v = tk.BooleanVar(value=bool(self.cfg[key]))
            self.v_bools[key] = v
            m.add_checkbutton(label=lab, variable=v, command=lambda k=key: self.on_bool(k))
        m.add_separator()
        m.add_command(label="回到右下角", command=self.reset_pos)
        m.add_command(label="退出", command=self.quit)

    def on_menu(self, e):
        st = self.cfg["stats"]
        self.menu.entryconfig(0, label="小麦今天陪你：敲键 %d 次 · 点击 %d 次" % (st["keys"], st["clicks"]))
        self.menu.entryconfig(4, label="☀ 叫醒它" if self.sleeping else "💤 去睡觉")
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def toggle_sleep(self):
        now = time.time()
        if self.sleeping:
            self.sleeping = False
            self.last_activity = now
            self.say("小麦起床啦！")
        else:
            self.sleeping = True
            self.sleep_lock = now + 2.0
            self.say("晚安喵~", 1.5)

    def on_scale(self):
        old_w, old_h = self.W, self.H
        self.cfg["scale"] = self.v_scale.get()
        self.set_scale()
        self.root.geometry("%dx%d" % (self.W, self.H))
        self.move_to(self.wx + (old_w - self.W) // 2, self.wy + old_h - self.H)
        self.save_cfg()

    def on_alpha(self):
        self.cfg["alpha"] = self.v_alpha.get()
        self.save_cfg()

    def on_freq(self):
        self.cfg["meow_freq"] = self.v_freq.get()
        self._schedule_meow(time.time())
        self.save_cfg()

    def on_volume(self):
        self.cfg["volume"] = self.v_vol.get()
        self.save_cfg()
        self.root.after(50, self.play_meow)

    def on_bool(self, key):
        self.cfg[key] = bool(self.v_bools[key].get())
        if key == "topmost":
            self.root.wm_attributes("-topmost", self.cfg[key])
        elif key == "autostart":
            self.set_autostart(self.cfg[key])
        elif key == "show_trail" and not self.cfg[key]:
            self.trail.clear()
            self.ripples.clear()
        self.save_cfg()

    def set_autostart(self, on):
        startup = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
        path = os.path.join(startup, "cowcat_pet.vbs")
        try:
            if on:
                if FROZEN:      # 打包版：直接启动 exe
                    cmd = '"""%s"""' % sys.executable
                else:
                    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    if not os.path.exists(pyw):
                        pyw = sys.executable
                    cmd = '"""%s"" ""%s"""' % (pyw, os.path.abspath(__file__))
                with open(path, "w", encoding="utf-16") as f:
                    f.write('CreateObject("WScript.Shell").Run %s, 0\r\n' % cmd)
            elif os.path.exists(path):
                os.remove(path)
        except Exception:
            log_error()
            self.say("开机自启没设置成功喵…")

    def reset_pos(self):
        l, t, r, b = work_area()
        self.move_to(r - self.W - 30, b - self.H - 6)
        self.save_cfg()

    def quit(self):
        self.save_cfg()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def already_running():
    """同一时间只允许一只猫：用命名互斥量判断。"""
    global _MUTEX
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)   # 可靠地拿到 GetLastError
    kernel32.CreateMutexW.restype = wt.HANDLE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\CowCatDesktopPet")
    return ctypes.get_last_error() == 183          # ERROR_ALREADY_EXISTS


if __name__ == "__main__":
    if already_running():
        user32.MessageBoxW(None, "小麦已经在桌面上啦～\n（右键点它可以设置或退出）", "小麦", 0x40)
        sys.exit(0)
    try:
        CowCat().run()
    except Exception:
        log_error()
        raise
