#!/usr/bin/env python3
"""Audit Chinese prose for originality, repetition, and style-overfit risks."""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET


PROTECTED_TERMS = [
    "路明非", "路鸣泽", "楚子航", "陈墨瞳", "绘梨衣", "恺撒加图索",
    "卡塞尔学院", "尼伯龙根", "言灵", "混血种", "尼德霍格", "秘党",
    "吕归尘", "阿苏勒", "姬野", "羽然", "天驱", "辰月", "青阳部",
    "九州缥缈录", "上海堡垒", "龙族Ⅰ", "龙族Ⅱ", "龙族Ⅲ", "龙族IV",
]

CLICHES = [
    "命运的齿轮", "风像刀", "世界在这一刻安静下来", "少年终将",
    "宿命般", "仿佛过了一个世纪", "空气仿佛凝固", "嘴角勾起一抹",
]

ABSTRACT_WORDS = [
    "命运", "世界", "孤独", "勇气", "宿命", "青春", "永恒", "王座",
]

COMMON_IMAGES = [
    "雨", "黄昏", "天台", "车站", "旧票", "电影票", "糖", "风衣", "月光",
]

STYLE_MARKERS = [
    "忽然", "仿佛", "似乎", "不知道", "也许", "大概", "缓缓", "轻轻",
    "低声", "淡淡", "默默", "呆呆", "一瞬间", "沉默了",
]


def read_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    root = ET.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for para in root.findall(".//w:p", ns):
        text = "".join(node.text or "" for node in para.findall(".//w:t", ns))
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        return read_docx(path)
    return decode_text(path.read_bytes())


def collect_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            for suffix in ("*.txt", "*.md", "*.docx"):
                files.extend(path.rglob(suffix))
        elif path.suffix.lower() in {".txt", ".md", ".docx"}:
            files.append(path)
    return sorted(set(files))


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def split_paragraphs(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"\n+", text) if part.strip()]


def split_sentences(text: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"(?<=[。！？!?；;])", text)
        if part.strip()
    ]


def count_terms(text: str, terms: list[str], minimum: int = 1) -> dict[str, int]:
    return {
        term: count
        for term in terms
        if (count := text.count(term)) >= minimum
    }


def audit(path: Path, opener_len: int) -> dict[str, object]:
    text = read_text(path)
    dense = compact(text)
    paragraphs = split_paragraphs(text)
    sentences = split_sentences(text)

    protected = count_terms(dense, PROTECTED_TERMS)
    cliches = count_terms(dense, CLICHES)
    abstract = count_terms(dense, ABSTRACT_WORDS)
    images = count_terms(dense, COMMON_IMAGES, minimum=2)
    style_markers = count_terms(dense, STYLE_MARKERS)

    openers = Counter()
    for paragraph in paragraphs:
        value = compact(paragraph)
        if len(value) >= opener_len:
            openers[value[:opener_len]] += 1
    repeated_openers = {key: count for key, count in openers.items() if count >= 3}

    long_sentences = [compact(sentence) for sentence in sentences if len(compact(sentence)) >= 18]
    repeated_sentences = {
        sentence: count
        for sentence, count in Counter(long_sentences).items()
        if count >= 2
    }

    lengths = [len(compact(sentence)) for sentence in sentences if compact(sentence)]
    short_ratio = sum(length <= 12 for length in lengths) / len(lengths) if lengths else 0.0
    long_ratio = sum(length >= 45 for length in lengths) / len(lengths) if lengths else 0.0
    average_length = sum(lengths) / len(lengths) if lengths else 0.0
    abstract_per_1000 = sum(abstract.values()) * 1000 / max(len(dense), 1)
    marker_per_1000 = sum(style_markers.values()) * 1000 / max(len(dense), 1)
    quoted = sum(len(compact(value)) for value in re.findall(r"[“「](.*?)[”」]", text, re.S))
    quote_ratio = quoted / max(len(dense), 1)

    return {
        "path": path,
        "chars": len(dense),
        "protected": protected,
        "cliches": cliches,
        "abstract_per_1000": abstract_per_1000,
        "style_markers": style_markers,
        "marker_per_1000": marker_per_1000,
        "images": images,
        "repeated_openers": repeated_openers,
        "repeated_sentences": repeated_sentences,
        "average_length": average_length,
        "short_ratio": short_ratio,
        "long_ratio": long_ratio,
        "quote_ratio": quote_ratio,
    }


def print_mapping(title: str, values: dict[str, int], limit: int = 20) -> None:
    if not values:
        return
    print(f"{title}:")
    for key, count in sorted(values.items(), key=lambda item: (-item[1], item[0]))[:limit]:
        print(f"  {count}x {key}")


def print_warnings(result: dict[str, object], mode: str) -> None:
    if result["short_ratio"] > 0.55:
        print("warning: short-sentence rhythm may be mechanical")
    if mode == "fiction" and result["long_ratio"] > 0.38:
        print("warning: long-sentence density may reduce scene clarity")
    if mode == "essay" and result["short_ratio"] > 0.45:
        print("warning: essay rhythm may be too clipped")
    if result["abstract_per_1000"] > 5:
        print("warning: abstract theme words may be replacing concrete action")
    if result["marker_per_1000"] > 8:
        print("warning: high-frequency style markers may create imitation-by-tic")
    image_hits = sum(result["images"].values())
    if image_hits * 1000 / max(result["chars"], 1) > 4:
        print("warning: familiar atmospheric images may be over-concentrated")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--mode", choices=("fiction", "essay"), default="fiction")
    parser.add_argument("--opener-len", type=int, default=8)
    parser.add_argument("--warn-only", action="store_true")
    args = parser.parse_args()

    files = collect_files(args.paths)
    if not files:
        print("No .txt, .md, or .docx files found.", file=sys.stderr)
        return 2

    protected_found = False
    for path in files:
        result = audit(path, args.opener_len)
        print(f"\n== {result['path']} ==")
        print(f"chars: {result['chars']}")
        print(f"average sentence length: {result['average_length']:.1f}")
        print(f"short-sentence ratio: {result['short_ratio']:.1%}")
        print(f"long-sentence ratio: {result['long_ratio']:.1%}")
        print(f"quoted-text ratio: {result['quote_ratio']:.1%}")
        print(f"abstract words / 1000 chars: {result['abstract_per_1000']:.1f}")
        print(f"style markers / 1000 chars: {result['marker_per_1000']:.1f}")

        protected = result["protected"]
        if protected:
            protected_found = True
            print_mapping("protected-term hits", protected)
        print_mapping("cliche hits", result["cliches"])
        print_mapping("style-marker hits", result["style_markers"])
        print_mapping("repeated image words", result["images"])
        print_mapping("repeated paragraph openers", result["repeated_openers"])
        print_mapping("repeated long sentences", result["repeated_sentences"], limit=10)
        print_warnings(result, args.mode)

    return 0 if args.warn_only or not protected_found else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
