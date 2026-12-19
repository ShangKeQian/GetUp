import threading
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QScrollArea, QComboBox, QSpinBox,
)
from PySide6.QtCore import Qt, Signal, QTimer as QSingleShotTimer, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont
from config import Config, DEFAULTS, set_startup, VERSION
from camera_utils import enumerate_cameras
from theme import MAIN_WINDOW_STYLE, BG, SURFACE, FG, MUTED, BORDER, ACCENT, ACCENT_DIM, STATUS_MAP, fmt_mmss


class FluentSpinbox(QWidget):
    """Fluent 风格数字调节器（水平 -/+ 按钮，浅色主题）"""

    _BTN_STYLE = """
        QPushButton {{
            background-color: {bg};
            color: {fg};
            border: none;
            min-width: 32px;
            max-width: 32px;
            min-height: 32px;
            max-height: 32px;
            font-size: 16px;
            font-weight: bold;
        }}
        QPushButton:hover {{
            background-color: {hover};
        }}
        QPushButton:pressed {{
            background-color: {pressed};
        }}
        QPushButton:disabled {{
            background-color: {bg};
            color: #d1d5db;
        }}
    """

    def __init__(self, min_val=0, max_val=100, value=0, step=1, parent=None):
        super().__init__(parent)
        self._min = min_val
        self._max = max_val
        self._step = step

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 减号按钮
        self._btn_minus = QPushButton("−")
        self._btn_minus.setStyleSheet(self._BTN_STYLE.format(
            bg=BG, fg=FG, hover=BORDER, pressed="#d1d5db"
        ))
        self._btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_minus.clicked.connect(self._decrease)
        layout.addWidget(self._btn_minus)

        # 数值
        self._spin = QSpinBox()
        self._spin.setRange(min_val, max_val)
        self._spin.setValue(value)
        self._spin.setSingleStep(step)
        self._spin.setFixedSize(48, 30)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._spin.setFrame(False)
        # 不可给 QSpinBox 挂任何样式表：Qt 在样式化 QSpinBox 后，无论样式内容如何，
        # 内部 QLineEdit 都会被挤成 1px，数字被裁成竖线（windows11 样式实测）。
        # 边框改由外层 QFrame 绘制，字体在代码里设置。
        spin_font = QFont("Segoe UI")
        spin_font.setPixelSize(14)
        spin_font.setBold(True)
        self._spin.setFont(spin_font)
        self._spin.valueChanged.connect(self._update_buttons)

        # 上下边框容器：聚焦时高亮为主题色
        self._field = QFrame()
        self._field.setFixedSize(48, 32)
        field_layout = QHBoxLayout(self._field)
        field_layout.setContentsMargins(0, 0, 0, 0)
        field_layout.setSpacing(0)
        field_layout.addWidget(self._spin)
        self._update_field_border()
        self._spin.installEventFilter(self)
        layout.addWidget(self._field)

        # 加号按钮
        self._btn_plus = QPushButton("+")
        self._btn_plus.setStyleSheet(self._BTN_STYLE.format(
            bg=BG, fg=FG, hover=BORDER, pressed="#d1d5db"
        ))
        self._btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_plus.clicked.connect(self._increase)
        layout.addWidget(self._btn_plus)

        self._update_buttons()

    def _decrease(self):
        self._spin.setValue(self._spin.value() - self._spin.singleStep())

    def _increase(self):
        self._spin.setValue(self._spin.value() + self._spin.singleStep())

    def _update_buttons(self):
        v = self._spin.value()
        self._btn_minus.setEnabled(v > self._min)
        self._btn_plus.setEnabled(v < self._max)

    def _update_field_border(self):
        color = ACCENT if self._spin.hasFocus() else BORDER
        self._field.setStyleSheet(
            f"QFrame {{ border-top: 1px solid {color}; border-bottom: 1px solid {color}; }}"
        )

    def eventFilter(self, obj, event):
        if obj is self._spin and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._update_field_border()
        return super().eventFilter(obj, event)

    def value(self):
        return self._spin.value()

    def setValue(self, v):
        self._spin.setValue(v)


