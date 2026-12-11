"""Image metrics of one decoded BGR frame."""

from __future__ import annotations

import cv2
import numpy as np

LIT_LEVEL = 60
LIT_WIDTH = 364
DEAD_LIT_FRACTION = 0.02


def sharpness(bgr: np.ndarray) -> float:
    """Variance of the Laplacian of luma."""
    return float(cv2.Laplacian(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())


def lit_fraction(bgr: np.ndarray) -> float:
    """Share of pixels with luma > LIT_LEVEL, at LIT_WIDTH px width."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    if w > LIT_WIDTH:
        gray = cv2.resize(gray, (LIT_WIDTH, max(1, int(h * LIT_WIDTH / w))), interpolation=cv2.INTER_AREA)
    return float((gray > LIT_LEVEL).mean())
