"""Memory-safe, Zero-PII local OCR fallback for scanned / Print-to-PDF payslips.

Renders only page 1 of a text-less PDF in RAM via `pypdfium2` and pipes the grayscale
PNG directly to `tesseract` (`stdin` -> `stdout`, zero temporary files on disk).
Concurrency is strictly capped at 1 active OCR job via `asyncio.Semaphore(1)` and
`OMP_THREAD_LIMIT=1` to stay comfortably below Render Free's 512 MB RAM ceiling.
"""

from __future__ import annotations

import asyncio
import importlib
import io
import logging
import os
import shutil
import subprocess

logger = logging.getLogger(__name__)

# Cap simultaneous OCR jobs to 1 so peak RAM stays <= ~250 MB on 512 MB instances.
_OCR_SEMAPHORE: asyncio.Semaphore | None = None
_OCR_SEMAPHORE_LOOP: asyncio.AbstractEventLoop | None = None


def _get_ocr_semaphore() -> asyncio.Semaphore:
    """Return a loop-bound Semaphore(1) (safe across pytest event loops)."""
    global _OCR_SEMAPHORE, _OCR_SEMAPHORE_LOOP
    loop = asyncio.get_running_loop()
    if _OCR_SEMAPHORE is None or _OCR_SEMAPHORE_LOOP is not loop:
        _OCR_SEMAPHORE = asyncio.Semaphore(1)
        _OCR_SEMAPHORE_LOOP = loop
    return _OCR_SEMAPHORE


def is_local_ocr_available() -> bool:
    """Return True when both `tesseract` binary and `pypdfium2` are available."""
    if shutil.which("tesseract") is None:
        return False
    try:
        importlib.import_module("pypdfium2")
    except ImportError:
        return False
    return True


def _render_first_page_png_bytes(raw_bytes: bytes, *, scale: float = 2.5) -> bytes:
    """Render page 1 of a PDF to a compact grayscale PNG strictly in memory."""
    pdfium = importlib.import_module("pypdfium2")

    pdf_doc = pdfium.PdfDocument(raw_bytes)
    try:
        if len(pdf_doc) == 0:
            return b""
        page = pdf_doc[0]
        try:
            bitmap = page.render(scale=scale, grayscale=True)
            try:
                pil_img = bitmap.to_pil()
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG", optimize=False)
                pil_img.close()
                return buf.getvalue()
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        pdf_doc.close()


def extract_ocr_text_from_pdf_bytes(
    raw_bytes: bytes,
    *,
    scale: float = 2.5,
    timeout_seconds: float = 10.0,
) -> str:
    """Run local Tesseract OCR on page 1 of a PDF strictly in RAM (stdin/stdout)."""
    tesseract_bin = shutil.which("tesseract")
    if tesseract_bin is None or not raw_bytes:
        return ""

    try:
        png_bytes = _render_first_page_png_bytes(raw_bytes, scale=scale)
    except Exception as exc:
        logger.warning("Local OCR PDF render failed type=%s", type(exc).__name__)
        return ""

    if not png_bytes:
        return ""

    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"

    for lang in ("spa", "eng"):
        try:
            proc = subprocess.run(  # noqa: S603
                [tesseract_bin, "stdin", "stdout", "-l", lang, "--psm", "6"],
                input=png_bytes,
                capture_output=True,
                timeout=timeout_seconds,
                env=env,
                check=False,
            )
            if proc.returncode == 0:
                text = proc.stdout.decode("utf-8", errors="replace").strip()
                if text:
                    return text
        except subprocess.TimeoutExpired:
            logger.warning("Local OCR timed out after %.1fs", timeout_seconds)
            return ""
        except OSError as exc:
            logger.warning("Local OCR exec failed type=%s", type(exc).__name__)
            return ""
    return ""


async def extract_ocr_text_async(
    raw_bytes: bytes,
    *,
    scale: float = 2.5,
    timeout_seconds: float = 10.0,
) -> str:
    """Queue local OCR through Semaphore(1) and run off the FastAPI event loop."""
    async with _get_ocr_semaphore():
        return await asyncio.to_thread(
            extract_ocr_text_from_pdf_bytes,
            raw_bytes,
            scale=scale,
            timeout_seconds=timeout_seconds,
        )
