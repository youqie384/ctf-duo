#!/usr/bin/env python3
"""工具输出压缩：HTML/JS/CSS/JSON 短预览 + 二进制 hex 头 + 文本头尾截断，原始落盘可回溯。

借 CAI 工具输出压缩设计（思路非代码）。仅标准库。
预览只是索引，原始输出始终落盘，任一预览可定位原始文件。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

_EP_RE = re.compile(r"""["'`](/[^"'`]+|https?://[^"'`]+)["'`]""")
_MAX_ENDPOINTS_SHOWN = 40


def detect_kind(data: bytes, filename: str | None = None) -> str:
    """判定输出类型：html/js/css/json/binary/text。文件名后缀优先，其次内容嗅探。"""
    if filename:
        ext = Path(filename).suffix.lower()
        if ext == ".js":
            return "js"
        if ext == ".css":
            return "css"
        if ext in (".html", ".htm"):
            return "html"
        if ext == ".json":
            return "json"
    if b"\x00" in data[:1024]:
        return "binary"
    stripped = data.lstrip()
    if stripped[:1] in (b"{", b"["):
        try:
            json.loads(data)
            return "json"
        except (ValueError, UnicodeDecodeError):
            pass
    head = data[:512].lower()
    if b"<html" in head or b"<!doctype html" in head:
        return "html"
    sample = data[:2048].decode("utf-8", errors="replace")
    if re.search(r"\b(function|const|let|var)\b|=>|fetch\(|axios", sample):
        return "js"
    return "text"


def extract_endpoints(text: str) -> list[str]:
    """从 JS/文本中提取引号内以 / 开头的接口路径，去重排序。"""
    found = {m.group(1) for m in _EP_RE.finditer(text)}
    return sorted(found)


def _head_tail(text: str, head: int, tail: int) -> str:
    lines = text.splitlines()
    if len(lines) <= head + tail:
        return text
    omitted = len(lines) - head - tail
    middle = f"... [truncated {omitted} lines] ..."
    head_part = lines[:head] if head > 0 else []
    tail_part = lines[len(lines) - tail:] if tail > 0 else []
    return "\n".join(head_part + [middle] + tail_part)


def _cap(out: str, max_chars: int) -> str:
    if len(out) <= max_chars:
        return out
    marker = "…[capped]"
    keep = max(0, max_chars - len(marker))
    return out[:keep] + marker


def _json_summary(obj: object) -> str:
    if isinstance(obj, dict):
        parts = [f"{k}: {type(v).__name__}" for k, v in obj.items()]
        return "json keys: " + ", ".join(parts)
    if isinstance(obj, list):
        return f"json array: {len(obj)} items"
    return f"json: {type(obj).__name__}"


def make_preview(
    data: bytes,
    kind: str,
    head: int = 40,
    tail: int = 20,
    max_chars: int = 4000,
) -> str:
    """生成短预览：二进制仅 hex 头；JSON 结构摘要+头尾；其余文本头尾截断。总长 ≤ max_chars。"""
    head = max(0, head)
    tail = max(0, tail)
    if kind == "binary":
        return _cap(
            f"binary: {len(data)} bytes; hex[0:64]={data[:64].hex()}", max_chars
        )
    text = data.decode("utf-8", errors="replace")
    if kind == "json":
        try:
            summary = _json_summary(json.loads(text))
        except ValueError:
            summary = ""
        body = _head_tail(text, head, tail)
        return _cap(f"{summary}\n{body}" if summary else body, max_chars)
    return _cap(_head_tail(text, head, tail), max_chars)


def save_raw(data: bytes, out_dir: Path, name: str) -> Path:
    """原始输出落盘（自动建目录），返回实际路径供预览指针回溯。

    同名不同内容用内容哈希消歧，绝不覆盖既有证据；同名同内容复用同一路径。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / Path(name).name
    if path.exists():
        if path.read_bytes() == data:
            return path
        digest = hashlib.sha256(data).hexdigest()[:8]
        path = out_dir / f"{path.stem}-{digest}{path.suffix}"
    path.write_bytes(data)
    return path


def _nonneg_int(value: str) -> int:
    iv = int(value)
    if iv < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return iv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="工具输出压缩 + 原始落盘")
    parser.add_argument("file", help="原始输出文件")
    parser.add_argument("--out-dir", default="03-资产测绘", help="原始落盘目录")
    parser.add_argument("--head", type=_nonneg_int, default=40)
    parser.add_argument("--tail", type=_nonneg_int, default=20)
    parser.add_argument("--max-chars", type=int, default=4000)
    args = parser.parse_args(argv)

    src = Path(args.file)
    data = src.read_bytes()
    kind = detect_kind(data, filename=src.name)
    raw_path = save_raw(data, Path(args.out_dir), src.name)
    preview = make_preview(data, kind, args.head, args.tail, args.max_chars)

    print(f"# kind={kind} bytes={len(data)} raw={raw_path}")
    if kind != "binary":
        endpoints = extract_endpoints(data.decode("utf-8", errors="replace"))
        if endpoints:
            shown = endpoints[:_MAX_ENDPOINTS_SHOWN]
            extra = len(endpoints) - len(shown)
            suffix = f" (+{extra} more, see raw)" if extra else ""
            print("# endpoints: " + ", ".join(shown) + suffix)
    print(preview)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())