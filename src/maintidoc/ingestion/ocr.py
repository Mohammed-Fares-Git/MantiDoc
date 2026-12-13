"""Local OCR adapters (RapidOCR default, optional Tesseract, Noop for tests)."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image


class RapidOCREngine:
    """Pure-Python ONNX OCR via rapidocr_onnxruntime."""

    def __init__(self) -> None:
        self._ocr = None

    def _get_ocr(self):
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
        return self._ocr

    def extract_text(self, image_bytes: bytes) -> str:
        with Image.open(io.BytesIO(image_bytes)) as im:
            rgb = im.convert("RGB")
            if max(rgb.size) > 1200:
                rgb.thumbnail((1200, 1200))
            arr = np.asarray(rgb)
        result, _ = self._get_ocr()(arr)
        if not result:
            return ""
        lines = [item[1].strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
        return "\n".join(lines)


class TesseractOCREngine:
    """CLI Tesseract OCR adapter when tesseract binary is installed."""

    def __init__(self, lang: str = "fra+eng") -> None:
        self.lang = lang
        if not shutil.which("tesseract"):
            raise RuntimeError("tesseract binary not found in PATH")

    def extract_text(self, image_bytes: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp:
            Path(tmp.name).write_bytes(image_bytes)
            proc = subprocess.run(
                ["tesseract", tmp.name, "stdout", "-l", self.lang],
                capture_output=True,
                text=True,
                check=False,
                timeout=100,
            )
            return proc.stdout.strip()


class NoopOCREngine:
    """Fast no-op OCR engine for unit tests that do not test OCR."""

    def extract_text(self, image_bytes: bytes) -> str:
        return ""
