import sys


def __getattr__(name):
    """按需加载 cv2。

    本模块被设置窗口顶层导入，若在模块顶层 ``import cv2``，即使从不扫描摄像头
    （摄像头监测关闭时）启动时也会加载 OpenCV。改为首次真正枚举设备时才加载；
    外部访问 ``camera_utils.cv2``（如测试里的 mock.patch）同样走这里。
    """
    if name == "cv2":
        import cv2
        globals()["cv2"] = cv2
        return cv2
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def enumerate_cameras(max_index: int = 10, keep_index: int | None = None) -> list[dict]:
    """枚举可用的摄像头。

    keep_index 用于保证"当前正在使用的摄像头"一定出现在列表里：摄像头被本进程
    占用、或驱动不允许重复打开时，探测会失败；若直接跳过，设置界面就会少一项，
    与实际可用设备不符。
    """
    import cv2
    cameras = []
    for i in range(max_index):
        try:
            cap = cv2.VideoCapture(i, cv2.CAP_DSHOW)
            if cap.isOpened():
                try:
                    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    backend = cap.getBackendName()
                    name = f"Camera {i} ({width}x{height}, {backend})"
                    cameras.append({"index": i, "name": name})
                finally:
                    cap.release()
            elif i == keep_index:
                cameras.append({"index": i, "name": f"Camera {i} (当前使用，暂不可用)"})
        except Exception as e:
            print(f"[camera_utils] 探测摄像头 {i} 失败: {e}", file=sys.stderr)
            if i == keep_index:
                cameras.append({"index": i, "name": f"Camera {i} (当前使用，暂不可用)"})
    return cameras
