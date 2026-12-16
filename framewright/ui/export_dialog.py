"""Export settings, and the progress strip shown while exporting."""
import os
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core.project import Project
from ..core.timebase import RATES, rate_label
from ..export.exporter import ENCODERS, SOUND_FILES, ExportSettings, suggested_mbps

PRESETS = (("YouTube, 1080p", 1920, 1080), ("YouTube, 4K", 3840, 2160), ("TikTok, Reels, Shorts", 1080, 1920),
           ("Square post", 1080, 1080), ("Facebook, Instagram portrait", 1080, 1350))


class ExportDialog(QDialog):
    def __init__(self, project: Project, folder: str, sources: set[str], parent=None):
        super().__init__(parent, windowTitle="Export")
        self.sources = sources  # normalised paths that must not be overwritten
        self.path = QLineEdit(str(Path(folder) / f"{project.name}.mp4"))
        browse = QPushButton("Browse…", autoDefault=False)
        browse.clicked.connect(self._browse)
        self.preset = QComboBox()
        self.preset.addItem("Same as project", (project.width, project.height))
        for label, w, h in PRESETS:
            self.preset.addItem(label, (w, h))
        self.preset.addItem("Custom", None)
        self.width_box = QSpinBox(minimum=64, maximum=8192, singleStep=2, value=project.width, accessibleName="Width")
        self.height_box = QSpinBox(minimum=64, maximum=8192, singleStep=2, value=project.height, accessibleName="Height")
        self.rate = QComboBox()
        self.rate.addItem(f"{rate_label(project.rate)} fps, same as project", project.rate)
        for label, rate in RATES.items():
            if rate != project.rate:
                self.rate.addItem(f"{label} fps", rate)
        self.codec = QComboBox()
        for name, note in (("H.264", "plays everywhere"), ("H.265", "smaller files"), ("AV1", "smallest, newer devices")):
            self.codec.addItem(f"{name}, {note}", name)
        for suffix, name in ((".mp3", "MP3"), (".m4a", "M4A"), (".wav", "WAV, no loss"), (".flac", "FLAC, no loss")):
            self.codec.addItem(f"Sound only, {name}", suffix)
        self.mbps = QDoubleSpinBox(minimum=0.5, maximum=400, decimals=1, suffix=" Mbps")
        self.audio = QComboBox()
        for kbps in (128, 192, 256, 320):
            self.audio.addItem(f"{kbps} kbps", kbps)
        self.audio.setCurrentIndex(1)
        self.hardware = QCheckBox("Use the graphics card when it can (faster)", checked=True)

        file_row, size = QHBoxLayout(), QHBoxLayout()
        file_row.addWidget(self.path, 1)
        file_row.addWidget(browse)
        size.addWidget(self.width_box)
        size.addWidget(QLabel("×"))
        size.addWidget(self.height_box)
        size.addStretch(1)
        form = QFormLayout(verticalSpacing=10, horizontalSpacing=16)
        for label, field in (("File", file_row), ("Made for", self.preset), ("Frame size", size),
                             ("Frame rate", self.rate), ("Video", self.codec), ("Video quality", self.mbps),
                             ("Sound quality", self.audio), ("", self.hardware)):
            form.addRow(label, field)
        buttons = QDialogButtonBox(self)  # its window has to be known before setDefault
        buttons.addButton("Export", QDialogButtonBox.ButtonRole.AcceptRole).setDefault(True)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.setMinimumWidth(520)

        self.preset.activated.connect(self._use_preset)
        for box in (self.width_box, self.height_box):
            box.valueChanged.connect(self._size_changed)
        self.codec.currentIndexChanged.connect(self._codec_changed)
        for box in (self.codec, self.rate):
            box.currentIndexChanged.connect(self._suggest)
        self._suggest()

    def _use_preset(self):
        if size := self.preset.currentData():
            self.width_box.setValue(size[0])
            self.height_box.setValue(size[1])

    def _size_changed(self):
        size = self.width_box.value(), self.height_box.value()
        if self.preset.currentData() != size:
            sizes = [self.preset.itemData(i) for i in range(self.preset.count() - 1)]
            self.preset.setCurrentIndex(next((i for i, s in enumerate(sizes) if tuple(s) == size), len(sizes)))
        self._suggest()

    def _codec_changed(self):
        suffix = self.codec.currentData()
        sound = suffix in SOUND_FILES
        for box in (self.preset, self.width_box, self.height_box, self.rate, self.mbps, self.hardware):
            box.setEnabled(not sound)
        self.audio.setEnabled(suffix not in (".wav", ".flac"))
        path = Path(self.path.text().strip())
        if path.suffix.lower() in (".mp4", ".mov", *SOUND_FILES):
            self.path.setText(str(path.with_suffix(suffix if sound else ".mp4")))

    def _suggest(self):
        if self.codec.currentData() in SOUND_FILES:
            return
        self.mbps.setValue(suggested_mbps(self.width_box.value(), self.height_box.value(), self.rate.currentData(),
                                          self.codec.currentData()))

    def _browse(self):
        suffix = self.codec.currentData()
        kinds = f"Sound (*{suffix})" if suffix in SOUND_FILES else "MP4 video (*.mp4);;QuickTime (*.mov)"
        name, _ = QFileDialog.getSaveFileName(self, "Export to", self.path.text(), kinds,
                                              options=QFileDialog.Option.DontConfirmOverwrite)  # asked on Export
        if name:
            self.path.setText(name)

    def settings(self) -> ExportSettings:
        path = Path(self.path.text().strip())
        codec = self.codec.currentData()
        endings = (codec,) if codec in SOUND_FILES else (".mp4", ".mov")
        if path.suffix.lower() not in endings:
            path = path.with_name(path.name + endings[0])
        # Video encoders need even sizes.
        return ExportSettings(path, self.width_box.value() // 2 * 2, self.height_box.value() // 2 * 2,
                              self.rate.currentData(), "" if codec in SOUND_FILES else codec, self.mbps.value(),
                              self.audio.currentData(), self.hardware.isChecked())

    def _accept(self):
        path = self.settings().path
        if not self.path.text().strip() or not path.is_absolute() or not path.parent.is_dir():
            QMessageBox.warning(self, "Choose a folder", "That folder does not exist. Use Browse to pick one.")
        elif os.path.normcase(path) in self.sources:
            QMessageBox.warning(self, "Choose another name", f"{path.name} is used in this project, so exporting over it "
                                                             "would destroy your source file.")
        elif not path.exists() or QMessageBox.question(
                self, "Replace file", f"{path.name} already exists. Replace it?") == QMessageBox.StandardButton.Yes:
            self.accept()


class ExportProgress(QWidget):
    cancel = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.label, self.waiting, self.verb = QLabel(), 0, "Exporting"
        self.bar = QProgressBar(maximum=1000, textVisible=False, accessibleName="Progress")
        self.bar.setFixedWidth(180)
        stop = QPushButton("Cancel")
        stop.setFixedWidth(90)
        stop.clicked.connect(self.cancel)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for widget in (self.label, self.bar, stop):
            row.addWidget(widget)
        self.hide()

    def begin(self, name: str, waiting: int, verb: str = "Exporting"):
        self.name, self.waiting, self.verb = name, waiting, verb
        self.set(0)
        self.show()

    def set(self, done: float):
        more = f", {self.waiting} waiting" if self.waiting else ""
        self.label.setText(f"{self.verb} {self.name} {done:.0%}{more}")
        self.bar.setValue(round(done * 1000))


assert set(ENCODERS) == {"H.264", "H.265", "AV1"}  # the names offered above
