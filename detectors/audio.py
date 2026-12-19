"""音频输出活动检测（WASAPI 峰值表）。

只读取**默认播放设备**的混音峰值（0.0~1.0），回答"电脑此刻是否在播放声音"，
不采集任何音频内容、不打开音频流——一次 COM 调用读一个浮点数。

用途：摄像头监测关闭（或摄像头不可用）时，补充"人在电脑前"的证据——
看视频 / 听音乐 / 开会这类长时间不碰键鼠的场景，键鼠空闲轮询会误判为离开。

实现用 ctypes 直接调 WASAPI COM 接口，不引入 pycaw / comtypes 等额外依赖。
COM 对象每次调用现建现放（亚毫秒开销），因此没有需要跨线程释放的常驻指针，
也不存在默认设备切换 / 拔插后缓存指针失效的问题。
"""
import ctypes
import sys
from ctypes import wintypes

# 峰值高于此值视为"正在播放声音"（过滤数字静音与底噪）
_PEAK_THRESHOLD = 0.01

_CLSCTX_ALL = 0x17
_COINIT_MULTITHREADED = 0x0
# EDataFlow / ERole 枚举值
_E_RENDER = 0
_E_CONSOLE = 0


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> _GUID:
    """从 '{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}' 构造 GUID 结构。"""
    a, b, c, d, e = text.strip("{}").split("-")
    return _GUID(int(a, 16), int(b, 16), int(c, 16),
                 (ctypes.c_ubyte * 8)(*bytes.fromhex(d + e)))


_CLSID_MM_DEVICE_ENUMERATOR = _guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
_IID_IMM_DEVICE_ENUMERATOR = _guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
_IID_IAUDIO_METER_INFORMATION = _guid("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
_IID_IAUDIO_SESSION_MANAGER2 = _guid("{77AA99A0-1BD6-484F-8BC7-2C654E9A96E2}")

if sys.platform == "win32":
    _ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    _ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    _ole32.CoInitializeEx.restype = ctypes.c_long
    _ole32.CoUninitialize.argtypes = ()
    _ole32.CoUninitialize.restype = None
    _ole32.CoCreateInstance.argtypes = (
        ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
    )
    _ole32.CoCreateInstance.restype = ctypes.c_long
else:  # pragma: no cover - 非 Windows 平台不做音频检测
    _ole32 = None


def _vtable(ptr, index, restype, argtypes):
    """取 COM 对象 vtable 中第 index 个方法并按给定签名包装。"""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(ptr):
    """IUnknown::Release（vtable 索引 2）。"""
    if ptr:
        _vtable(ptr, 2, ctypes.c_ulong, ())(ptr)


def _open_meter():
    """返回默认播放设备的 IAudioMeterInformation 指针；失败返回 None。

    枚举器与设备对象在此函数内即用即放，只把峰值表指针交给调用方。
    """
    if _ole32 is None:
        return None
    enumerator = ctypes.c_void_p()
    hr = _ole32.CoCreateInstance(
        ctypes.byref(_CLSID_MM_DEVICE_ENUMERATOR), None, _CLSCTX_ALL,
        ctypes.byref(_IID_IMM_DEVICE_ENUMERATOR), ctypes.byref(enumerator),
    )
    if hr != 0 or not enumerator:
        return None
    device = ctypes.c_void_p()
    try:
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint（vtable 索引 4）
        get_default = _vtable(enumerator, 4, ctypes.c_long, (
            ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
        ))
        hr = get_default(enumerator, _E_RENDER, _E_CONSOLE, ctypes.byref(device))
        if hr != 0 or not device:
            return None
        try:
            # IMMDevice::Activate（vtable 索引 3）
            activate = _vtable(device, 3, ctypes.c_long, (
                ctypes.POINTER(_GUID), wintypes.DWORD, ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            ))
            # 真实性校验：无音频硬件的机器（虚拟机 / 远程桌面）会提供一个占位端点，
            # 它暴露峰值表却恒定返回噪声读数（实测 0.08~0.16），会让"有人"判定永远
            # 成立。真实音频设备必然支持会话管理器（音量合成器就靠它），用它区分。
            manager = ctypes.c_void_p()
            hr = activate(device, ctypes.byref(_IID_IAUDIO_SESSION_MANAGER2),
                          _CLSCTX_ALL, None, ctypes.byref(manager))
            if hr != 0 or not manager:
                return None
            _release(manager)

            meter = ctypes.c_void_p()
            hr = activate(device, ctypes.byref(_IID_IAUDIO_METER_INFORMATION),
                          _CLSCTX_ALL, None, ctypes.byref(meter))
            if hr != 0 or not meter:
                return None
            return meter
        finally:
            _release(device)
    finally:
        _release(enumerator)


def _read_peak(meter):
    """读取峰值表当前峰值；失败返回 None。

    IAudioMeterInformation::GetPeakValue（vtable 索引 3）。
    """
    peak = ctypes.c_float()
    get_peak = _vtable(meter, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_float),))
    hr = get_peak(meter, ctypes.byref(peak))
    if hr != 0:
        return None
    return peak.value


def is_audio_playing() -> bool:
    """默认播放设备此刻是否在播放声音。

    无音频设备、COM 不可用或任何调用失败时返回 False（视作"没有音频信号"），
    调用方退回键鼠判定；本函数永不抛异常。
    """
    if _ole32 is None:
        return False
    try:
        hr = _ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
        if hr not in (0, 1):
            # RPC_E_CHANGED_MODE 等：当前线程已按 STA 初始化，放弃本次检测
            return False
        try:
            meter = _open_meter()
            if meter is None:
                return False
            try:
                peak = _read_peak(meter)
            finally:
                _release(meter)
        finally:
            _ole32.CoUninitialize()
    except Exception:
        return False
    return peak is not None and peak > _PEAK_THRESHOLD
