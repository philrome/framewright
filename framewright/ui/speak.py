"""The windows for recording a voice and for having text read aloud."""
import io
import logging
import statistics
import time
from functools import partial

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                               QPushButton, QSlider, QVBoxLayout)

from ..media import voices as V
from ..media.decode import AUDIO_RATE
from ..playback.listener import Listener
from ..playback.recorder import Recorder, RecordError, microphones
from ..system import NO_VOICE
from . import theme

log = logging.getLogger(__name__)


class RecordDialog(QDialog):
    """`folder` is where recordings go. Afterwards `path` is the file, and `lead` how many seconds of it come before the playhead."""

    def __init__(self, player, folder, parent=None):
        super().__init__(parent, windowTitle="Record voice")
        self.player, self.folder, self.recorder = player, folder, Recorder()
        self.path, self.lead, self.start, self._offsets = None, 0.0, player.position, []
        self.setMinimumWidth(420)
        self.mic = QComboBox(accessibleName="Microphone")
        for number, name in microphones():
            self.mic.addItem(name, number)
        self.mic.currentIndexChanged.connect(self._open)
        self.meter = QProgressBar(minimum=0, maximum=100, textVisible=False, accessibleName="Loudness")
        self.meter.setFixedHeight(10)
        self.play = QCheckBox("Play the timeline while recording", checked=True, toolTip="Wear headphones, or the microphone hears it too")
        can_play = bool(player.scene) and player.position < player.scene.frames - 1
        self.play.setEnabled(can_play)
        self.play.setChecked(can_play)
        self.note = QLabel("Speak to see if the bar moves, then press Record. It is added at the playhead.", wordWrap=True)
        self.note.setProperty("role", "dim")
        self.button = QPushButton(theme.icon("mic"), "Record", self)
        self.button.clicked.connect(self._toggle)
        self.button.setDefault(True)
        form = QFormLayout(verticalSpacing=10, horizontalSpacing=16)
        form.addRow("Microphone", self.mic)
        form.addRow("Loudness", self.meter)
        form.addRow("", self.play)
        cancel = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        cancel.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.button, 1)
        row.addWidget(cancel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addLayout(row)
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self._follow)
        self.finished.connect(self._close)
        self._open()

    def _open(self):
        self.button.setEnabled(False)
        self._timer.stop()
        self.meter.setValue(0)
        if not self.mic.count():
            self.note.setText("No microphone was found. Plug one in, then open this window again.")
            return
        try:
            self.recorder.listen(self.mic.currentData())
        except RecordError as e:
            self.note.setText(str(e))
            return
        self.button.setEnabled(True)
        self._timer.start()

    def _toggle(self):
        if self.path:
            self.accept()
            return
        path = V.free_name(self.folder, time.strftime("Recording %Y-%m-%d %H.%M"))
        try:
            self.recorder.record(path)
        except OSError as e:
            self.note.setText(f"The recording could not be saved in {self.folder}: {e.strerror or e}.")
            return
        self.path = path
        self.mic.setEnabled(False)
        self.play.setEnabled(False)
        self.button.setText("Stop")
        self.button.setIcon(theme.icon("stop"))
        if self.play.isChecked():
            self.player.play()

    def _follow(self):
        r = self.recorder
        self.meter.setValue(round(100 * r.level ** 0.5))
        if not self.path:
            return
        seconds = r.samples // AUDIO_RATE
        self.note.setText(f"Recording… {seconds // 60}:{seconds % 60:02}")
        if self.player.playing and r.began and self.player.position > self.start + 2:
            # What was heard on the timeline when the first sample was recorded.
            self._offsets.append(self.player.output.seconds() - (time.perf_counter() - r.began))
        if r.problem:
            self.accept()

    def _close(self, result: int):
        self._timer.stop()
        self.player.pause()
        self.recorder.close()
        if self._offsets:
            self.lead = max(0.0, float(self.start / self.player.scene.rate) - statistics.median(self._offsets))
        if self.path and (not result or not self.recorder.samples):
            self.path.unlink(missing_ok=True)
            self.path = None


