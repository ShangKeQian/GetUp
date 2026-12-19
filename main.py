import os
import sys
import time
import threading
import traceback
from collections import deque
from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from PySide6.QtCore import Qt, QObject, Signal, Slot
from config import Config
from timer import TimerEngine, State as TimerState
from detectors.presence import PresenceDetector
from overlay import OverlayManager
from main_window import MainWindow
from tray import SystemTray, create_app_icon


class _CallbackSignal(QObject):
    """跨线程回调分发器：通过 Qt 信号槽将回调安全投递到主线程执行。"""
    fired = Signal()

    def __init__(self):
        super().__init__()
        self._callbacks = deque()
        self._pending = False
        self._lock = threading.Lock()
        self.fired.connect(self._drain, type=Qt.ConnectionType.QueuedConnection)

    def post(self, fn):
        with self._lock:
            self._callbacks.append(fn)
            need_emit = not self._pending
            self._pending = True
        if need_emit:
            self.fired.emit()

    @Slot()
    def _drain(self):
        with self._lock:
            self._pending = False
            callbacks = list(self._callbacks)
            self._callbacks.clear()
        for cb in callbacks:
            try:
                cb()
            except Exception:
                traceback.print_exc()


class GetUpApp:
    def __init__(self):
        self._app = QApplication(sys.argv)
        self._app.setQuitOnLastWindowClosed(False)
        self._app.setWindowIcon(create_app_icon())
        self._ui_cb = _CallbackSignal()

        self._config = Config()
        self._applied = self._config_snapshot()
        self._timer = TimerEngine(
            work_minutes=self._config.work_minutes,
            break_minutes=self._config.break_minutes,
        )
        self._detector = PresenceDetector(
            camera_index=self._config.camera_index,
            sleep_timeout_minutes=self._config.sleep_timeout_minutes,
            camera_enabled=self._config.camera_enabled,
        )

        self._overlay = OverlayManager(
            break_minutes=self._config.break_minutes,
            on_close=self._on_overlay_close,
        )
        self._bind_timer_callbacks()

        self._main_window = MainWindow(
            config=self._config,
            on_save=self._on_settings_saved,
        )

        self._tray = SystemTray(
            config=self._config,
            timer=self._timer,
            on_toggle=self._toggle_detection,
            on_quit=self._quit,
            on_settings=self._open_main_window,
            on_wake=self._wake_from_sleep,
            on_manual_break=self._manual_break,
        )
        self._tray.show()
        self._check_tray()

        self._tick_thread = None
        self._lock = threading.Lock()
        self._running = False
        self._tick_generation = 0
        self._last_presence = None
        self._last_sleeping = False

    def _check_tray(self):
        """托盘可用性自检：未注册成功时留痕，便于定位"进程在、托盘无图标"。

        窗口模式（console=False）下 stderr 无处可去，故同时写入配置文件同目录的
        getup.log。正常启动不产生任何输出。
        """
        available = QSystemTrayIcon.isSystemTrayAvailable()
        visible = self._tray.isVisible()
        if available and visible:
            return
        message = (
            f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 托盘图标未注册 "
            f"(systemTrayAvailable={available}, visible={visible})\n"
        )
        print(message, end="", file=sys.stderr)
        try:
            with open(os.path.join(os.path.dirname(self._config.path), "getup.log"),
                      "a", encoding="utf-8") as f:
                f.write(message)
        except OSError:
            pass

    def _toggle_detection(self):
        """暂停/恢复监控。

        修复要点：
        - 暂停时保留 TimerEngine 实例，不丢失工作进度（M5）
        - 检测器重建移入锁内，避免快速切换导致新线程捕获旧检测器（H1）
        - 所有共享状态访问均在锁内（H2）
        """
        old_thread = None
        old_detector = None
        with self._lock:
            if self._running:
                # 暂停：停止 tick 线程，保留 timer 进度
                self._running = False
                self._tick_generation += 1
                old_thread = self._tick_thread
                old_detector = self._detector
                # 重建新检测器供下次恢复使用
                self._detector = PresenceDetector(
                    camera_index=self._config.camera_index,
                    sleep_timeout_minutes=self._config.sleep_timeout_minutes,
                    camera_enabled=self._config.camera_enabled,
                )
                self._tray.update_paused()
            else:
                # 恢复：复用现有 timer（保留 elapsed），启动新线程
                self._running = True
                self._tick_generation += 1
                self._tray.update_presence(True)
                self._tick_thread = threading.Thread(
                    target=self._tick_loop, args=(self._tick_generation,), daemon=True
                )
                self._tick_thread.start()
            self._tray.update_running(self._running)

        # 锁外后台回收旧线程与旧检测器，避免 join 阻塞主线程导致 UI 冻结（P2）
        if old_thread or old_detector:
            self._reap_worker(old_thread, old_detector)

    def _reap_worker(self, old_thread, old_detector):
        """后台回收旧 tick 线程与旧检测器。

        join 与 close 可能耗时（tick 线程可能卡在摄像头打开 1.5-2.5s），
        放到后台 daemon 线程执行，避免阻塞 Qt 主线程导致 UI 冻结。
        PresenceDetector.close() 幂等（_closed 守卫），与 tick 线程 finally
        中的 close 不会冲突。
        """
        def _reap():
            if old_thread and old_thread.is_alive():
                old_thread.join(timeout=3)
            if old_detector:
                old_detector.close()
        threading.Thread(target=_reap, daemon=True).start()

    def _tick_loop(self, generation):
        """tick 线程：在锁内快照 detector/timer，循环条件也在锁内检查（H2）。"""
        with self._lock:
            detector = self._detector
            timer = self._timer

        try:
            while True:
                with self._lock:
                    if not self._running or self._tick_generation != generation:
                        break
                try:
                    person_present = detector.tick()

                    if person_present:
                        timer.on_person_detected()
                    else:
                        timer.on_person_absent()

                    timer.tick()

                    with self._lock:
                        last_presence = self._last_presence
                        last_sleeping = self._last_sleeping
                        presence_changed = (person_present != last_presence
                                            or detector.is_sleeping != last_sleeping)
                        if presence_changed:
                            self._last_presence = person_present
                            self._last_sleeping = detector.is_sleeping
                            sleeping_now = detector.is_sleeping

                    if presence_changed:
                        self._ui_cb.post(lambda s=sleeping_now: self._tray.update_sleeping(s))
                        self._update_main_window_status()
                except Exception:
                    traceback.print_exc()
                time.sleep(1)
        finally:
            detector.close()

    def _bind_timer_callbacks(self):
        self._timer.on_show_overlay = self._show_overlay
        self._timer.on_update_countdown = self._update_countdown
        self._timer.on_update_work_time = self._update_work_time
        self._timer.on_close_overlay = self._close_overlay
        self._timer.on_reset_work_time = self._reset_work_time

    def _show_overlay(self):
        self._ui_cb.post(self._overlay.show_overlay)

    def _update_countdown(self, seconds):
        self._ui_cb.post(lambda: self._overlay.update_countdown(seconds))

    def _update_work_time(self, elapsed):
        self._ui_cb.post(lambda: self._main_window.update_work_countdown(elapsed))
        self._ui_cb.post(lambda: self._tray.update_work_elapsed(elapsed, self._timer.remaining_seconds))

    def _reset_work_time(self):
        self._ui_cb.post(self._main_window.reset_countdown)

    def _close_overlay(self):
        self._ui_cb.post(self._overlay.destroy_overlay)

    def _manual_break(self):
        self._timer.manual_break()

    def _on_overlay_close(self):
        self._timer.on_overlay_dismissed()

    def _update_main_window_status(self):
        """锁外调用：快照状态并投递 UI 更新。自行获取锁。"""
        with self._lock:
            sleeping = self._last_sleeping
            last_presence = self._last_presence
        self._post_status_update(sleeping, last_presence)

    def _post_status_update(self, sleeping, last_presence):
        """已快照后调用：根据值构造状态文案并投递到主线程。不获取锁。"""
        if sleeping:
            status = "休眠"
        elif last_presence is None:
            status = "暂停"
        elif last_presence:
            status = "有人"
        else:
            status = "无人"
        self._ui_cb.post(lambda: self._main_window.update_status(status))
        if last_presence is not None:
            self._ui_cb.post(lambda p=last_presence: self._tray.update_presence(p))

    def _open_main_window(self):
        def _show():
            self._main_window.show()
            if self._timer.state == TimerState.IDLE:
                self._main_window.reset_countdown()
            else:
                self._main_window.update_work_countdown(int(self._timer.elapsed))
            self._update_main_window_status()
        self._ui_cb.post(_show)

    def _config_snapshot(self):
        """当前生效的检测/计时配置快照（用于判断保存后哪些部分需要重建）。"""
        cfg = self._config
        return {
            "work_minutes": cfg.work_minutes,
            "break_minutes": cfg.break_minutes,
            "camera_index": cfg.camera_index,
            "camera_enabled": cfg.camera_enabled,
            "sleep_timeout_minutes": cfg.sleep_timeout_minutes,
        }

    def _restart_detection(self, keep_timer: bool = False):
        """设置保存后重启检测。

        keep_timer=True 时只重建检测器（camera_index / camera_enabled /
        sleep_timeout 变更），保留 TimerEngine 与遮罩，工作进度不丢失；
        默认 False 时全量重建（work/break 时长变更需要新的 timer 与遮罩）。
        """
        with self._lock:
            was_running = self._running
            old_thread = self._tick_thread
            old_timer = self._timer
            old_detector = self._detector
            if was_running:
                self._running = False
                self._tick_generation += 1
            # 标记检测器已废弃，新线程不会再使用它
            self._detector = None

        if not keep_timer:
            # 断开旧 timer 回调，防止旧 tick 线程在退出前对新 UI 触发遮罩/倒计时
            for name in ("on_show_overlay", "on_update_countdown", "on_update_work_time",
                         "on_close_overlay", "on_reset_work_time"):
                setattr(old_timer, name, None)

        with self._lock:
            if not keep_timer:
                # 先关闭遮罩（使用旧 timer 的回调链）
                self._overlay.destroy_overlay()
                self._timer = TimerEngine(
                    work_minutes=self._config.work_minutes,
                    break_minutes=self._config.break_minutes,
                )
                self._bind_timer_callbacks()
                self._tray.set_timer(self._timer)
                self._overlay = OverlayManager(
                    break_minutes=self._config.break_minutes,
                    on_close=self._on_overlay_close,
                )
            # 重建检测器（camera_index、sleep_timeout 可能已变更）
            self._detector = PresenceDetector(
                camera_index=self._config.camera_index,
                sleep_timeout_minutes=self._config.sleep_timeout_minutes,
                camera_enabled=self._config.camera_enabled,
            )
            if was_running:
                self._running = True
                self._tick_generation += 1
                self._tray.update_presence(True)
                self._tick_thread = threading.Thread(
                    target=self._tick_loop, args=(self._tick_generation,), daemon=True
                )
                self._tick_thread.start()
            self._tray.update_running(self._running)
            # 在锁内快照状态值（避免重入死锁，不调用 _update_main_window_status）
            sleeping = self._last_sleeping
            last_presence = self._last_presence

        # 锁外投递 UI 更新
        self._post_status_update(sleeping, last_presence)

        # 后台回收旧线程与旧检测器，避免 join 阻塞主线程（P2）
        self._reap_worker(old_thread, old_detector)

    def _wake_from_sleep(self):
        with self._lock:
            detector = self._detector
        # _restart_detection 期间 _detector 可能被置 None，快照后跳过避免 AttributeError（Q1）
        if detector is not None:
            detector.wake()
        self._update_main_window_status()

    def _on_settings_saved(self):
        """设置保存后按变更范围最小化重启：未变更则什么都不做。"""
        current = self._config_snapshot()
        changed = {k for k, v in current.items() if self._applied.get(k) != v}
        self._applied = current
        if not changed:
            return
        detection_keys = {"camera_index", "camera_enabled", "sleep_timeout_minutes"}
        self._restart_detection(keep_timer=changed <= detection_keys)

    def _quit(self):
        with self._lock:
            self._running = False
            self._tick_generation += 1
            tick_thread = self._tick_thread
            detector = self._detector
        # 后台回收，避免 join 阻塞主线程；进程退出时 OS 回收残留资源
        self._reap_worker(tick_thread, detector)
        self._app.quit()

    def run(self):
        self._toggle_detection()
        return self._app.exec()


def main():
    app = GetUpApp()
    sys.exit(app.run())


if __name__ == "__main__":
    main()