class FluentToggle(QWidget):
    """Fluent 风格开关（带滑块，绿色主题）"""

    toggled = Signal(bool)

    WIDTH = 44
    HEIGHT = 24
    KNOB_R = 9
    PAD = 3

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self._checked = checked
        self.setFixedSize(FluentToggle.WIDTH, FluentToggle.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def isChecked(self):
        return self._checked

    def setChecked(self, v):
        self._checked = v
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = FluentToggle.WIDTH, FluentToggle.HEIGHT
        pad = FluentToggle.PAD

        # 轨道
        track_color = QColor(ACCENT) if self._checked else QColor(BORDER)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(pad, pad, w - 2 * pad, h - 2 * pad,
                                (h - 2 * pad) / 2, (h - 2 * pad) / 2)

        # 滑块
        r = FluentToggle.KNOB_R
        if self._checked:
            cx = w - pad - r - 1
        else:
            cx = pad + r + 1
        cy = h // 2

        painter.setBrush(QColor("#FFFFFF"))
        painter.setPen(QPen(QColor(0, 0, 0, 20), 1))
        painter.drawEllipse(cx - r, cy - r, r * 2, r * 2)

        painter.end()


class StatusPill(QWidget):
    """Fluent 风格状态指示器（圆角药丸形标签）"""

    _COLORS = {label: color for label, color in STATUS_MAP.values()}

    def __init__(self, text="", color=ACCENT, parent=None):
        super().__init__(parent)
        self._text = text
        self._color = QColor(color)
        self.setFixedHeight(24)
        self._update_width()

    def setText(self, text):
        self._text = text
        c = self._COLORS.get(text, MUTED)
        self._color = QColor(c)
        self._update_width()
        self.update()

    def _update_width(self):
        fm = self.fontMetrics()
        w = fm.horizontalAdvance(self._text) + 24
        self.setFixedWidth(max(w, 60))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 背景
        bg = QColor(self._color)
        bg.setAlpha(30)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(0, 0, self.width(), self.height(), 12, 12)

        # 圆点
        painter.setBrush(self._color)
        painter.drawEllipse(8, self.height() // 2 - 3, 6, 6)

        # 文字
        painter.setPen(self._color)
        painter.drawText(20, 0, self.width() - 20, self.height(),
                         Qt.AlignmentFlag.AlignVCenter, self._text)
        painter.end()


def _create_setting_icon(icon_text, bg_color, fg_color):
    """创建设置行的彩色图标方块"""
    lbl = QLabel(icon_text)
    lbl.setFixedSize(32, 32)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet(f"""
        font-size: 16px;
        background-color: {bg_color};
        color: {fg_color};
        border-radius: 8px;
    """)
    return lbl


class MainWindow(QMainWindow):
    cameras_scanned = Signal(list, list)

    def __init__(self, config: Config, on_save=None):
        super().__init__()
        self._config = config
        self._on_save = on_save
        self._cameras = []
        self._camera_names = []
        self._camera_scanning = False
        self.cameras_scanned.connect(self._on_cameras_scanned)

        self.setWindowTitle("GetUp 设置")
        self.setFixedSize(520, 760)
        self.setStyleSheet(MAIN_WINDOW_STYLE)

        self._init_ui()

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(24, 24, 24, 20)
        main_layout.setSpacing(16)

        # ── 标题栏 ──
        header = QHBoxLayout()
        header.setSpacing(14)

        logo = QLabel("☕")
        logo.setFixedSize(44, 44)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet(f"""
            font-size: 22px;
            background-color: {ACCENT};
            color: white;
            border-radius: 12px;
        """)
        header.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        title = QLabel("GetUp 设置")
        title.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {FG}; letter-spacing: -0.02em;")
        title_col.addWidget(title)
        version = QLabel(f"v{VERSION}")
        version.setStyleSheet(f"font-size: 13px; color: {MUTED};")
        title_col.addWidget(version)
        header.addLayout(title_col)
        header.addStretch()

        main_layout.addLayout(header)

        # ── 状态卡片 ──
        status_card = QFrame()
        status_card.setObjectName("card")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(20, 20, 20, 20)

        self._status_pill = StatusPill("有人", ACCENT)
        status_layout.addWidget(self._status_pill)

        status_layout.addSpacing(8)

        countdown_hint = QLabel("距休息还有")
        countdown_hint.setStyleSheet(f"color: {MUTED}; font-size: 13px;")
        status_layout.addWidget(countdown_hint)

        self._countdown_display = QLabel(f"{self._config.work_minutes:02d}:00")
        self._countdown_display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._countdown_display.setStyleSheet(
            f"color: {FG}; font-size: 48px; font-weight: bold; font-variant-numeric: tabular-nums;"
        )
        status_layout.addWidget(self._countdown_display)

        main_layout.addWidget(status_card)

        # ── 可滚动内容 ──
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setSpacing(16)

        # ── 计时器 ──
        timer_card = self._create_section("计时器")
        self._work_spin = FluentSpinbox(5, 120, self._config.work_minutes, step=5)
        self._add_setting_row(timer_card, "⏱", ACCENT_DIM, ACCENT,
                              "工作时长", "连续工作多久后提醒休息", "分钟", self._work_spin)
        self._break_spin = FluentSpinbox(1, 30, self._config.break_minutes)
        self._add_setting_row(timer_card, "☕", "#cffafe", "#06b6d4",
                              "休息时长", "每次休息的倒计时时长", "分钟", self._break_spin)
        scroll_layout.addWidget(timer_card)

        # ── 在位检测 ──
        detect_card = self._create_section("在位检测")
        self._camera_toggle = FluentToggle(self._config.camera_enabled)
        self._camera_toggle.toggled.connect(self._apply_camera_toggle)
        self._add_setting_row(detect_card, "🎥", "#ede9fe", "#8b5cf6",
                              "摄像头监测", "关闭后仅通过键鼠操作与音频输出判断在位", "",
                              self._camera_toggle)
        self._camera_combo = QComboBox()
        self._camera_combo.setStyleSheet(f"""
            QComboBox {{
                background-color: {SURFACE};
                color: {FG};
                border: 1px solid {BORDER};
                border-radius: 6px;
                padding: 6px 10px;
                min-width: 140px;
                font-size: 13px;
            }}
            QComboBox:hover {{ border-color: {ACCENT}; }}
            QComboBox::drop-down {{ border: none; width: 24px; }}
            QComboBox::down-arrow {{
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 6px solid {MUTED};
                margin-right: 8px;
            }}
            QComboBox QAbstractItemView {{
                background-color: {SURFACE};
                color: {FG};
                selection-background-color: {ACCENT_DIM};
                selection-color: {FG};
                border: 1px solid {BORDER};
            }}
        """)
        self._apply_camera_toggle(self._config.camera_enabled, rescan=False)
        self._add_setting_row(detect_card, "📷", "#ede9fe", "#8b5cf6",
                              "摄像头索引", "选择使用的摄像头设备", "", self._camera_combo)
        scroll_layout.addWidget(detect_card)

        # ── 智能休眠 ──
        sleep_card = self._create_section("智能休眠")
        self._sleep_spin = FluentSpinbox(5, 120, self._config.sleep_timeout_minutes, step=5)
        self._add_setting_row(sleep_card, "⏱", "#f3f4f6", MUTED,
                              "休眠阈值", "离开多久后进入休眠状态", "分钟", self._sleep_spin)
        scroll_layout.addWidget(sleep_card)

        # ── 系统 ──
        system_card = self._create_section("系统")
        self._startup_toggle = FluentToggle(self._config.startup_enabled)
        self._add_setting_row(system_card, "💻", ACCENT_DIM, ACCENT,
                              "开机自启动", "通过 Windows 注册表设置开机自动启动", "", self._startup_toggle)
        scroll_layout.addWidget(system_card)

        scroll_layout.addStretch()
        scroll.setWidget(scroll_widget)
        main_layout.addWidget(scroll, 1)

        # ── 底部按钮 ──
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self._reset_btn = QPushButton("恢复默认")
        self._reset_btn.setObjectName("secondary")
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.clicked.connect(self._reset_defaults)
        btn_row.addWidget(self._reset_btn)

        self._save_btn = QPushButton("保存设置")
        self._save_btn.setObjectName("accent")
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.clicked.connect(self._save)
        btn_row.addWidget(self._save_btn)

        main_layout.addLayout(btn_row)

    def showEvent(self, event):
        """每次打开设置窗口都重新扫描摄像头（设备可能插拔变化）。"""
        super().showEvent(event)
        if self._camera_toggle.isChecked():
            self._cache_cameras()

    def _apply_camera_toggle(self, enabled, rescan=True):
        """按摄像头监测开关设置下拉框。

        关闭时停用下拉框并跳过设备扫描（枚举会逐个打开摄像头、亮指示灯）；
        开启时重新枚举设备。
        """
        self._camera_combo.clear()
        self._camera_combo.setEnabled(enabled)
        if enabled:
            self._camera_combo.addItem("检测中...")
            if rescan:
                self._cache_cameras()
        else:
            self._camera_combo.addItem("摄像头监测已关闭")

    def _cache_cameras(self):
        if self._camera_scanning:
            return
        self._camera_scanning = True

        def _scan():
            cameras = enumerate_cameras(keep_index=self._config.camera_index)
            names = [c["name"] for c in cameras] or ["未检测到摄像头"]
            self.cameras_scanned.emit(cameras, names)

        threading.Thread(target=_scan, daemon=True).start()

    def _on_cameras_scanned(self, cameras, names):
        self._camera_scanning = False
        if not self._camera_toggle.isChecked():
            # 扫描期间用户关掉了摄像头监测：丢弃结果，避免下拉框被重新填充
            return
        # 清空列表前先记住当前选中项，重新扫描后保持选中，避免跳回第一项
        selected = self._camera_combo.currentData()
        self._cameras = cameras
        self._camera_names = names
        self._camera_combo.clear()
        for i, name in enumerate(names):
            # itemData 存储 camera index，避免重名时无法区分
            idx = cameras[i]["index"] if i < len(cameras) else -1
            self._camera_combo.addItem(name, idx)
            self._camera_combo.setItemData(i, name, Qt.ItemDataRole.ToolTipRole)
        if selected is None or selected < 0:
            selected = self._config.camera_index
        for i, cam in enumerate(cameras):
            if cam["index"] == selected:
                self._camera_combo.setCurrentIndex(i)
                break

    def _create_section(self, title):
        card = QFrame()
        card.setObjectName("section-card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        lbl = QLabel(title)
        lbl.setObjectName("section-title")
        lbl.setStyleSheet(
            f"font-size: 12px; font-weight: 600; text-transform: uppercase; "
            f"letter-spacing: 0.06em; color: {MUTED}; padding: 16px 20px 0;"
        )
        layout.addWidget(lbl)

        return card

    def _add_setting_row(self, card, icon_text, icon_bg, icon_fg, label, desc, unit, widget):
        layout = card.layout()

        row = QFrame()
        row.setStyleSheet("background: transparent;")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(20, 14, 20, 14)
        row_layout.setSpacing(14)

        # 图标
        icon = _create_setting_icon(icon_text, icon_bg, icon_fg)
        row_layout.addWidget(icon)

        # 信息
        info = QVBoxLayout()
        info.setSpacing(2)
        lbl = QLabel(label)
        lbl.setStyleSheet(f"font-size: 14px; font-weight: 500; color: {FG};")
        info.addWidget(lbl)
        if desc:
            d = QLabel(desc)
            d.setStyleSheet(f"font-size: 12px; color: {MUTED};")
            info.addWidget(d)
        row_layout.addLayout(info, 1)

        # 控件
        if unit:
            ctrl = QHBoxLayout()
            ctrl.setSpacing(8)
            ctrl.addWidget(widget)
            unit_lbl = QLabel(unit)
            unit_lbl.setStyleSheet(f"font-size: 13px; color: {MUTED};")
            ctrl.addWidget(unit_lbl)
            row_layout.addLayout(ctrl)
        else:
            row_layout.addWidget(widget)

        layout.addWidget(row)
        return row

    def _save(self):
        self._config.work_minutes = self._work_spin.value()
        self._config.break_minutes = self._break_spin.value()
        self._config.sleep_timeout_minutes = self._sleep_spin.value()
        self._config.camera_enabled = self._camera_toggle.isChecked()

        selected = self._camera_combo.currentData()
        if selected is not None and selected >= 0:
            self._config.camera_index = selected

        startup = self._startup_toggle.isChecked()
        if startup != self._config.startup_enabled:
            self._config.startup_enabled = startup
            set_startup(startup)

        if not self._config.save():
            self._save_btn.setText("保存失败 ✗")
            self._save_btn.setStyleSheet(
                f"background-color: #ef4444; color: white; border: none; "
                "border-radius: 8px; padding: 10px 24px; font-size: 14px; font-weight: bold;"
            )
            QSingleShotTimer.singleShot(1500, self._restore_save_btn)
            return

        if self._on_save:
            self._on_save()

        # 保存反馈
        self._save_btn.setText("已保存 ✓")
        self._save_btn.setStyleSheet(
            f"background-color: {ACCENT}; color: white; border: none; "
            "border-radius: 8px; padding: 10px 24px; font-size: 14px; font-weight: bold;"
        )
        QSingleShotTimer.singleShot(1500, self._restore_save_btn)

    def _restore_save_btn(self):
        self._save_btn.setText("保存设置")
        self._save_btn.setStyleSheet("")

    def _reset_defaults(self):
        """恢复默认：控件回填 DEFAULTS 并立即保存生效。

        副作用：若原先开启了开机自启，恢复默认会一并关闭它。
        """
        self._work_spin.setValue(DEFAULTS["work_minutes"])
        self._break_spin.setValue(DEFAULTS["break_minutes"])
        self._sleep_spin.setValue(DEFAULTS["sleep_timeout_minutes"])
        self._startup_toggle.setChecked(DEFAULTS["startup_enabled"])
        self._camera_toggle.setChecked(DEFAULTS["camera_enabled"])
        self._apply_camera_toggle(DEFAULTS["camera_enabled"])
        # 下拉框在关闭状态下没有有效数据，camera_index 直接回写配置
        self._config.camera_index = DEFAULTS["camera_index"]
        self._save()

    def update_status(self, status: str):
        self._status_pill.setText(status)

    def update_work_countdown(self, elapsed_seconds: int):
        remaining = max(0, self._config.work_minutes * 60 - elapsed_seconds)
        self._countdown_display.setText(fmt_mmss(remaining))

    def reset_countdown(self):
        self._countdown_display.setText(fmt_mmss(self._config.work_minutes * 60))
