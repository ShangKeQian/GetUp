"""回归测试：「恢复默认」按钮此前从未连接 clicked，点击没有任何反应。

- 用假控件验证 _reset_defaults 的回填与落盘（含关闭开机自启的副作用）；
- 用真实窗口验证按钮确实接上了该槽函数。
"""
import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

from config import Config, DEFAULTS
from main_window import MainWindow

_app = QApplication.instance() or QApplication(sys.argv)


class _FakeSpin:
    def __init__(self, value):
        self._value = value

    def setValue(self, v):
        self._value = v

    def value(self):
        return self._value


class _FakeToggle:
    def __init__(self, checked):
        self._checked = checked

    def setChecked(self, v):
        self._checked = v

    def isChecked(self):
        return self._checked


def _make_window(path):
    """绕过 __init__，注入假控件与真实 Config。"""
    w = MainWindow.__new__(MainWindow)
    w._config = Config(path)
    w._on_save = None
    w._work_spin = _FakeSpin(50)
    w._break_spin = _FakeSpin(10)
    w._sleep_spin = _FakeSpin(60)
    w._startup_toggle = _FakeToggle(False)
    w._camera_toggle = _FakeToggle(True)
    w._camera_combo = MagicMock()
    w._camera_combo.currentData.return_value = None  # 关闭状态下拉框无有效数据
    w._save_btn = MagicMock()
    w._apply_camera_toggle = MagicMock()
    return w


def _write_config(path, **overrides):
    cfg = Config(path)
    for key, value in overrides.items():
        setattr(cfg, key, value)
    cfg.save()


def test_reset_defaults_restores_and_persists():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "config.json")
        _write_config(path, work_minutes=50, break_minutes=10,
                      sleep_timeout_minutes=60, camera_enabled=True, camera_index=3)

        w = _make_window(path)
        with patch("main_window.QSingleShotTimer"), patch("main_window.set_startup") as startup:
            w._reset_defaults()

        assert w._config.to_dict() == DEFAULTS
        assert Config(path).to_dict() == DEFAULTS, "恢复默认后应已落盘"
        w._apply_camera_toggle.assert_called_once_with(DEFAULTS["camera_enabled"])
        startup.assert_not_called()  # 开机自启本来就是默认关闭，无需动注册表


def test_reset_defaults_disables_startup():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "config.json")
        _write_config(path, startup_enabled=True)

        w = _make_window(path)
        w._startup_toggle = _FakeToggle(True)
        with patch("main_window.QSingleShotTimer"), patch("main_window.set_startup") as startup:
            w._reset_defaults()

        startup.assert_called_once_with(False)
        assert w._config.startup_enabled is False


def test_reset_button_is_connected():
    """真实窗口：点击「恢复默认」必须把配置恢复并落盘。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "config.json")
        _write_config(path, work_minutes=50, camera_enabled=True, camera_index=3)

        window = MainWindow(config=Config(path))
        window._reset_btn.click()

        assert Config(path).to_dict() == DEFAULTS
        assert window._camera_toggle.isChecked() is False
        assert window._camera_combo.isEnabled() is False
