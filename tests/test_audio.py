"""detectors.audio 单元测试：COM 管线全部 patch，不触碰真实音频设备。

is_audio_playing() 的三条约定：
- 峰值高于阈值才算"在播放声音"；
- 任何失败（无设备、COM 报错、读取失败、异常）都返回 False，绝不抛异常；
- 打开的峰值表指针在任何路径下都要释放。
"""
from unittest.mock import MagicMock, patch

import detectors.audio as audio

_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106


def _run(open_meter=None, read_peak=None, init_hr=0):
    """以 mock 化的 COM 环境运行 is_audio_playing()。

    返回 (结果, _release mock, _open_meter mock)。
    """
    ole32 = MagicMock()
    ole32.CoInitializeEx.return_value = init_hr
    open_mock = MagicMock(return_value=open_meter)
    read_mock = MagicMock(return_value=read_peak)
    with patch.object(audio, "_ole32", ole32), \
         patch.object(audio, "_open_meter", open_mock), \
         patch.object(audio, "_read_peak", read_mock), \
         patch.object(audio, "_release") as release:
        result = audio.is_audio_playing()
    return result, release, open_mock


def test_peak_above_threshold_is_playing():
    result, release, _ = _run(open_meter=MagicMock(), read_peak=0.5)
    assert result is True
    release.assert_called_once()


def test_peak_below_threshold_is_not_playing():
    assert _run(open_meter=MagicMock(), read_peak=0.0)[0] is False
    assert _run(open_meter=MagicMock(), read_peak=0.005)[0] is False


def test_no_audio_device_returns_false_without_release():
    """没有音频设备（或占位端点被真实性校验拒绝）：返回 False，不释放空指针。"""
    result, release, _ = _run(open_meter=None)
    assert result is False
    release.assert_not_called()


def test_read_failure_returns_false_and_releases_meter():
    result, release, _ = _run(open_meter=MagicMock(), read_peak=None)
    assert result is False
    release.assert_called_once()


def test_meter_released_when_read_raises():
    ole32 = MagicMock()
    ole32.CoInitializeEx.return_value = 0
    with patch.object(audio, "_ole32", ole32), \
         patch.object(audio, "_open_meter", return_value=MagicMock()), \
         patch.object(audio, "_read_peak", side_effect=OSError("device gone")), \
         patch.object(audio, "_release") as release:
        assert audio.is_audio_playing() is False
    release.assert_called_once()
    ole32.CoUninitialize.assert_called_once()


def test_open_failure_returns_false_and_uninitializes_com():
    ole32 = MagicMock()
    ole32.CoInitializeEx.return_value = 0
    with patch.object(audio, "_ole32", ole32), \
         patch.object(audio, "_open_meter", side_effect=OSError("boom")), \
         patch.object(audio, "_release"):
        assert audio.is_audio_playing() is False
    ole32.CoUninitialize.assert_called_once()


def test_sta_thread_gives_up_without_touching_devices():
    """线程已按 STA 初始化（RPC_E_CHANGED_MODE）时直接放弃，不打开设备。"""
    result, _, open_mock = _run(init_hr=_RPC_E_CHANGED_MODE)
    assert result is False
    open_mock.assert_not_called()


def test_non_windows_returns_false():
    with patch.object(audio, "_ole32", None):
        assert audio.is_audio_playing() is False


def test_guid_layout_is_little_endian():
    """GUID 结构必须与 Windows 的内存布局一致，否则 CoCreateInstance 找不到类。"""
    g = audio._guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    assert g.Data1 == 0xBCDE0395
    assert g.Data2 == 0xE52F
    assert g.Data3 == 0x467C
    assert bytes(g.Data4) == bytes.fromhex("8E3DC4579291692E")
