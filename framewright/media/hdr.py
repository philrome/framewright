"""HDR pictures made to fit a normal screen. The same sums as the HDR part of the picture shader."""
import numpy as np

WHITE = 203.0  # nits of plain white in HDR footage (ITU-R BT.2408)
PEAK = 1000.0 / WHITE  # what is brighter than this is cut off
KNEE = 0.4  # below this share of plain white, brightness stays as it was filmed
TRANSFERS = {16: "pq", 18: "hlg"}  # AVColorTransferCharacteristic values
BT2020_TO_709 = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]])
# The curve above the knee, which brings PEAK down to 1.
_A = -KNEE ** 2 * (PEAK - 1) / (KNEE ** 2 - 2 * KNEE + PEAK)
_B = (KNEE ** 2 - 2 * KNEE * PEAK + PEAK) / (PEAK - 1)
CURVE = (_B ** 2 + 2 * _B * KNEE + KNEE ** 2) / (_B - _A), _A, _B


def to_sdr(rgb: np.ndarray, transfer: str) -> np.ndarray:
    """BT.2020 colour from 0 to 1, as stored in the file, to BT.709."""
    e = np.clip(rgb.astype(np.float64), 0, 1)
    if transfer == "hlg":
        light = np.where(e <= 0.5, e * e / 3, (np.exp((e - 0.55991073) / 0.17883277) + 0.28466892) / 12)
        light = light * np.maximum(light @ (0.2627, 0.678, 0.0593), 1e-6)[..., None] ** 0.2 * 1000 / WHITE
    else:
        p = e ** (1 / 78.84375)
        light = (np.maximum(p - 0.8359375, 0) / (18.8515625 - 18.6875 * p)) ** (1 / 0.1593017578125) * 10000 / WHITE
    light = np.maximum(light @ BT2020_TO_709.T, 0)
    most = np.clip(light.max(axis=-1, keepdims=True), 1e-6, PEAK)
    scale, a, b = CURVE
    return np.clip(light * np.where(most > KNEE, scale * (most + a) / (most + b) / most, 1), 0, 1) ** (1 / 2.4)


LUMA = {"bt601": (0.299, 0.114), "bt709": (0.2126, 0.0722), "bt2020": (0.2627, 0.0593)}


def yuv_to_rgb(matrix: str, full_range: bool) -> tuple[np.ndarray, tuple]:
    """Rows give R, G, B from (Y, Cb, Cr) after subtracting the returned offset."""
    kr, kb = LUMA[matrix]
    kg = 1 - kr - kb
    m = np.array([[1, 0, 2 * (1 - kr)],
                  [1, -2 * kb * (1 - kb) / kg, -2 * kr * (1 - kr) / kg],
                  [1, 2 * (1 - kb), 0]])
    if full_range:
        return m, (0, 128 / 255, 128 / 255)
    return m * [255 / 219, 255 / 224, 255 / 224], (16 / 255, 128 / 255, 128 / 255)
