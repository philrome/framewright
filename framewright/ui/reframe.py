"""The window for giving the project another shape."""
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from ..render.reframe import MODES, SHAPES, frame_size

NOTES = {"follow": "Looks at each video and keeps faces in view, or else what moves or stands out. Look through the result. "
                   "You can correct it with Position in Details.",
         "middle": "Fills the frame and cuts off both sides equally.",
         "blur": "Nothing is cut off. A large, blurred copy of the picture fills the rest.",
         "all": "Nothing is cut off. Bars fill the rest."}


class ReframeDialog(QDialog):
    def __init__(self, width: int, height: int, parent=None):
        super().__init__(parent, windowTitle="Change shape")
        self.now = width, height
        self.setMinimumWidth(420)
        self.shape, self.mode = QComboBox(accessibleName="Shape"), QComboBox(accessibleName="Videos and photos")
        for key, label in SHAPES.items():
            self.shape.addItem(label, key)
        for key, label in MODES.items():
            self.mode.addItem(label, key)
        self.shape.setCurrentIndex(0 if width >= height else list(SHAPES).index("16:9"))
        self.note, self.result_ = QLabel(wordWrap=True), QLabel()
        self.note.setProperty("role", "dim")
        self.note.setMinimumHeight(56)
        form = QFormLayout(verticalSpacing=10, horizontalSpacing=16)
        form.addRow("Shape", self.shape)
        form.addRow("Videos and photos", self.mode)
        form.addRow("Frame size", self.result_)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.ok = buttons.addButton("Change shape", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(buttons)
        self.shape.currentIndexChanged.connect(self._show)
        self.mode.currentIndexChanged.connect(self._show)
        self._show()

    @property
    def size_(self) -> tuple[int, int]:
        return frame_size(self.shape.currentData(), *self.now)

    def _show(self):
        self.note.setText(NOTES[self.mode.currentData()])
        self.result_.setText("{} × {}".format(*self.size_))
        self.ok.setEnabled(self.size_ != self.now)
