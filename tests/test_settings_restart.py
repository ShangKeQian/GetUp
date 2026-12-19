"""回归测试：保存设置后按变更范围最小化重启。

- 配置未变 → 什么都不做（点一次保存不应清空工作进度）；
- 仅在位检测相关项变更 → 只重建检测器，保留 TimerEngine 与遮罩；
- 计时相关项变更 → 全量重建（遮罩需按新的休息时长重建）。
"""
import threading
from unittest.mock import MagicMock, patch

from main import GetUpApp


def _make_app():
    """按现有测试惯例绕过 __init__ 构造 mock 化的 GetUpApp。"""
    app = GetUpApp.__new__(GetUpApp)
    app._lock = threading.Lock()
    app._running = False
    app._tick_generation = 1
    app._tick_thread = None
    app._last_presence = True
    app._last_sleeping = False
    app._config = MagicMock()
    app._config.work_minutes = 25
    app._config.break_minutes = 2
    app._config.camera_index = 0
    app._config.camera_enabled = False
    app._config.sleep_timeout_minutes = 15
    app._timer = MagicMock()
    app._detector = MagicMock()
    app._overlay = MagicMock()
    app._tray = MagicMock()
    app._main_window = MagicMock()
    app._ui_cb = MagicMock()
    app._bind_timer_callbacks = MagicMock()
    app._applied = app._config_snapshot()
    app._restart_detection = MagicMock()
    return app


def test_unchanged_config_does_not_restart():
    app = _make_app()
    app._on_settings_saved()
    app._restart_detection.assert_not_called()


def test_camera_toggle_restarts_detector_only():
    app = _make_app()
    app._config.camera_enabled = True
    app._on_settings_saved()
    app._restart_detection.assert_called_once_with(keep_timer=True)


def test_camera_index_and_sleep_timeout_restart_detector_only():
    for key, value in (("camera_index", 2), ("sleep_timeout_minutes", 30)):
        app = _make_app()
        setattr(app._config, key, value)
        app._on_settings_saved()
        app._restart_detection.assert_called_once_with(keep_timer=True)


def test_timer_change_triggers_full_restart():
    for key, value in (("work_minutes", 45), ("break_minutes", 5)):
        app = _make_app()
        setattr(app._config, key, value)
        app._on_settings_saved()
        app._restart_detection.assert_called_once_with(keep_timer=False)


def test_mixed_change_triggers_full_restart():
    app = _make_app()
    app._config.camera_enabled = True
    app._config.work_minutes = 45
    app._on_settings_saved()
    app._restart_detection.assert_called_once_with(keep_timer=False)


def test_applied_snapshot_is_updated_after_save():
    """保存后快照跟进，重复保存同一配置不再触发重启。"""
    app = _make_app()
    app._config.camera_enabled = True
    app._on_settings_saved()
    app._restart_detection.reset_mock()
    app._on_settings_saved()
    app._restart_detection.assert_not_called()


def test_keep_timer_preserves_timer_and_overlay():
    """keep_timer=True：只换检测器，TimerEngine / 遮罩及其回调原样保留。"""
    app = _make_app()
    app._restart_detection = GetUpApp._restart_detection.__get__(app)
    old_timer, old_overlay = app._timer, app._overlay
    app._config.camera_enabled = True

    with patch("main.PresenceDetector") as detector_cls:
        app._restart_detection(keep_timer=True)

    assert app._timer is old_timer
    assert app._overlay is old_overlay
    assert app._detector is detector_cls.return_value
    assert old_timer.on_show_overlay is not None, "keep_timer 时不应断开旧 timer 回调"
    old_overlay.destroy_overlay.assert_not_called()
