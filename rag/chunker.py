"""Heading-aware Markdown chunking. Images remain as alt-text/link references."""
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import tiktoken
import yaml

ENC = tiktoken.get_encoding("cl100k_base")
FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)
HEAD = re.compile(r"^(#{1,6})\s+(.+?)\s*$")

@dataclass
class Document:
    document_id: str
    source_path: str
    metadata: dict[str, Any]
    chunks: list[dict[str, Any]]
    digest: str


def token_count(s: str) -> int:
    return len(ENC.encode(s))


def parse_markdown(path: Path, root: Path, target: int, overlap: int) -> Document:
    if target <= 0 or overlap < 0 or overlap >= target:
        raise ValueError("Require target > 0 and 0 <= overlap < target")
    raw = path.read_text(encoding="utf-8-sig")
    match = FRONT.match(raw)
    if not match:
        raise ValueError(f"Missing YAML front matter: {path}")
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict) or not meta.get("id") or not meta.get("title"):
        raise ValueError(f"Front matter requires id and title: {path}")
    body = raw[match.end():]
    sections = []
    headings = []
    lines = []
    def flush():
        text = "\n".join(lines).strip()
        if text:
            sections.append((" > ".join(headings) or str(meta["title"]), text))
    for line in body.splitlines():
        h = HEAD.match(line)
        if h:
            flush()
            lines = []
            level = len(h.group(1))
            headings = headings[:level-1] + [h.group(2)]
        else:
            lines.append(line)
    flush()
    chunks = []
    for heading, text in sections:
        # Split oversized sections by paragraph first, then by token window.
        paragraphs = re.split(r"\n\s*\n", text)
        buffer = ""
        def add(value):
            value = value.strip()
            if value:
                chunks.append({"heading_path": heading, "content": value, "token_count": token_count(value)})
        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if token_count(paragraph) > target:
                if buffer:
                    add(buffer)
                    buffer = ""
                toks = ENC.encode(paragraph)
                step = target - overlap
                for start in range(0, len(toks), step):
                    piece = ENC.decode(toks[start:start+target])
                    add(piece)
                    if start + target >= len(toks):
                        break
            elif buffer and token_count(buffer + "\n\n" + paragraph) > target:
                add(buffer)
                buffer = paragraph
            else:
                buffer = (buffer + "\n\n" + paragraph).strip()
        if buffer:
            add(buffer)
    for i, chunk in enumerate(chunks):
        chunk["chunk_index"] = i
        chunk["chunk_id"] = hashlib.sha256(f"{meta['id']}:{i}".encode()).hexdigest()[:32]
    return Document(str(meta["id"]), str(path.relative_to(root)), meta, chunks, hashlib.sha256(raw.encode()).hexdigest())
