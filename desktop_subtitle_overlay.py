"""YouTube desktop lyrics overlay for Windows.

A native layered window draws only the lyric text with per-pixel transparency.
Python 3.11 and Pillow are used; no browser overlay or third-party GUI toolkit.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageChops, ImageDraw, ImageFont

HOST = "127.0.0.1"
PORT = 17654
DEFAULT_FONT_SIZE = 42
CONFIG_PATH = Path(__file__).with_name("desktop_subtitle_config.json")
TEXT_COLORS = ["#FFFFFF", "#FFE000", "#66FF99", "#66CCFF", "#FF66CC", "#FF8040"]
COLOR_NAMES = ["白色", "黄色", "绿色", "蓝色", "粉色", "橙色"]

STATE_LOCK = threading.Lock()
STATE = {"text": "", "received": False, "posts": 0, "last_received_at": None}
RUNTIME = {"ticks": 0, "display": "", "error": "", "window_visible": False}


class SubtitleRequestHandler(BaseHTTPRequestHandler):
    def _respond(self, status: int, body: bytes = b"") -> None:
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        if body:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/health":
            self._respond(404)
            return
        with STATE_LOCK:
            body = json.dumps({
                "ok": True,
                "posts": int(STATE["posts"]),
                "text": str(STATE["text"]),
                "seconds_since_last_post": (
                    None if STATE["last_received_at"] is None
                    else round(time.monotonic() - STATE["last_received_at"], 2)
                ),
                "runtime": dict(RUNTIME),
            }, ensure_ascii=False).encode("utf-8")
        self._respond(200, body)

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/subtitle":
            self._respond(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 16384:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            text = payload.get("text", "")
            if not isinstance(text, str):
                raise ValueError("Subtitle text must be a string")
            text = text[:2000]
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._respond(400, b'{"ok":false}')
            return
        with STATE_LOCK:
            STATE["text"] = text
            STATE["received"] = True
            STATE["posts"] = int(STATE["posts"]) + 1
            STATE["last_received_at"] = time.monotonic()
        self._respond(204)

    def log_message(self, _format: str, *args: object) -> None:
        return


# Win32 constants
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000
HWND_TOPMOST = -1
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_HOTKEY = 0x0312
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_RBUTTONUP = 0x0205
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_F8 = 0x77
VK_F9 = 0x78
VK_UP = 0x26
VK_DOWN = 0x28
VK_Q = 0x51
VK_R = 0x52
VK_C = 0x43
VK_K = 0x4B
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0
IDC_ARROW = 32512
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
CC_FULLOPEN = 0x00000002
CC_RGBINIT = 0x00000001

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class RGBQUAD(ctypes.Structure):
    _fields_ = [
        ("rgbBlue", ctypes.c_ubyte),
        ("rgbGreen", ctypes.c_ubyte),
        ("rgbRed", ctypes.c_ubyte),
        ("rgbReserved", ctypes.c_ubyte),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class CHOOSECOLORW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD),
        ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE),
        ("rgbResult", wintypes.DWORD),
        ("lpCustColors", ctypes.POINTER(wintypes.DWORD)),
        ("Flags", wintypes.DWORD),
        ("lCustData", wintypes.LPARAM),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wintypes.LPCWSTR),
    ]


if os.name != "nt":
    raise SystemExit("This desktop lyrics overlay supports Windows only.")

USER32 = ctypes.windll.user32
GDI32 = ctypes.windll.gdi32
KERNEL32 = ctypes.windll.kernel32
COMDLG32 = ctypes.windll.comdlg32

USER32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
USER32.DefWindowProcW.restype = LRESULT
USER32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
USER32.RegisterClassW.restype = wintypes.ATOM
USER32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID,
]
USER32.CreateWindowExW.restype = wintypes.HWND
USER32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
USER32.GetWindowLongW.restype = ctypes.c_long
USER32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
USER32.SetWindowLongW.restype = ctypes.c_long
USER32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
USER32.SetWindowPos.restype = wintypes.BOOL
USER32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
    ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
USER32.UpdateLayeredWindow.restype = wintypes.BOOL
USER32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
USER32.RegisterHotKey.restype = wintypes.BOOL
USER32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
USER32.GetMessageW.restype = wintypes.BOOL
USER32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
USER32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
USER32.DispatchMessageW.restype = LRESULT
USER32.GetDC.argtypes = [wintypes.HWND]
USER32.GetDC.restype = wintypes.HDC
USER32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
USER32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
USER32.SetCapture.argtypes = [wintypes.HWND]
USER32.ReleaseCapture.argtypes = []
USER32.CreatePopupMenu.restype = wintypes.HMENU
USER32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
USER32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
]
USER32.TrackPopupMenu.restype = wintypes.UINT
USER32.DestroyMenu.argtypes = [wintypes.HMENU]
USER32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
USER32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
USER32.PostQuitMessage.argtypes = [ctypes.c_int]
USER32.DestroyWindow.argtypes = [wintypes.HWND]
USER32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
USER32.GetSystemMetrics.restype = ctypes.c_int

GDI32.CreateCompatibleDC.argtypes = [wintypes.HDC]
GDI32.CreateCompatibleDC.restype = wintypes.HDC
GDI32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
GDI32.CreateDIBSection.restype = wintypes.HBITMAP
GDI32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
GDI32.SelectObject.restype = wintypes.HGDIOBJ
GDI32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
GDI32.DeleteDC.argtypes = [wintypes.HDC]

KERNEL32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
KERNEL32.GetModuleHandleW.restype = wintypes.HMODULE

COMDLG32.ChooseColorW.argtypes = [ctypes.POINTER(CHOOSECOLORW)]
COMDLG32.ChooseColorW.restype = wintypes.BOOL


class DesktopLyricsWindow:
    CLASS_NAME = "YoutubeDesktopLyricsWindow"

    def __init__(self) -> None:
        config = self._load_config()
        self.font_size = max(20, min(88, int(config.get("font_size", DEFAULT_FONT_SIZE))))
        self.center_ratio = float(config.get("center_ratio", 0.5))
        self.bottom_ratio = float(config.get("bottom_ratio", 0.90))
        self.font_color = self._valid_color(str(config.get("font_color", "#FFFFFF")))
        self.click_through = True
        self.visible = True
        self.closed = False
        self.dragging = False
        self.drag_offset = (0, 0)
        self.status_text = ""
        self.status_until = 0.0
        self.rendered_text: str | None = None
        self.image_bytes: bytes | None = None
        self.image_width = 1
        self.image_height = 1
        self.window_x = 0
        self.window_y = 0
        self.last_update_ok = False
        self.last_update_error = 0
        self.screen_width = USER32.GetSystemMetrics(0)
        self.screen_height = USER32.GetSystemMetrics(1)
        self._wndproc_ref = WNDPROC(self._wndproc)
        self.hwnd = self._create_window()
        self._apply_window_style()
        self._register_hotkeys()
        self._show(True)
        USER32.SetTimer(self.hwnd, 1, 80, None)
        self._tick()

    @staticmethod
    def _valid_color(color: str) -> str:
        color = color.upper()
        if len(color) == 7 and color.startswith("#") and all(c in "0123456789ABCDEF" for c in color[1:]):
            return color
        return "#FFFFFF"

    def _load_config(self) -> dict[str, object]:
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return {}

    def _save_config(self) -> None:
        try:
            CONFIG_PATH.write_text(json.dumps({
                "font_size": self.font_size,
                "center_ratio": self.center_ratio,
                "bottom_ratio": self.bottom_ratio,
                "font_color": self.font_color,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _create_window(self) -> int:
        instance = KERNEL32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = instance
        wc.hCursor = USER32.LoadCursorW(None, IDC_ARROW)
        wc.lpszClassName = self.CLASS_NAME
        USER32.RegisterClassW(ctypes.byref(wc))
        hwnd = USER32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT,
            self.CLASS_NAME, "YouTube Desktop Lyrics", WS_POPUP,
            0, 0, 1, 1, None, None, instance, None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        return hwnd

    def _apply_window_style(self) -> None:
        style = USER32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
        if self.click_through:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        USER32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style)
        USER32.SetWindowPos(
            self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        )

    def _register_hotkeys(self) -> None:
        hotkeys = {
            1: (MOD_NOREPEAT, VK_F8),
            2: (MOD_NOREPEAT, VK_F9),
            3: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_UP),
            4: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_DOWN),
            5: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_R),
            6: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_Q),
            7: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_C),
            8: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_K),
        }
        for hotkey_id, (modifiers, key) in hotkeys.items():
            USER32.RegisterHotKey(self.hwnd, hotkey_id, modifiers, key)

    def _show(self, visible: bool) -> None:
        self.visible = visible
        with STATE_LOCK:
            RUNTIME["window_visible"] = visible
        USER32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if visible else SW_HIDE)
        if visible:
            self._apply_window_style()

    def _wndproc(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        try:
            if message == WM_TIMER:
                self._tick()
                return 0
            if message == WM_HOTKEY:
                self._handle_hotkey(int(wparam))
                return 0
            if message == WM_LBUTTONDOWN and not self.click_through:
                point = wintypes.POINT()
                USER32.GetCursorPos(ctypes.byref(point))
                rect = wintypes.RECT()
                USER32.GetWindowRect(self.hwnd, ctypes.byref(rect))
                self.dragging = True
                self.drag_offset = (point.x - rect.left, point.y - rect.top)
                USER32.SetCapture(self.hwnd)
                return 0
            if message == WM_MOUSEMOVE and self.dragging:
                point = wintypes.POINT()
                USER32.GetCursorPos(ctypes.byref(point))
                x = max(0, min(self.screen_width - self.image_width, point.x - self.drag_offset[0]))
                y = max(0, min(self.screen_height - self.image_height, point.y - self.drag_offset[1]))
                self.window_x, self.window_y = x, y
                self.center_ratio = (x + self.image_width / 2) / self.screen_width
                self.bottom_ratio = (y + self.image_height) / self.screen_height
                self._present()
                return 0
            if message == WM_LBUTTONUP and self.dragging:
                self.dragging = False
                USER32.ReleaseCapture()
                self._save_config()
                return 0
            if message == WM_RBUTTONUP and not self.click_through:
                self._show_context_menu()
                return 0
            if message == WM_DESTROY:
                self.closed = True
                USER32.KillTimer(hwnd, 1)
                USER32.PostQuitMessage(0)
                return 0
        except Exception as exc:
            with STATE_LOCK:
                RUNTIME["error"] = repr(exc)
        return USER32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _handle_hotkey(self, hotkey_id: int) -> None:
        if hotkey_id == 1:
            self.toggle_move_mode()
        elif hotkey_id == 2:
            self._show(not self.visible)
        elif hotkey_id == 3:
            self.change_font(2)
        elif hotkey_id == 4:
            self.change_font(-2)
        elif hotkey_id == 5:
            self.reset_position()
        elif hotkey_id == 6:
            self.close()
        elif hotkey_id == 7:
            self.cycle_color()
        elif hotkey_id == 8:
            self.choose_color()

    def toggle_move_mode(self) -> None:
        self.click_through = not self.click_through
        self._apply_window_style()
        if self.click_through:
            self._show_status("已锁定，鼠标可穿透文字", 1.5)
        else:
            self._show_status("移动模式：拖动文字，再按 F8 锁定", 3600)

    def change_font(self, delta: int) -> None:
        self.font_size = max(20, min(88, self.font_size + delta))
        self.rendered_text = None
        self._save_config()
        self._show_status(f"字号：{self.font_size}", 1.2)

    def cycle_color(self) -> None:
        try:
            index = TEXT_COLORS.index(self.font_color)
        except ValueError:
            index = -1
        index = (index + 1) % len(TEXT_COLORS)
        self.font_color = TEXT_COLORS[index]
        self.rendered_text = None
        self._save_config()
        self._show_status(f"文字颜色：{COLOR_NAMES[index]}", 1.2)

    def choose_color(self) -> None:
        custom = (wintypes.DWORD * 16)()
        color = wintypes.DWORD(
            (int(self.font_color[5:7], 16) << 16)
            | (int(self.font_color[3:5], 16) << 8)
            | int(self.font_color[1:3], 16)
        )
        chooser = CHOOSECOLORW()
        chooser.lStructSize = ctypes.sizeof(CHOOSECOLORW)
        chooser.hwndOwner = self.hwnd
        chooser.rgbResult = color
        chooser.lpCustColors = custom
        chooser.Flags = CC_FULLOPEN | CC_RGBINIT
        if COMDLG32.ChooseColorW(ctypes.byref(chooser)):
            result = int(chooser.rgbResult)
            self.font_color = f"#{result & 0xFF:02X}{(result >> 8) & 0xFF:02X}{(result >> 16) & 0xFF:02X}"
            self.rendered_text = None
            self._save_config()
            self._show_status(f"文字颜色：{self.font_color}", 1.5)

    def reset_position(self) -> None:
        self.center_ratio = 0.5
        self.bottom_ratio = 0.90
        self.font_size = DEFAULT_FONT_SIZE
        self.rendered_text = None
        self._save_config()
        self._show_status("已恢复默认位置和字号", 1.5)

    def _show_status(self, text: str, seconds: float = 1.5) -> None:
        self.status_text = text
        self.status_until = time.monotonic() + seconds

    def _show_context_menu(self) -> None:
        menu = USER32.CreatePopupMenu()
        USER32.AppendMenuW(menu, MF_STRING, 1, "锁定位置 / 鼠标穿透 (F8)")
        USER32.AppendMenuW(menu, MF_STRING, 2, "增大字号 (Ctrl+Alt+↑)")
        USER32.AppendMenuW(menu, MF_STRING, 3, "减小字号 (Ctrl+Alt+↓)")
        USER32.AppendMenuW(menu, MF_STRING, 4, "切换文字颜色 (Ctrl+Alt+C)")
        USER32.AppendMenuW(menu, MF_STRING, 5, "自定义文字颜色… (Ctrl+Alt+K)")
        USER32.AppendMenuW(menu, MF_STRING, 6, "恢复默认位置")
        USER32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        USER32.AppendMenuW(menu, MF_STRING, 7, "退出")
        point = wintypes.POINT()
        USER32.GetCursorPos(ctypes.byref(point))
        command = USER32.TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
            point.x, point.y, 0, self.hwnd, None,
        )
        USER32.DestroyMenu(menu)
        actions = {
            1: self.toggle_move_mode,
            2: lambda: self.change_font(2),
            3: lambda: self.change_font(-2),
            4: self.cycle_color,
            5: self.choose_color,
            6: self.reset_position,
            7: self.close,
        }
        action = actions.get(int(command))
        if action:
            action()

    def _tick(self) -> None:
        if self.closed:
            return
        with STATE_LOCK:
            RUNTIME["ticks"] = int(RUNTIME["ticks"]) + 1
            subtitle = str(STATE["text"])
            received = bool(STATE["received"])

        if not self.click_through:
            display = "移动模式：拖动文字，再按 F8 锁定"
        elif time.monotonic() < self.status_until:
            display = self.status_text
        elif received:
            display = subtitle
        else:
            display = "桌面歌词已启动\n请在 YouTube 开启 CC 字幕\nF8 移动｜F9 隐藏｜Ctrl+Alt+C 换色"

        with STATE_LOCK:
            RUNTIME["display"] = display
        if display != self.rendered_text:
            self._render(display)
        elif self.visible and display:
            USER32.SetWindowPos(
                self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )

    @staticmethod
    def _find_font() -> str:
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for filename in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "arialbd.ttf"):
            path = fonts / filename
            if path.exists():
                return str(path)
        return "arial.ttf"

    @staticmethod
    def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
        lines: list[str] = []
        for paragraph in text.splitlines() or [""]:
            if not paragraph:
                lines.append("")
                continue
            units = re.findall(r"[A-Za-z0-9][A-Za-z0-9'’._:/+\-]*\s*|\s+|.", paragraph)
            current = ""
            for unit in units:
                candidate = current + unit
                if current and draw.textlength(candidate, font=font) > max_width:
                    lines.append(current.rstrip())
                    current = unit.lstrip()
                else:
                    current = candidate
            if current.strip():
                lines.append(current.rstrip())
        return "\n".join(lines)

    def _render(self, text: str) -> None:
        self.rendered_text = text
        if not text:
            self.image_bytes = None
            self.image_width = 1
            self.image_height = 1
            USER32.ShowWindow(self.hwnd, SW_HIDE)
            return

        font_path = self._find_font()
        font = ImageFont.truetype(font_path, self.font_size)
        max_text_width = int(self.screen_width * 0.82)
        probe_image = Image.new("RGBA", (1, 1))
        probe = ImageDraw.Draw(probe_image)
        wrapped = self._wrap_text(probe, text, font, max_text_width)
        stroke = 3
        padding = 16
        spacing = 8
        bbox = probe.multiline_textbbox(
            (0, 0), wrapped, font=font, spacing=spacing,
            stroke_width=stroke, align="center",
        )
        text_width = int(max(1, bbox[2] - bbox[0]))
        text_height = int(max(1, bbox[3] - bbox[1]))
        width = int(min(self.screen_width, text_width + padding * 2))
        height = int(min(self.screen_height, text_height + padding * 2))
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.multiline_text(
            (width / 2, padding - bbox[1]),
            wrapped,
            font=font,
            fill=self.font_color,
            anchor="ma",
            align="center",
            spacing=spacing,
            stroke_width=stroke,
            stroke_fill=(0, 0, 0, 255),
        )
        red, green, blue, alpha = image.split()
        premultiplied = Image.merge("RGBA", (
            ImageChops.multiply(red, alpha),
            ImageChops.multiply(green, alpha),
            ImageChops.multiply(blue, alpha),
            alpha,
        ))
        self.image_bytes = premultiplied.tobytes("raw", "BGRA")
        self.image_width = width
        self.image_height = height
        with STATE_LOCK:
            RUNTIME["image_size"] = f"{width}x{height}"
        self._present()
        if self.visible:
            self._show(True)

    def _present(self) -> None:
        if not self.image_bytes:
            return
        x = int(self.center_ratio * self.screen_width - self.image_width / 2)
        y = int(self.bottom_ratio * self.screen_height - self.image_height)
        x = max(0, min(x, self.screen_width - self.image_width))
        y = max(0, min(y, self.screen_height - self.image_height))
        self.window_x, self.window_y = x, y

        screen_dc = USER32.GetDC(None)
        memory_dc = GDI32.CreateCompatibleDC(screen_dc)
        bitmap_info = BITMAPINFO()
        bitmap_info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bitmap_info.bmiHeader.biWidth = self.image_width
        bitmap_info.bmiHeader.biHeight = -self.image_height
        bitmap_info.bmiHeader.biPlanes = 1
        bitmap_info.bmiHeader.biBitCount = 32
        bitmap_info.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        bitmap = GDI32.CreateDIBSection(
            memory_dc, ctypes.byref(bitmap_info), DIB_RGB_COLORS,
            ctypes.byref(bits), None, 0,
        )
        old_bitmap = GDI32.SelectObject(memory_dc, bitmap)
        ctypes.memmove(bits, self.image_bytes, len(self.image_bytes))
        destination = wintypes.POINT(x, y)
        source = wintypes.POINT(0, 0)
        size = SIZE(self.image_width, self.image_height)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        self.last_update_ok = bool(USER32.UpdateLayeredWindow(
            self.hwnd, screen_dc, ctypes.byref(destination), ctypes.byref(size),
            memory_dc, ctypes.byref(source), 0, ctypes.byref(blend), ULW_ALPHA,
        ))
        self.last_update_error = int(KERNEL32.GetLastError())
        GDI32.SelectObject(memory_dc, old_bitmap)
        GDI32.DeleteObject(bitmap)
        GDI32.DeleteDC(memory_dc)
        USER32.ReleaseDC(None, screen_dc)
        USER32.SetWindowPos(
            self.hwnd, HWND_TOPMOST, x, y, self.image_width, self.image_height,
            SWP_NOACTIVATE,
        )

    def close(self) -> None:
        if not self.closed:
            self._save_config()
            USER32.DestroyWindow(self.hwnd)

    def run(self) -> None:
        message = wintypes.MSG()
        while USER32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            USER32.TranslateMessage(ctypes.byref(message))
            USER32.DispatchMessageW(ctypes.byref(message))


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass

    try:
        server = ThreadingHTTPServer((HOST, PORT), SubtitleRequestHandler)
    except OSError as error:
        try:
            with urllib.request.urlopen(f"http://{HOST}:{PORT}/health", timeout=1) as response:
                already_running = response.status == 200
        except OSError:
            already_running = False
        if already_running:
            USER32.MessageBoxW(
                None,
                "桌面歌词已经在运行。\n\n直接回到桌面查看即可，不要重复启动。\n按 Ctrl+Alt+Q 可以退出当前程序。",
                "YouTube 桌面歌词",
                0x00000040,
            )
            return
        raise SystemExit(f"Port {PORT} is unavailable. Close the other overlay instance first: {error}")

    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    window = DesktopLyricsWindow()
    print(f"Desktop lyrics receiver: http://{HOST}:{PORT}")
    print("F8: move/lock | F9: show/hide | Ctrl+Alt+Up/Down: font | Ctrl+Alt+C: color | Ctrl+Alt+Q: quit")
    try:
        window.run()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
