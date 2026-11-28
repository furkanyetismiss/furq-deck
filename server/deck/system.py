"""PC performance (CPU/RAM/GPU/VRAM) and monitor brightness (DDC/CI).

No admin rights or vendor SDKs: psutil + Windows PDH counters for the GPU
(works for AMD/NVIDIA/Intel), dxva2 for brightness. Temperatures need a
kernel driver, so they are intentionally not offered.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

import psutil

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- GPU via PDH
_pdh = ctypes.windll.pdh
PDH_FMT_DOUBLE = 0x00000200
PDH_MORE_DATA = 0x800007D2


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]


class _PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _PDH_FMT_COUNTERVALUE)]


class _GpuCounters:
    """Wildcard PDH counters; the first collect primes rate counters."""

    def __init__(self) -> None:
        self.query = wintypes.HANDLE()
        self.util = wintypes.HANDLE()
        self.vram = wintypes.HANDLE()
        self.ok = False
        try:
            if _pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
                return
            _pdh.PdhAddEnglishCounterW(self.query, r"\GPU Engine(*engtype_3D)\Utilization Percentage", 0,
                                       ctypes.byref(self.util))
            _pdh.PdhAddEnglishCounterW(self.query, r"\GPU Adapter Memory(*)\Dedicated Usage", 0,
                                       ctypes.byref(self.vram))
            _pdh.PdhCollectQueryData(self.query)
            self.ok = True
        except OSError:
            log.warning("PDH unavailable", exc_info=True)

    def _array(self, counter) -> list[float]:
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        status = _pdh.PdhGetFormattedCounterArrayW(counter, PDH_FMT_DOUBLE, ctypes.byref(size),
                                                    ctypes.byref(count), None)
        if (status & 0xFFFFFFFF) != PDH_MORE_DATA or not size.value:
            return []
        buf = (ctypes.c_byte * size.value)()
        if _pdh.PdhGetFormattedCounterArrayW(counter, PDH_FMT_DOUBLE, ctypes.byref(size),
                                             ctypes.byref(count), buf) != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
        return [items[i].FmtValue.doubleValue for i in range(count.value) if items[i].FmtValue.CStatus in (0, 1)]

    def sample(self) -> tuple[float | None, float | None]:
        if not self.ok or _pdh.PdhCollectQueryData(self.query) != 0:
            return None, None
        util = self._array(self.util)
        vram = self._array(self.vram)
        gpu = min(100.0, sum(util)) if util else None
        return gpu, (max(vram) / 2**30 if vram else None)


_gpu: _GpuCounters | None = None
_gpu_lock = threading.Lock()


def perf() -> dict:
    """CPU %, RAM %/GB, GPU 3D %, dedicated VRAM GB (None when unavailable)."""
    global _gpu
    with _gpu_lock:
        if _gpu is None:
            _gpu = _GpuCounters()
        gpu, vram = _gpu.sample()
    mem = psutil.virtual_memory()
    return {
        "cpu": round(psutil.cpu_percent(interval=None)),
        "ram": round(mem.percent),
        "ram_used_gb": round(mem.used / 2**30, 1),
        "ram_total_gb": round(mem.total / 2**30, 1),
        "gpu": None if gpu is None else round(gpu),
        "vram_gb": None if vram is None else round(vram, 1),
    }


# ---------------------------------------------------------------- brightness (DDC/CI)
_dxva2 = ctypes.windll.dxva2
_user32 = ctypes.windll.user32


class _PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [("hPhysicalMonitor", wintypes.HANDLE), ("szPhysicalMonitorDescription", ctypes.c_wchar * 128)]


_MonitorEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)


def _with_monitors(fn) -> list:
    """Call fn(index, name, handle) for every physical monitor, always releasing handles."""
    hmons = []

    def collect(hmon, _dc, _rect, _lp):
        hmons.append(hmon)
        return True

    _user32.EnumDisplayMonitors(None, None, _MonitorEnumProc(collect), 0)
    results, index = [], 0
    for hmon in hmons:
        n = wintypes.DWORD()
        if not _dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(n)) or not n.value:
            continue
        arr = (_PHYSICAL_MONITOR * n.value)()
        if not _dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, n.value, arr):
            continue
        try:
            for pm in arr:
                results.append(fn(index, pm.szPhysicalMonitorDescription or f"Monitör {index + 1}",
                                  pm.hPhysicalMonitor))
                index += 1
        finally:
            _dxva2.DestroyPhysicalMonitors(n.value, arr)
    return results


def _range(handle) -> tuple[int, int, int] | None:
    lo, cur, hi = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    if _dxva2.GetMonitorBrightness(handle, ctypes.byref(lo), ctypes.byref(cur), ctypes.byref(hi)) \
            and hi.value > lo.value:
        return lo.value, cur.value, hi.value
    return None


def monitors() -> list[dict]:
    """[{index, name, brightness 0-100 or None when DDC/CI is unsupported}]."""
    def read(i, name, handle):
        r = _range(handle)
        value = None if r is None else round((r[1] - r[0]) * 100 / (r[2] - r[0]))
        return {"index": i, "name": name, "brightness": value}
    return _with_monitors(read)


def set_brightness(index: int, value: int) -> None:
    value = max(0, min(100, int(value)))

    def write(i, _name, handle):
        if i != index:
            return False
        r = _range(handle)
        if r is None:
            raise ValueError("bu monitör DDC/CI parlaklık ayarını desteklemiyor")
        return bool(_dxva2.SetMonitorBrightness(handle, r[0] + (r[2] - r[0]) * value // 100))

    if not any(_with_monitors(write)):
        raise ValueError("monitör bulunamadı ya da ayar uygulanamadı")


# ---------------------------------------------------------------- Wake-on-LAN MAC
def mac_address() -> str:
    """Primary active NIC MAC address as AA:BB:CC:DD:EE:FF (prefers Ethernet), or ''."""
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except Exception:
        return ""
    candidates: list[tuple[int, str]] = []
    for name, items in addrs.items():
        st = stats.get(name)
        if not st or not st.isup:
            continue
        lname = name.lower()
        if any(skip in lname for skip in ("loopback", "virtual", "vethernet", "vmware", "wsl", "tailscale", "vpn")):
            continue
        has_ipv4 = any(a.family.name == "AF_INET" and not a.address.startswith(("127.", "169.254.")) for a in items)
        if not has_ipv4:
            continue
        mac = next((a.address for a in items if a.family.name == "AF_LINK" and len(a.address) >= 17), "")
        if not mac:
            continue
        norm = mac.replace("-", ":").upper()
        if norm == "00:00:00:00:00:00":
            continue
        prio = 0 if ("ethernet" in lname or "eth" in lname) else 1
        candidates.append((prio, norm))
    candidates.sort()
    return candidates[0][1] if candidates else ""
