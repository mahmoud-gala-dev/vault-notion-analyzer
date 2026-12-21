"""استخراج نص من PDF من غير أي مكتبة خارجية.

الترتيب:
1. لو `pdftotext` متاح على الجهاز (poppler) بنستخدمه — أفضل جودة.
2. غير كده بنفك ضغط الـstreams بـzlib ونقرا أوامر النص (Tj / TJ / ' / ") من محتوى الصفحات.
3. لو مفيش نص قابل للاستخراج (PDF صور) بنرجع نص فاضي مع سبب واضح.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import zlib
from typing import List, Tuple

TEXT_OPERATOR = re.compile(rb"\((?:\\.|[^\\()])*\)\s*Tj|\[(?:[^\[\]]|\\.)*\]\s*TJ", re.DOTALL)
STRING_LITERAL = re.compile(rb"\((?:\\.|[^\\()])*\)", re.DOTALL)
STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)


def _unescape_pdf_string(raw: bytes) -> str:
    """يفك رموز الهروب في نص PDF، ويرجع نص UTF-8/لatin حسب الحاجة."""
    body = raw[1:-1]
    out = bytearray()
    index = 0
    while index < len(body):
        char = body[index]
        if char == 0x5C and index + 1 < len(body):  # backslash
            nxt = body[index + 1]
            mapping = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12, 0x28: 40, 0x29: 41, 0x5C: 92}
            if nxt in mapping:
                out.append(mapping[nxt])
                index += 2
                continue
            if 0x30 <= nxt <= 0x37:  # octal
                octal = bytearray()
                index += 1
                while index < len(body) and len(octal) < 3 and 0x30 <= body[index] <= 0x37:
                    octal.append(body[index])
                    index += 1
                out.append(int(octal.decode() or "0", 8) & 0xFF)
                continue
            index += 2
            continue
        out.append(char)
        index += 1

    data = bytes(out)
    # نصوص عربية في PDF بتيجي غالبًا UTF-16BE
    if data[:2] == b"\xfe\xff":
        return data[2:].decode("utf-16-be", errors="ignore")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


def _extract_from_streams(data: bytes) -> str:
    pieces: List[str] = []
    for match in STREAM.finditer(data):
        raw = match.group(1)
        try:
            content = zlib.decompress(raw)
        except zlib.error:
            content = raw  # بعض الـstreams مش مضغوطة
        if b"Tj" not in content and b"TJ" not in content:
            continue
        for op in TEXT_OPERATOR.finditer(content):
            for literal in STRING_LITERAL.finditer(op.group(0)):
                text = _unescape_pdf_string(literal.group(0))
                if text.strip():
                    pieces.append(text)
        pieces.append("\n")
    return " ".join(pieces)


def extract_text(path: str) -> Tuple[str, str]:
    """يرجع (النص، الطريقة) — الطريقة: pdftotext | python | none."""
    if shutil.which("pdftotext"):
        try:
            result = subprocess.run(
                ["pdftotext", "-layout", "-enc", "UTF-8", path, "-"],
                capture_output=True, timeout=60, check=False,
            )
            text = result.stdout.decode("utf-8", errors="replace").strip()
            if text:
                return text, "pdftotext"
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return "", "none"

    text = _extract_from_streams(data).strip()
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return (text, "python") if text else ("", "none")
