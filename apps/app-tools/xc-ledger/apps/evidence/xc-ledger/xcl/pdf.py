"""xcl.pdf -- a minimal, deterministic PDF writer with no dependencies.

An evidence document has one unusual requirement: regenerating it from the same
inputs must produce the *same bytes*, or it cannot be hashed, filed or signed. That
constrains everything here. Dates come from the ledger's own timestamp rather than
the wall clock; the file identifier is derived from the body instead of randomised;
streams are stored uncompressed, because a zlib version that differs by one release
would otherwise change the output on another machine; and only the standard-14 fonts
are used, so nothing needs embedding.

The layout engine is deliberately small -- headings, paragraphs, monospace blocks,
tables and rules -- which is all an evidence dossier needs. Prose wrapping estimates
Helvetica widths from character classes rather than shipping font metrics; a few
percent of slack keeps lines inside the margin without pretending to typeset.
"""

from __future__ import annotations

import datetime
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

# Page geometry in PostScript points (1/72 inch). A4 by default: this is a metric
# organisation's document, and the choice stays configurable for US reviewers.
PAGES = {
    "a4":     (595.0, 842.0),
    "letter": (612.0, 792.0),
}

MARGIN = 54.0            # 0.75 inch all round
LEADING = 1.35           # line spacing as a multiple of font size

# Rough Helvetica advance widths, by character class, in ems. Courier is exactly
# 0.6 em per glyph, so monospace wrapping needs no table at all.
_NARROW = set("ijltfrI.,;:'!|()[]{}/\\-` ")
_WIDE = set("mwMW@%&")


def _em(ch: str) -> float:
    if ch in _NARROW:
        return 0.30
    if ch in _WIDE:
        return 0.80
    if ch.isdigit() or ch.isupper():
        return 0.62
    return 0.54


def text_width(text: str, size: float, mono: bool = False) -> float:
    """Estimated rendered width of `text` in points."""
    per = 0.6 if mono else sum(_em(c) for c in text)
    return len(text) * size * 0.6 if mono else per * size


