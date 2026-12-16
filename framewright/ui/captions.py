"""The dialog for making captions from speech."""
import sys
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout)

from ..media.speech import MODELS, have, megabytes
from ..render.text import PRESETS

INSTALL = f"{sys.executable} -m pip install --no-deps faster-whisper==1.2.1"
LANGUAGES = {"": "Find out by itself", "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
             "nl": "Dutch", "pl": "Polish", "tr": "Turkish", "ru": "Russian", "ar": "Arabic", "hi": "Hindi", "id": "Indonesian",
             "vi": "Vietnamese", "th": "Thai", "ja": "Japanese", "ko": "Korean", "zh": "Chinese"}


class CaptionsDialog(QDialog):
    def __init__(self, tracks: list, available: bool, folder: Path, parent=None):
        """`tracks` are the audio tracks with something on them. `folder` is where the speech models are kept."""
        super().__init__(parent, windowTitle="Make captions from speech")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        self.setMinimumWidth(460)
        if not available:
            text = QLabel("This needs the free speech recogniser faster-whisper, which is not installed. It works on this computer, so "
                          "nothing you say is sent anywhere.\n\nClose the app, run this command in its folder, and start the app again:",
                          wordWrap=True)
            command = QLineEdit(INSTALL, readOnly=True, accessibleName="Command")
            copy = QPushButton("Copy")
            copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(INSTALL))
            row = QHBoxLayout()
            row.addWidget(command, 1)
            row.addWidget(copy)
            other = QLabel("If you already have subtitles, use Import subtitles instead.", wordWrap=True)
            other.setProperty("role", "dim")
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
            buttons.rejected.connect(self.reject)
            layout.addWidget(text)
            layout.addLayout(row)
            layout.addWidget(other)
            layout.addWidget(buttons)
            return
        self.track = QComboBox(accessibleName="Speech is on")
        self.track.addItem("All tracks", "")
        for t in tracks:
            self.track.addItem(t.name, t.id)
        self.language = QComboBox(accessibleName="Language")
        for code, name in LANGUAGES.items():
            self.language.addItem(name, code)
        self.style_ = QComboBox(accessibleName="Style")
        for name, (label, group, _, _) in PRESETS.items():
            if group == "Captions":
                self.style_.addItem(label, name)
        self.model = QComboBox(accessibleName="Speech model")
        for name, model in MODELS.items():
            self.model.addItem(model.label if have(name, folder) else f"{model.label} ({megabytes(name)} to download)", name)
        there = [i for i, name in enumerate(MODELS) if have(name, folder)]
        self.model.setCurrentIndex(there[-1] if there else 1)
        self.model.addItem("A model in a folder…", "folder")
        self.model.activated.connect(self._folder)
        form = QFormLayout(verticalSpacing=10, horizontalSpacing=16)
        for label, box in (("Speech is on", self.track), ("Language", self.language), ("Style", self.style_), ("Speech model", self.model)):
            form.addRow(label, box)
        note = QLabel("A model is downloaded once, from huggingface.co. After that it works without internet. Your sound stays on this computer. "
                      "Names and unclear speech can come out wrong, so read the captions through.", wordWrap=True)
        note.setProperty("role", "dim")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        buttons.addButton("Make captions", QDialogButtonBox.ButtonRole.AcceptRole).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def _folder(self):
        if self.model.currentData() == "folder":
            folder = QFileDialog.getExistingDirectory(self, "Folder of a faster-whisper model")
            if folder:
                self.model.insertItem(0, folder, folder)
            self.model.setCurrentIndex(0 if folder else 1)
