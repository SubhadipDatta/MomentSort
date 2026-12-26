"""Embedded image and video preview widget with safe resource cleanup."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from momentsort.core.media_types import COMMON_PHOTO_EXTENSIONS, COMMON_VIDEO_EXTENSIONS

IMAGE_EXTENSIONS = COMMON_PHOTO_EXTENSIONS
VIDEO_EXTENSIONS = COMMON_VIDEO_EXTENSIONS


def _format_ms(ms: int) -> str:
    secs = max(0, ms // 1000)
    mins, secs = divmod(secs, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class MediaPreviewWidget(QWidget):
    """Displays an image thumbnail or plays a video with transport controls."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._current_path: Optional[Path] = None
        self._current_pixmap: Optional[QPixmap] = None
        self._is_seeking = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self._stage = QWidget()
        self._stage.setMinimumSize(320, 220)
        self._stage.setStyleSheet("background-color: #020617; border-radius: 8px;")
        self._stack = QStackedLayout(self._stage)

        # Page 0: Image or fallback message
        self._image_label = QLabel("No preview loaded")
        self._image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_label.setWordWrap(True)
        self._stack.addWidget(self._image_label)

        # Page 1: Embedded Video Player
        self._video_widget = QVideoWidget()
        self._stack.addWidget(self._video_widget)

        layout.addWidget(self._stage, stretch=1)

        # Video transport controls bar (hidden for non-videos)
        self._controls = QWidget()
        ctrl_layout = QHBoxLayout(self._controls)
        ctrl_layout.setContentsMargins(0, 0, 0, 0)
        ctrl_layout.setSpacing(8)

        self._play_btn = QPushButton("Play")
        self._play_btn.setFixedWidth(68)
        self._play_btn.clicked.connect(self._toggle_play)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, 0)
        self._slider.sliderPressed.connect(self._on_slider_pressed)
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._slider.sliderMoved.connect(self._on_slider_moved)

        self._time_label = QLabel("00:00 / 00:00")
        self._time_label.setStyleSheet("color: #94a3b8; font-size: 11px;")

        self._mute_btn = QPushButton("Mute")
        self._mute_btn.setFixedWidth(68)
        self._mute_btn.clicked.connect(self._toggle_mute)

        ctrl_layout.addWidget(self._play_btn)
        ctrl_layout.addWidget(self._slider, stretch=1)
        ctrl_layout.addWidget(self._time_label)
        ctrl_layout.addWidget(self._mute_btn)
        self._controls.setVisible(False)
        layout.addWidget(self._controls)

        # Media player setup
        self._audio = QAudioOutput(self)
        self._audio.setVolume(0.8)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._video_widget)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.playbackStateChanged.connect(self._on_state_changed)
        self._player.errorOccurred.connect(self._on_player_error)

    def load_file(self, path: Optional[Path]) -> None:
        """Load an image, video, or fallback summary into the preview widget."""
        self.release_media()
        self._current_path = path

        if path is None or not path.exists():
            self._image_label.setText("File not found")
            self._stack.setCurrentIndex(0)
            self._controls.setVisible(False)
            return

        ext = path.suffix.lstrip(".").lower()
        if ext in VIDEO_EXTENSIONS:
            self._stack.setCurrentIndex(1)
            self._controls.setVisible(True)
            self._play_btn.setText("Play")
            self._slider.setRange(0, 0)
            self._time_label.setText("00:00 / 00:00")
            self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            # Pause right away after loading frame 0 if user clicks play, or stay ready
            return

        self._controls.setVisible(False)
        self._stack.setCurrentIndex(0)

        if ext in IMAGE_EXTENSIONS:
            pix = self._load_pixmap(path)
            if pix and not pix.isNull():
                self._current_pixmap = pix
                self._rescale_pixmap()
                return

        self._image_label.setText(f"{path.name}\n({ext.upper() or 'FILE'} — no visual preview)")

    def release_media(self) -> None:
        """Stop playback and release any Windows file locks held by QMediaPlayer."""
        self._current_pixmap = None
        if self._player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self._player.stop()
        self._player.setSource(QUrl())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._current_pixmap is not None:
            self._rescale_pixmap()

    def _rescale_pixmap(self) -> None:
        if self._current_pixmap is None:
            return
        scaled = self._current_pixmap.scaled(
            self._stage.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._image_label.setPixmap(scaled)

    @staticmethod
    def _load_pixmap(path: Path) -> Optional[QPixmap]:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        qimg = reader.read()
        if not qimg.isNull():
            return QPixmap.fromImage(qimg)

        # Fallback via Pillow
        try:
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img).convert("RGBA")
                data = img.tobytes("raw", "RGBA")
                qim = QImage(data, img.width, img.height, QImage.Format.Format_RGBA8888)
                return QPixmap.fromImage(qim.copy())
        except Exception:
            return None

    def _toggle_play(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _toggle_mute(self) -> None:
        muted = not self._audio.isMuted()
        self._audio.setMuted(muted)
        self._mute_btn.setText("Unmute" if muted else "Mute")

    def _on_slider_pressed(self) -> None:
        self._is_seeking = True

    def _on_slider_released(self) -> None:
        self._is_seeking = False
        self._player.setPosition(self._slider.value())

    def _on_slider_moved(self, pos: int) -> None:
        self._time_label.setText(f"{_format_ms(pos)} / {_format_ms(self._player.duration())}")

    def _on_position_changed(self, pos: int) -> None:
        if not self._is_seeking:
            self._slider.setValue(pos)
            self._time_label.setText(f"{_format_ms(pos)} / {_format_ms(self._player.duration())}")

    def _on_duration_changed(self, duration: int) -> None:
        self._slider.setRange(0, duration)
        self._time_label.setText(f"{_format_ms(self._player.position())} / {_format_ms(duration)}")

    def _on_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._play_btn.setText("Pause")
        else:
            self._play_btn.setText("Play")

    def _on_player_error(self, _error, error_string: str) -> None:
        self._controls.setVisible(False)
        self._stack.setCurrentIndex(0)
        name = self._current_path.name if self._current_path else "Video"
        self._image_label.setText(f"{name}\nVideo preview unavailable: {error_string}")