def wrap(text: str, size: float, max_width: float, mono: bool = False) -> list[str]:
    """Greedy word wrap that respects the estimated width budget."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words, current = paragraph.split(), ""
        if not words:
            lines.append("")
            continue
        for word in words:
            candidate = f"{current} {word}".strip()
            if text_width(candidate, size, mono) <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _escape(text: str) -> str:
    """Encode for a PDF string object: Latin-1 with escapes, unknown glyphs dropped."""
    out = []
    for ch in text.encode("cp1252", errors="replace").decode("cp1252", errors="replace"):
        if ch in "()\\":
            out.append("\\" + ch)
        elif 32 <= ord(ch) < 127 or ord(ch) >= 160:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


@dataclass
class Pdf:
    """A document under construction, rendered page by page on demand."""

    title: str = "xc-ledger dossier"
    author: str = "xc-ledger"
    timestamp: datetime.datetime | None = None     # from the ledger, never from the clock
    page_size: tuple[float, float] = PAGES["a4"]
    pages: list[list[str]] = field(default_factory=list)
    y: float = 0.0                                       # text cursor, top-down
    _ops: list[str] = field(default_factory=list, repr=False)

    # ---- geometry ---------------------------------------------------------
    @property
    def width(self) -> float:
        return self.page_size[0]

    @property
    def height(self) -> float:
        return self.page_size[1]

    @property
    def text_width_available(self) -> float:
        return self.width - 2 * MARGIN

    # ---- page management --------------------------------------------------
    def new_page(self) -> None:
        if self._ops:
            self.pages.append(self._ops)
        self._ops = []
        self.y = self.height - MARGIN              # cursor, top-down in points

    def ensure_room(self, needed: float) -> None:
        if self.y - needed < MARGIN:
            self.new_page()

    # ---- primitives -------------------------------------------------------
    def _text(self, text: str, x: float, y: float, size: float, font: str = "F1") -> None:
        self._ops.append(f"BT /{font} {size:g} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm "
                         f"({_escape(text)}) Tj ET")

    def _line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        self._ops.append(f"{width:g} w {x0:.2f} {y0:.2f} m {x1:.2f} {y1:.2f} l S")

    # ---- blocks -----------------------------------------------------------
    def title_block(self, title: str, subtitle: str = "") -> None:
        self.new_page()
        self._text(title, MARGIN, self.y - 18, 20, "F2")
        self.y -= 30
        if subtitle:
            for line in wrap(subtitle, 10, self.text_width_available):
                self._text(line, MARGIN, self.y, 10)
                self.y -= 10 * LEADING
        self.rule()

    def heading(self, text: str, level: int = 1) -> None:
        size = {1: 14, 2: 12}.get(level, 11)
        self.ensure_room(size * 3)
        self.y -= size * LEADING
        self._text(text, MARGIN, self.y, size, "F2")
        self.y -= size * 0.6

    def paragraph(self, text: str, size: float = 10, indent: float = 0.0) -> None:
        for line in wrap(text, size, self.text_width_available - indent):
            self.ensure_room(size * LEADING)
            self._text(line, MARGIN + indent, self.y, size)
            self.y -= size * LEADING

    def mono(self, lines: list[str], size: float = 8.5) -> None:
        """Monospace block; long lines wrap on word boundaries, never mid-word.

        Evidence text is read as much as skimmed, and a finding broken across lines in
        the middle of a property key invites misreading -- so wrapping prefers spaces and
        only splits a token that cannot fit on a line by itself.
        """
        budget = max(8, int(self.text_width_available / (size * 0.6)))

        def chunks_of(line: str) -> list[str]:
            out, current = [], ""
            for word in line.split(" "):
                while len(word) > budget:                 # an unbreakable long token
                    if current:
                        out.append(current); current = ""
                    out.append(word[:budget]); word = word[budget:]
                candidate = f"{current} {word}".strip()
                if len(candidate) <= budget or not current:
                    current = candidate
                else:
                    out.append(current); current = word
            out.append(current)
            return [c for c in out] or [""]

        for line in lines:
            chunks = chunks_of(line)
            for j, chunk in enumerate(chunks):
                self.ensure_room(size * LEADING)
                # Continuation lines indent past the label column so alignment survives.
                self._text(chunk, MARGIN + 8 + (6 if j else 0), self.y, size, "F3")
                self.y -= size * LEADING

    def rule(self) -> None:
        self.ensure_room(8)
        self.y -= 4
        self._line(MARGIN, self.y, self.width - MARGIN, self.y, 0.6)
        self.y -= 8

    def table(self, headers: list[str], rows: list[list[str]], widths: list[float],
              size: float = 9.0) -> None:
        """A ruled table whose cells wrap rather than truncate.

        Clipping a cell would silently delete evidence -- the one thing an evidence
        document must never do -- so every column is wrapped to its own width and the
        row grows to fit the tallest cell.
        """
        line_h = size * LEADING
        pad = 3.0

        def cells(text: str, frac: float) -> list[str]:
            return wrap(str(text), size, self.text_width_available * frac - 6) or [""]

        # Header row
        header_lines = [cells(h, f) for h, f in zip(headers, widths)]
        head_h = max(len(col) for col in header_lines) * line_h + pad
        self.ensure_room(head_h + line_h)
        x = MARGIN
        for column, frac in zip(header_lines, widths):
            y = self.y - head_h + line_h
            for line in column:
                self._text(line, x, y, size, "F2")
                y -= line_h
            x += self.text_width_available * frac
        self.y -= head_h
        self._line(MARGIN, self.y + pad, self.width - MARGIN, self.y + pad, 0.8)

        # Data rows: tallest cell decides the height, so nothing overlaps.
        for row in rows:
            wrapped = [cells(cell, f) for cell, f in zip(row, widths)]
            height = max(len(col) for col in wrapped) * line_h + pad
            if self.y - height < MARGIN:                 # a row is never split across pages
                self.new_page()
            x = MARGIN
            for column, frac in zip(wrapped, widths):
                y = self.y - height + line_h
                for line in column:
                    self._text(line, x, y, size)
                    y -= line_h
                x += self.text_width_available * frac
            self.y -= height

    def spacer(self, points: float = 6.0) -> None:
        self.y -= points

    # ---- rendering --------------------------------------------------------
    def finish(self) -> bytes:
        """Serialise the document; unchanged state always yields identical bytes."""
        if self._ops or not self.pages:
            self.pages.append(self._ops)
            self._ops = []

        total = len(self.pages)
        stamp = (self.timestamp or datetime.datetime(1970, 1, 1)).replace(microsecond=0)
        pdf_date = "D:" + stamp.strftime("%Y%m%d%H%M%S")

        objects: list[bytes] = []                         # index i-1 is object i

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        # Content streams first, so their ids are known before any page refers to them.
        contents_ids = []
        for index, ops in enumerate(self.pages, start=1):
            footer = (f"BT /F1 8 Tf 1 0 0 1 {MARGIN:.2f} {MARGIN - 18:.2f} Tm "
                      f"(Page {index} of {total}) Tj ET")
            stream = "\n".join(ops + [footer]).encode("cp1252", errors="replace")
            contents_ids.append(add(b"<< /Length %d >>\nstream\n" % len(stream)
                                    + stream + b"\nendstream"))

        fonts = {key: add(f"<< /Type /Font /Subtype /Type1 /BaseFont {name} >>".encode())
                 for key, name in (("F1", "/Helvetica"), ("F2", "/Helvetica-Bold"),
                                   ("F3", "/Courier"))}

        # The Pages object takes the next free id, and its children follow it one by one.
        pages_id = len(objects) + 1
        kids = " ".join(f"{pages_id + 1 + i} 0 R" for i in range(total))
        add(f"<< /Type /Pages /Kids [{kids}] /Count {total} >>".encode())

        resources = ("<< /Font << " + " ".join(f"/{k} {v} 0 R" for k, v in fonts.items())
                     + " >> >>")
        for i in range(total):
            add((f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {self.width:.2f} "
                 f"{self.height:.2f}] /Resources {resources} "
                 f"/Contents {contents_ids[i]} 0 R >>").encode())

        catalog_id = len(objects) + 1
        add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
        info_id = len(objects) + 1
        title_hexs = self.title.encode("utf-16-be").hex()
        author_hex = self.author.encode("utf-16-be").hex()
        add((f"<< /Title <FEFF{title_hexs}> /Author <FEFF{author_hex}> "
             f"/Creator <FEFF78632d6c6564676572> /CreationDate ({pdf_date}) "
             f"/ModDate ({pdf_date}) >>").encode())

        head = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
        offsets: list[int] = []
        body = bytearray(head)
        for i, obj in enumerate(objects, start=1):
            offsets.append(len(body))
            body += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"

        xref_at = len(body)
        body += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
        for off in offsets:
            body += f"{off:010d} 00000 n \n".encode()

        # The file identifier is derived from the body; a random one would break
        # determinism, which is the entire point of this module.
        file_id = hashlib.sha256(bytes(body)).hexdigest()[:32]
        body += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R "
                 f"/Info {info_id} 0 R /ID [<{file_id}> <{file_id}>] >>\n"
                 f"startxref\n{xref_at}\n%%EOF\n").encode()
        return bytes(body)

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.write_bytes(self.finish())
        return p