class SpeakDialog(QDialog):
    """`texts` are those selected on the timeline. Afterwards `said` has what to read, as (text, voice, speed, pitch)."""
    last = {"voice": "", "speed": 100, "pitch": 100}  # shared, so it opens as the user left it

    def __init__(self, jobs, texts: list[str], volume: float, parent=None):
        super().__init__(parent, windowTitle="Text to speech")
        self.jobs, self.texts, self.volume, self.listener, self._turn = jobs, texts, volume, Listener(io.BytesIO), 0
        self.setMinimumWidth(480)
        self.text = QPlainTextEdit("\n\n".join(texts), placeholderText="Type what should be said", accessibleName="Text", readOnly=len(texts) > 1)
        self.text.setMinimumHeight(120)
        self.voice = QComboBox(accessibleName="Voice")
        for v in V.voices():
            self.voice.addItem(f"{v.name} ({v.language})", v.id)
        self.voice.setCurrentIndex(max(0, self.voice.findData(self.last["voice"])))
        self.speed = self._slider("Speed", 50, 200)
        self.pitch = self._slider("Pitch", 0, 200)
        note = QLabel(f"Each of the {len(texts)} selected texts is read where it begins." if len(texts) > 1 else
                      "It is read where the selected text begins." if texts else "It is added at the playhead.", wordWrap=True)
        note.setProperty("role", "dim")
        self.state = QLabel(wordWrap=True)
        self.state.setProperty("role", "dim")
        form = QFormLayout(verticalSpacing=10, horizontalSpacing=16)
        for name, widget in (("Voice", self.voice), ("Speed", self.speed), ("Pitch", self.pitch)):
            form.addRow(name, widget)
        self.hear = QPushButton(theme.icon("play"), "Listen")
        self.hear.clicked.connect(self._listen)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.add = buttons.addButton("Add to timeline", QDialogButtonBox.ButtonRole.AcceptRole)
        self.add.setDefault(True)
        buttons.addButton(self.hear, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        layout.addWidget(self.text)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(self.state)
        layout.addWidget(buttons)
        self.text.textChanged.connect(self._check)
        for signal in (self.text.textChanged, self.voice.currentIndexChanged, self.speed.valueChanged, self.pitch.valueChanged):
            signal.connect(self._stop)
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._follow)
        self.finished.connect(self._close)
        self._check()
        if not self.voice.count():
            self.state.setText(NO_VOICE)

    def _slider(self, name: str, low: int, high: int) -> QSlider:
        return QSlider(Qt.Orientation.Horizontal, minimum=low, maximum=high, value=self.last[name.lower()], accessibleName=name,
                       toolTip=f"{name}. Normal is in the middle" if name == "Pitch" else f"{name}, from half to double")

    @property
    def said(self) -> list[tuple]:
        how = self.voice.currentData(), self.speed.value() / 100, self.pitch.value() / 100
        return [(t, *how) for t in (self.texts if len(self.texts) > 1 else [self.text.toPlainText()]) if t.strip()]

    def _check(self):
        ready = bool(self.voice.count() and self.said)
        self.add.setEnabled(ready)
        self.hear.setEnabled(ready)

    def _listen(self):
        if self.listener.state:
            self._stop()
            return
        self._turn += 1
        text, *how = self.said[0]
        self.state.setText("Preparing…")
        self.jobs.run(partial(V.speak, text[:600], *how), partial(self._play, self._turn))

    def _play(self, turn: int, sound, error):
        if turn != self._turn:
            return
        self.state.setText(f"This could not be read: {error}." if error else "")
        if not error:
            self.listener.start(sound, self.volume)
            self.hear.setText("Stop")
            self.hear.setIcon(theme.icon("stop"))
            self._timer.start()

    def _follow(self):
        if self.listener.poll()[0] in ("ended", "failed"):
            self._stop()

    def _stop(self):
        self._turn += 1
        self._timer.stop()
        self.listener.stop()
        self.hear.setText("Listen")
        self.hear.setIcon(theme.icon("play"))

    def _close(self):
        self._stop()
        SpeakDialog.last = {"voice": self.voice.currentData() or "", "speed": self.speed.value(), "pitch": self.pitch.value()}
