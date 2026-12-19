"""Background window-scoped messaging and accessibility for the official Windows client.

Never steals foreground focus, moves the system mouse pointer, or injects global SendInput.
"""

import ctypes as ct
import sys
import time
from contextlib import contextmanager
from ctypes import wintypes as wt
from pathlib import Path

from . import player
from .errors import CliError

WM_SETFOCUS = 0x0007
WM_KILLFOCUS = 0x0008
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEWHEEL = 0x020A

MK_LBUTTON = 0x0001
VK_BACK = 0x08
VK_RETURN = 0x0D
VK_END = 0x23
VK_HOME = 0x24
VK_DELETE = 0x2E

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SW_SHOWMINNOACTIVE = 7
HWND_BOTTOM = wt.HWND(1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010


def wait_for(probe, seconds: float):
    deadline = time.monotonic() + seconds
    while True:
        result = probe()
        if result or time.monotonic() >= deadline:
            return result
        time.sleep(0.15)


def _signature(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.argtypes = arguments
    function.restype = result


def _make_lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


class Client:
    def __init__(self):
        if sys.platform != "win32":
            raise CliError("DESKTOP_UNAVAILABLE", reason="windows_required")
        try:
            from comtypes import COMError
            from comtypes.client import CreateObject, GetModule
        except ImportError:
            raise CliError("DESKTOP_UNAVAILABLE", reason="uia_dependency_missing") from None
        try:
            self.types = GetModule("UIAutomationCore.dll")
            self.automation = CreateObject(self.types.CUIAutomation, interface=self.types.IUIAutomation)
        except (COMError, OSError):
            raise CliError("DESKTOP_UNAVAILABLE", reason="uia_initialization") from None
        self.uia_error = COMError
        self.walker = self.automation.ControlViewWalker
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.kernel = ct.WinDLL("kernel32", use_last_error=True)
        _signature(self.user, "GetForegroundWindow", wt.HWND)
        _signature(self.user, "GetWindowRect", wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
        _signature(self.user, "IsWindow", wt.BOOL, wt.HWND)
        _signature(self.user, "IsWindowVisible", wt.BOOL, wt.HWND)
        _signature(self.user, "IsIconic", wt.BOOL, wt.HWND)
        _signature(self.user, "ShowWindow", wt.BOOL, wt.HWND, ct.c_int)
        _signature(self.user, "SetWindowPos", wt.BOOL, wt.HWND, wt.HWND, ct.c_int, ct.c_int,
                   ct.c_int, ct.c_int, wt.UINT)
        _signature(self.user, "ScreenToClient", wt.BOOL, wt.HWND, ct.POINTER(wt.POINT))
        _signature(self.user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        _signature(self.user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ct.POINTER(wt.DWORD))
        _signature(self.user, "SetThreadDpiAwarenessContext", wt.HANDLE, wt.HANDLE)
        _signature(self.kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        _signature(self.kernel, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD,
                   wt.LPWSTR, ct.POINTER(wt.DWORD))
        _signature(self.kernel, "CreateMutexW", wt.HANDLE, wt.LPVOID, wt.BOOL, wt.LPCWSTR)
        _signature(self.kernel, "WaitForSingleObject", wt.DWORD, wt.HANDLE, wt.DWORD)
        _signature(self.kernel, "ReleaseMutex", wt.BOOL, wt.HANDLE)
        _signature(self.kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
        self.hwnd = None
        self.root = None
        self._was_iconic = False
        self._was_hidden = False
        self._fg_before = None
        self.foreground_preserved = True

    @contextmanager
    def interaction(self):
        mutex = self.kernel.CreateMutexW(None, False, r"Local\qqmusic-agent-desktop")
        if not mutex:
            raise CliError("DESKTOP_UNAVAILABLE", reason="lock_unavailable")
        locked = self.kernel.WaitForSingleObject(mutex, 0) in (0, 0x80)
        dpi = None
        try:
            if not locked:
                raise CliError("DESKTOP_BUSY")
            dpi = self.user.SetThreadDpiAwarenessContext(wt.HANDLE(-4))
            self._fg_before = self.user.GetForegroundWindow()
            self._was_iconic = False
            self._was_hidden = False
            self.foreground_preserved = True
            try:
                yield
            finally:
                if self.hwnd and self.user.IsWindow(self.hwnd):
                    self.user.PostMessageW(self.hwnd, WM_KILLFOCUS, 0, 0)
                    if self._was_hidden:
                        self.user.ShowWindow(self.hwnd, SW_HIDE)
                    elif self._was_iconic:
                        self.user.ShowWindow(self.hwnd, SW_SHOWMINNOACTIVE)
                fg_after = self.user.GetForegroundWindow()
                self.foreground_preserved = (
                    self._fg_before is None
                    or fg_after == self._fg_before
                    or fg_after != self.hwnd
                )
        except self.uia_error as error:
            raise CliError("DESKTOP_UNAVAILABLE", reason="uia_changed", hresult=error.hresult) from None
        finally:
            if dpi:
                self.user.SetThreadDpiAwarenessContext(dpi)
            if locked:
                self.kernel.ReleaseMutex(mutex)
            self.kernel.CloseHandle(mutex)

    def find(self, parent, *, role: int | None = None, name: str | None = None, visible: bool = True):
        conditions = []
        if role is not None:
            conditions.append(self.automation.CreatePropertyCondition(self.types.UIA_ControlTypePropertyId, role))
        if name is not None:
            conditions.append(self.automation.CreatePropertyCondition(self.types.UIA_NamePropertyId, name))
        if len(conditions) == 2:
            condition = self.automation.CreateAndCondition(*conditions)
        else:
            condition = conditions[0] if conditions else self.automation.CreateTrueCondition()
        items = parent.FindAll(self.types.TreeScope_Descendants, condition)
        elements = [items.GetElement(index) for index in range(items.Length)]
        return [element for element in elements if not element.CurrentIsOffscreen] if visible else elements

    def _process_path(self, hwnd):
        process_id = wt.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ct.byref(process_id))
        handle = self.kernel.OpenProcess(0x1000, False, process_id.value)
        if not handle:
            return None
        try:
            buffer = ct.create_unicode_buffer(32768)
            size = wt.DWORD(len(buffer))
            if self.kernel.QueryFullProcessImageNameW(handle, 0, buffer, ct.byref(size)):
                return Path(buffer.value)
        finally:
            self.kernel.CloseHandle(handle)
        return None

    def _main_window(self, path: Path):
        visible_candidates = []
        hidden_candidates = []

        @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def visit(hwnd, _):
            name = ct.create_unicode_buffer(64)
            self.user.GetClassNameW(hwnd, name, len(name))
            if name.value == "TXGuiFoundation" and self._process_path(hwnd) == path:
                if self.user.IsWindowVisible(hwnd):
                    visible_candidates.append(hwnd)
                else:
                    hidden_candidates.append(hwnd)
            return True

        self.user.EnumWindows(visit, 0)

        def probe(candidates):
            windows = []
            for hwnd in candidates:
                root = self.automation.ElementFromHandle(hwnd)
                if self.find(root, role=self.types.UIA_ButtonControlTypeId, name="播放队列", visible=False):
                    windows.append((hwnd, root))
            if len(windows) > 1:
                raise CliError("DESKTOP_TARGET_AMBIGUOUS", target="window")
            return windows[0] if windows else None

        return probe(visible_candidates) or probe(hidden_candidates)

    def open(self, *, allow_launch: bool = True):
        path = player.executable()
        if path is None:
            raise CliError("PLAYER_NOT_INSTALLED")
        path = path.resolve()
        window = self._main_window(path)
        if window is None:
            if not allow_launch:
                raise CliError("PLAYER_NOT_RUNNING", message="没有可连接的 QQ 音乐窗口。可打开官方歌曲页，或自行启动 QQ 音乐。")
            player.launch(background=True)
            window = wait_for(lambda: self._main_window(path), 12)
        if window is None:
            raise CliError("DESKTOP_UNAVAILABLE", reason="main_window_missing")
        self.hwnd, self.root = window
        self._was_hidden = not bool(self.user.IsWindowVisible(self.hwnd))
        self._was_iconic = bool(self.user.IsIconic(self.hwnd))
        # Restore minimized or tray-hidden windows without activating or stealing focus.
        if self._was_hidden or self._was_iconic:
            self.user.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            self.user.SetWindowPos(
                self.hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
            wait_for(
                lambda: bool(self.user.IsWindowVisible(self.hwnd)) and not bool(self.user.IsIconic(self.hwnd)),
                1.5,
            )
            time.sleep(0.2)

    def _require_window(self):
        if not self.hwnd or not self.user.IsWindow(self.hwnd):
            raise CliError("DESKTOP_UNAVAILABLE", reason="main_window_missing")

    def _post(self, msg: int, wparam: int, lparam: int):
        self._require_window()
        if not self.user.PostMessageW(self.hwnd, msg, wparam, lparam):
            raise CliError("DESKTOP_UNAVAILABLE", reason="input_delivery_failed")

    def _client_lparam(self, element, *, leading: bool = False) -> int:
        self._require_window()
        rect = element.CurrentBoundingRectangle
        if element.CurrentIsOffscreen or rect.left >= rect.right or rect.top >= rect.bottom:
            raise CliError("DESKTOP_UNAVAILABLE", reason="control_offscreen")
        half_width = (rect.right - rect.left) // 2
        half_height = (rect.bottom - rect.top) // 2
        x = rect.left + (min(half_width, half_height) if leading else half_width)
        point = wt.POINT(x, rect.top + half_height)
        if not self.user.ScreenToClient(self.hwnd, ct.byref(point)):
            raise CliError("DESKTOP_UNAVAILABLE", reason="coordinate_mapping_failed")
        return _make_lparam(point.x, point.y)

    def move_to(self, element, *, leading: bool = False):
        lparam = self._client_lparam(element, leading=leading)
        self._post(WM_MOUSEMOVE, 0, lparam)

    def click_screen(self, x: int, y: int):
        self._require_window()
        point = wt.POINT(int(x), int(y))
        if not self.user.ScreenToClient(self.hwnd, ct.byref(point)):
            raise CliError("DESKTOP_UNAVAILABLE", reason="coordinate_mapping_failed")
        lparam = _make_lparam(point.x, point.y)
        self._post(WM_MOUSEMOVE, 0, lparam)
        time.sleep(0.025)
        self._post(WM_LBUTTONDOWN, MK_LBUTTON, lparam)
        time.sleep(0.025)
        self._post(WM_LBUTTONUP, 0, lparam)

    def scroll_down(self, notches: int = 5):
        self._require_window()
        rect = wt.RECT()
        if not self.user.GetWindowRect(self.hwnd, ct.byref(rect)):
            return
        sx = (rect.left + rect.right) // 2
        sy = (rect.top + rect.bottom) // 2
        # WM_MOUSEWHEEL takes screen coordinates in lParam and signed wheel delta in high word of wParam.
        delta = (-120 * notches) & 0xFFFF
        wparam = delta << 16
        lparam = _make_lparam(sx, sy)
        self._post(WM_MOUSEWHEEL, wparam, lparam)

    def click(self, element, *, leading: bool = False):
        if not element.CurrentIsEnabled:
            raise CliError("DESKTOP_UNAVAILABLE", reason="control_disabled")
        lparam = self._client_lparam(element, leading=leading)
        self._post(WM_MOUSEMOVE, 0, lparam)
        time.sleep(0.025)
        self._post(WM_LBUTTONDOWN, MK_LBUTTON, lparam)
        time.sleep(0.025)
        self._post(WM_LBUTTONUP, 0, lparam)

    def _post_key(self, vk: int, scan: int, *, extended: bool = False):
        ext = 0x01000000 if extended else 0
        down_lp = 0x00000001 | (scan << 16) | ext
        up_lp = 0xC0000001 | (scan << 16) | ext
        self._post(WM_KEYDOWN, vk, down_lp)
        self._post(WM_KEYUP, vk, up_lp)

    def search(self, query: str):
        edits = self.find(self.root, role=self.types.UIA_EditControlTypeId)
        toolbar_edits = []
        for edit in edits:
            parent = self.walker.GetParentElement(edit)
            if parent and self.find(parent, role=self.types.UIA_ButtonControlTypeId, name="后退"):
                toolbar_edits.append(edit)
        if len(toolbar_edits) != 1:
            raise CliError("DESKTOP_UNAVAILABLE", reason="search_box_missing_or_ambiguous")
        edit = toolbar_edits[0]
        value = edit.GetCurrentPattern(self.types.UIA_ValuePatternId).QueryInterface(
            self.types.IUIAutomationValuePattern)

        # Focus search input strictly inside the background window without activating OS foreground.
        self.click(edit)
        time.sleep(0.08)
        self._post(WM_SETFOCUS, 0, 0)
        time.sleep(0.06)

        existing = value.CurrentValue or ""
        if existing:
            self._post_key(VK_END, 0x4F, extended=True)
            for _ in range(max(len(existing) + 4, 16)):
                self._post_key(VK_BACK, 0x0E)
            if not wait_for(lambda: not (value.CurrentValue or ""), 0.6):
                remaining = value.CurrentValue or ""
                self._post_key(VK_HOME, 0x47, extended=True)
                for _ in range(len(remaining) + 4):
                    self._post_key(VK_DELETE, 0x53, extended=True)
                wait_for(lambda: not (value.CurrentValue or ""), 0.6)

        encoded = query.encode("utf-16-le")
        for index in range(0, len(encoded), 2):
            unit = int.from_bytes(encoded[index:index + 2], "little")
            self._post(WM_CHAR, unit, 1)

        if not wait_for(lambda: value.CurrentValue == query, 1.5):
            raise CliError("DESKTOP_UNAVAILABLE", reason="search_query_not_entered")
        self._post_key(VK_RETURN, 0x1C)
