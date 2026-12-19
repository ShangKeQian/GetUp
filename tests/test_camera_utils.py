from unittest.mock import patch, MagicMock
from camera_utils import enumerate_cameras


def test_camera_released_on_exception():
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.get.side_effect = RuntimeError("camera error")

    with patch("camera_utils.cv2.VideoCapture", return_value=mock_cap):
        result = enumerate_cameras(max_index=1)

    assert result == []
    mock_cap.release.assert_called_once()


def test_camera_released_on_normal_path():
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.get.return_value = 640
    mock_cap.getBackendName.return_value = "DSHOW"

    with patch("camera_utils.cv2.VideoCapture", return_value=mock_cap):
        result = enumerate_cameras(max_index=1)

    assert len(result) == 1
    mock_cap.release.assert_called_once()


def test_active_camera_kept_when_probe_fails():
    """当前正在使用的摄像头即使探测失败，也必须保留在列表中。"""
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("camera_utils.cv2.VideoCapture", return_value=mock_cap):
        result = enumerate_cameras(max_index=3, keep_index=2)

    assert [c["index"] for c in result] == [2]
    assert "当前使用" in result[0]["name"]


def test_active_camera_kept_when_probe_raises():
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.get.side_effect = RuntimeError("camera busy")

    with patch("camera_utils.cv2.VideoCapture", return_value=mock_cap):
        result = enumerate_cameras(max_index=1, keep_index=0)

    assert [c["index"] for c in result] == [0]
    assert "当前使用" in result[0]["name"]


def test_inactive_failed_index_excluded():
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("camera_utils.cv2.VideoCapture", return_value=mock_cap):
        result = enumerate_cameras(max_index=3, keep_index=0)

    assert [c["index"] for c in result] == [0]


def test_active_camera_not_duplicated_when_probe_succeeds():
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.get.return_value = 640
    mock_cap.getBackendName.return_value = "DSHOW"

    with patch("camera_utils.cv2.VideoCapture", return_value=mock_cap):
        result = enumerate_cameras(max_index=1, keep_index=0)

    assert len(result) == 1
    assert result[0]["name"].startswith("Camera 0 (")
