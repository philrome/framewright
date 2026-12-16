"""The models that write down what is said. They are large, so each is downloaded when it is first used."""
import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .online import BLOCK, OnlineError, open_address

ADDRESS = "https://huggingface.co/Systran/faster-whisper-{}/resolve/{}/{}"
PARTS = ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin")  # the large one last


@dataclass(frozen=True)
class Model:
    label: str
    version: str  # a fixed one, so that it is always the file that was tried
    size: int  # of model.bin, in bytes
    check: str  # its SHA-256


# OpenAI's Whisper (MIT), converted by Systran (MIT).
MODELS = {
    "tiny": Model("Tiny, fastest", "d90ca5fe260221311c53c58e660288d3deb8d356", 75538270, "dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1"),
    "base": Model("Base", "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66", 145217532, "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
    "small": Model("Small, more accurate", "536b0662742c02347bc0e980a01041f333bce120", 483546902,
                   "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    "medium": Model("Medium, slow but best", "08e178d48790749d25932bbc082711ddcfdfbc4f", 1527906378,
                    "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae"),
}


def megabytes(name: str) -> str:
    size = MODELS[name].size + 2_700_000  # the small files
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def have(name: str, folder: Path) -> bool:
    """Whether it has been downloaded. A folder that was only half filled has another name."""
    return all((folder / name / part).is_file() for part in PARTS)


def fetch(name: str, folder: Path, cancelled=lambda: False, progress=lambda share: None):
    """Download a model into `folder`, or nothing at all if that fails. shortcut: it starts from the beginning after a lost connection."""
    model, half = MODELS[name], folder / f"{name}.part"
    try:
        shutil.rmtree(half, ignore_errors=True)
        half.mkdir(parents=True)
        for part in PARTS:
            done, sums = 0, hashlib.sha256()
            with open_address(ADDRESS.format(name, model.version, part)) as answer, open(half / part, "wb") as file:
                while data := answer.read(BLOCK):
                    if cancelled():
                        return
                    done += len(data)
                    if done > model.size:
                        raise OnlineError("the server sent something else")
                    sums.update(data)
                    file.write(data)
                    if part == "model.bin":
                        progress(done / model.size)
            if not done or part == "model.bin" and (done != model.size or sums.hexdigest() != model.check):
                raise OnlineError("the download was not complete. Try again")
        shutil.rmtree(folder / name, ignore_errors=True)
        os.replace(half, folder / name)
    except OSError as e:
        raise OnlineError(f"it could not be saved in {folder}: {e.strerror or 'the connection was lost'}") from e
    finally:
        shutil.rmtree(half, ignore_errors=True)
