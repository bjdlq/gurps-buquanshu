#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
L1 提取器 —— raw/ 里的 docx / txt / pdf → work/extract/*.md

设计要点：
  · raw/ 只读，永不改动
  · 输出镜像原始子目录结构，图片放到同级的 <文件名>.assets/
  · 每份产物首行写一行机器可读的元信息注释，供后续阶段解析
  · PDF 逐页输出 `=== PAGE n ===` 分页标记，表格优先转 HTML，结构乱了自动改渲染成图片
  · 幂等：源文件哈希未变且产物存在则跳过（--force 可强制重跑）

用法：
  $PY tools\\extract.py
  $PY tools\\extract.py --force
  $PY tools\\extract.py --only 玩家手册
  $PY tools\\extract.py --pdf-table image      # PDF 表格一律转图片
  $PY tools\\extract.py --docx-format html     # docx 输出 HTML（复杂表格更保真）
"""

from __future__ import annotations

import argparse
import html as html_mod
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

PAGE_FMT = "=== PAGE {n} ==="
META_RE = re.compile(r"^<!--extract:\s*(\{.*?\})\s*-->\s*$", re.M)


# ------------------------------------------------------------------ 通用

def norm_text(t: str) -> str:
    """统一换行、去 BOM、压掉过多空行。不做任何内容改写。"""
    t = t.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "")
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{4,}", "\n\n\n", t)
    return t.strip() + "\n"


def build_meta_block(meta: dict) -> str:
    payload = json.dumps(meta, ensure_ascii=False, sort_keys=True)
    return f"<!--extract: {payload} -->"


def rewrite_image_links(md: str, media_dir: Path, rel_prefix: str) -> str:
    """把 pandoc / 提取器写出的图片路径统一改成 <rel_prefix>/<basename>。"""
    media_dir = media_dir.resolve()

    def fix(raw: str) -> str:
        p = raw.strip()
        if not p or p.startswith(("http://", "https://", "data:")):
            return raw
        name = Path(p.replace("\\", "/")).name
        try:
            if Path(p).is_absolute() or p.replace("\\", "/").startswith("./"):
                cand = Path(p)
                if cand.exists():
                    name = cand.name
        except OSError:
            pass
        return f"{rel_prefix}/{name}"

    md = re.sub(r"(!\[[^\]]*\]\()([^)\s]+)(\s+[^)]*)?(\))",
                lambda m: m.group(1) + fix(m.group(2)) + (m.group(3) or "") + m.group(4), md)
    md = re.sub(r"(<img\b[^>]*?\bsrc=[\"'])([^\"']+)([\"'])",
                lambda m: m.group(1) + fix(m.group(2)) + m.group(3), md, flags=re.I)
    return md


def _pymupdf_version(mod) -> str:
    v = getattr(mod, "__version__", None)
    if v:
        return str(v)
    ver = getattr(mod, "version", None)
    if isinstance(ver, (tuple, list)):
        return ".".join(str(x) for x in ver)
    return str(ver or "?")


def find_soffice() -> str | None:
    for name in ("soffice", "soffice.exe", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for c in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if Path(c).exists():
            return c
    return None


# ------------------------------------------------------------------ 纯文本

def extract_plain(src: Path, out_md: Path, assets_dir: Path) -> dict:
    raw = src.read_bytes()
    enc = C.detect_encoding(raw)
    text = raw.decode(enc, errors="replace")
    note = [] if enc.lower().replace("_", "-") in ("utf-8", "utf-8-sig") else [f"源编码为 {enc}，已转 UTF-8"]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    body = norm_text(text)
    meta = {
        "source": C.rel(src), "source_sha1": C.sha1_file(src), "paged": False,
        "pages": 1, "encoding": enc, "tool": f"plain+{enc}",
        "title_guess": src.stem, "warnings": note, "at": now(),
    }
    C.write_text(out_md, build_meta_block(meta) + "\n\n" + body)
    return meta


# ------------------------------------------------------------------ docx

def extract_docx(src: Path, out_md: Path, assets_dir: Path, fmt: str) -> dict:
    import pypandoc

    out_md.parent.mkdir(parents=True, exist_ok=True)
    media_dir = assets_dir
    if media_dir.exists():
        shutil.rmtree(media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_out = Path(tmp) / "out.md"
        extra = ["--wrap=none", f"--extract-media={media_dir.resolve()}"]
        try:
            pypandoc.convert_file(str(src), fmt, outputfile=str(tmp_out), extra_args=extra)
            md = tmp_out.read_text(encoding="utf-8")
        except Exception as e:  # pandoc 失败时退到 python-docx 兜底
            warnings.append(f"pandoc 转换失败，改用 python-docx 兜底：{type(e).__name__}")
            md = _docx_fallback(src, assets_dir, warnings)

    md = rewrite_image_links(md, media_dir, assets_dir.name)

    # 统计
    imgs = len(re.findall(r"!\[|<img\b", md, re.I))
    tables = (len(re.findall(r"<table\b", md, re.I))
              + len(re.findall(r"^\|[\s:|-]+\|[\s:|-]*$", md, re.M))
              + len(re.findall(r"^\s*\+[-=+]+\+\s*$", md, re.M)))
    if not md.strip():
        warnings.append("转换结果为空，请确认文档内容是否嵌在文本框/图片里")
    if not assets_dir.exists() or not any(assets_dir.iterdir()):
        shutil.rmtree(assets_dir, ignore_errors=True)

    meta = {
        "source": C.rel(src), "source_sha1": C.sha1_file(src), "paged": False,
        "pages": 1, "encoding": "utf-8", "tool": f"pandoc {pypandoc.get_pandoc_version()}",
        "title_guess": src.stem, "warnings": warnings, "at": now(),
        "images": imgs, "tables": tables,
    }
    C.write_text(out_md, build_meta_block(meta) + "\n\n" + norm_text(md))
    return meta


def _docx_fallback(src: Path, assets_dir: Path, warnings: list[str]) -> str:
    """pandoc 不可用时的兜底：python-docx 逐段转 markdown。"""
    import docx  # python-docx

    doc = docx.Document(str(src))
    lines: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower()
        if style.startswith("heading"):
            m = re.search(r"(\d+)", style)
            lvl = min(int(m.group(1)), 6) if m else 2
            lines.append("#" * lvl + " " + text)
        else:
            lines.append(text)
    for ti, table in enumerate(doc.tables, 1):
        lines.append("")
        lines.append(_rows_to_html([[c.text for c in row.cells] for row in table.rows]))
    warnings.append("已使用兜底转换，表格/图片保真度低于 pandoc，建议人工抽查")
    return "\n\n".join(lines)


def extract_doc(src: Path, out_md: Path, assets_dir: Path, fmt: str) -> dict:
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("遇到 .doc 老格式，但系统里没有 LibreOffice（soffice）。"
                           "请先另存为 .docx 再放进 raw/。")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([soffice, "--headless", "--convert-to", "docx",
                        "--outdir", tmp, str(src)],
                       check=True, capture_output=True, timeout=300)
        cand = list(Path(tmp).glob("*.docx"))
        if not cand:
            raise RuntimeError("LibreOffice 转换 .doc 失败")
        tmp_src = cand[0]
        meta = extract_docx(tmp_src, out_md, assets_dir, fmt)
    meta["source"] = C.rel(src)
    meta["source_sha1"] = C.sha1_file(src)
    meta["tool"] = "libreoffice+pandoc"
    meta["warnings"] = list(meta.get("warnings") or []) + ["由 .doc 转 .docx 后提取，建议抽查排版"]
    # 重写一次元信息
    text = C.read_text(out_md)
    _, body = C.parse_extract_meta(text)
    C.write_text(out_md, build_meta_block(meta) + "\n\n" + body)
    return meta


# ------------------------------------------------------------------ PDF

def overlaps(a: tuple, b: tuple, tol: float = 2.0) -> bool:
    return not (a[2] <= b[0] + tol or b[2] <= a[0] + tol or
                a[3] <= b[1] + tol or b[3] <= a[1] + tol)


def rows_to_html(rows: list[list[str]], head: bool = True) -> str:
    """把二维表格转成 HTML。第一行作表头。"""
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = [[(c if c is not None else "") for c in r] + [""] * (width - len(r)) for r in rows]
    out = ["<table>"]
    for i, row in enumerate(norm):
        tag = "th" if (head and i == 0) else "td"
        cells = "".join(
            f"<{tag}>" + html_mod.escape(str(c).strip()).replace("\n", "<br>") + f"</{tag}>"
            for c in row)
        out.append(f"<tr>{cells}</tr>")
    out.append("</table>")
    return "\n".join(out)


def table_quality(rows: list[list]) -> tuple[bool, str]:
    """判断表格抽取是否可信。返回 (是否干净, 原因)。"""
    if not rows or len(rows) < 2:
        return False, "行数过少"
    widths = {len(r) for r in rows}
    if len(widths) > 1:
        return False, "各行单元格数不一致"
    cells = [c for r in rows for c in r]
    empty = sum(1 for c in cells if c is None or not str(c).strip())
    if cells and empty / len(cells) > 0.5:
        return False, "过半单元格为空"
    return True, ""


def extract_pdf(src: Path, out_md: Path, assets_dir: Path, table_mode: str) -> dict:
    import pymupdf

    out_md.parent.mkdir(parents=True, exist_ok=True)
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(str(src))
    warnings: list[str] = []
    pieces: list[str] = []
    n_tables = n_images = 0
    total_chars = 0

    for pno in range(doc.page_count):
        page = doc[pno]
        items: list[tuple[float, str, object]] = []

        # --- 表格 ---
        table_rects: list[tuple] = []
        try:
            found = page.find_tables()
            for tab in found.tables:
                table_rects.append(tuple(tab.bbox))
                items.append((tab.bbox[1], "table", tab))
        except Exception as e:
            warnings.append(f"P{pno + 1} 表格识别异常：{type(e).__name__}")

        # --- 图片 ---
        image_rects: list[tuple] = []
        seen: set[tuple] = set()
        try:
            for info in page.get_image_info(xrefs=True):
                bbox = tuple(info.get("bbox") or ())
                xref = info.get("xref") or 0
                if len(bbox) != 4 or not xref:
                    continue
                key = (xref, round(bbox[0]), round(bbox[1]))
                if key in seen:
                    continue
                seen.add(key)
                image_rects.append(bbox)
                items.append((bbox[1], "image", info))
        except Exception:
            pass

        # --- 文本 ---
        try:
            pdict = page.get_text("dict")
        except Exception:
            pdict = {"blocks": []}
        for block in pdict.get("blocks", []):
            if block.get("type") != 0:
                continue
            bbox = tuple(block.get("bbox") or ())
            if len(bbox) != 4:
                continue
            if any(overlaps(bbox, r) for r in table_rects):
                continue
            if any(overlaps(bbox, r) for r in image_rects):
                continue
            lines = []
            for line in block.get("lines", []):
                txt = "".join(sp.get("text", "") for sp in line.get("spans", []))
                if txt.strip():
                    lines.append(txt.rstrip())
            text = "\n".join(lines).strip()
            if text:
                items.append((bbox[1], "text", text))

        items.sort(key=lambda x: x[0])
        page_out: list[str] = []

        for _, kind, payload in items:
            if kind == "text":
                total_chars += len(str(payload))
                page_out.append(str(payload))
            elif kind == "table":
                page_out.append(_render_pdf_table(page, payload, assets_dir, pno, table_mode,
                                                  warnings))
                n_tables += 1
            else:
                ref = _save_pdf_image(doc, payload, assets_dir, pno)
                if ref:
                    n_images += 1
                    page_out.append(f"![]({ref})")

        body = "\n\n".join(p for p in page_out if p.strip())
        pieces.append(f"{PAGE_FMT.format(n=pno + 1)}\n\n{body}")

    pages = doc.page_count
    avg = total_chars / pages if pages else 0
    if avg < 10:
        warnings.append("几乎没抽到文字，疑似扫描版 PDF —— 需要先做 OCR，否则内容会缺失")
    if n_images:
        warnings.append(f"共导出 {n_images} 张图片，位置是按页面坐标插入的，建议抽查")
    doc.close()

    if not any(assets_dir.iterdir()):
        shutil.rmtree(assets_dir, ignore_errors=True)

    meta = {
        "source": C.rel(src), "source_sha1": C.sha1_file(src), "paged": True,
        "pages": pages, "encoding": "utf-8", "tool": f"pymupdf {_pymupdf_version(pymupdf)}",
        "title_guess": src.stem, "warnings": warnings, "at": now(),
        "images": n_images, "tables": n_tables, "chars_per_page": round(avg, 1),
    }
    C.write_text(out_md, build_meta_block(meta) + "\n\n" + "\n\n".join(pieces).strip() + "\n")
    return meta


def _render_pdf_table(page, tab, assets_dir: Path, pno: int, mode: str,
                      warnings: list[str]) -> str:
    """表格输出：HTML / Markdown / 图片 / 直接丢弃。auto 会按抽取质量自动切换。"""
    if mode == "none":
        return ""
    try:
        rows = tab.extract()
    except Exception as e:
        rows = []
        warnings.append(f"P{pno + 1} 表格取值失败：{type(e).__name__}")

    clean, reason = table_quality(rows)
    use_image = (mode == "image") or (mode == "auto" and not clean)

    if use_image and mode != "html":
        ref = _render_pdf_table_image(page, tab, assets_dir, pno)
        if ref:
            if reason:
                warnings.append(f"P{pno + 1} 表格结构不规整（{reason}），已整块渲染为图片")
            return f"![]({ref})"
        warnings.append(f"P{pno + 1} 表格渲染图片失败，退回 HTML 输出")
        use_image = False

    if not rows:
        return ""
    if mode == "markdown" or (mode == "auto" and clean):
        return rows_to_html(rows, head=True) if not _is_simple(rows) else _rows_to_md(rows)
    return rows_to_html(rows, head=True)


def _is_simple(rows: list[list]) -> bool:
    """单行单元格内无换行、无空列时可用 Markdown 表格。"""
    for r in rows:
        for c in r:
            if c is not None and "\n" in str(c):
                return False
    return True


def _rows_to_md(rows: list[list]) -> str:
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = [[("" if c is None else str(c).replace("\n", " ").replace("|", "\\|").strip())
             for c in r] + [""] * (width - len(r)) for r in rows]
    head = "| " + " | ".join(norm[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join([head, sep] + body)


def _render_pdf_table_image(page, tab, assets_dir: Path, pno: int) -> str | None:
    """把表格区域整块渲染成 PNG，返回相对路径（不含 ![]() 包裹）。"""
    try:
        import pymupdf
        rect = pymupdf.Rect(tab.bbox)
        pix = page.get_pixmap(clip=rect, dpi=200)
        name = f"p{pno + 1}-table.png"
        pix.save(str(assets_dir / name))
        return f"{assets_dir.name}/{name}"
    except Exception:
        return None


def _save_pdf_image(doc, info: dict, assets_dir: Path, pno: int) -> str | None:
    """导出 PDF 内嵌图片，返回相对路径（不含 ![]() 包裹）。"""
    try:
        xref = info.get("xref")
        if not xref:
            return None
        raw = doc.extract_image(xref)
        blob, ext = raw.get("image"), raw.get("ext") or "png"
        if not blob:
            return None
        ext = "jpg" if ext in ("jpeg", "jp2") else ext
        name = f"p{pno + 1}-img{xref}.{ext}"
        (assets_dir / name).write_bytes(blob)
        return f"{assets_dir.name}/{name}"
    except Exception:
        return None


# ------------------------------------------------------------------ 主流程

def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


HANDLERS = {".txt": "plain", ".md": "plain", ".docx": "docx", ".doc": "doc",
            ".pdf": "pdf"}


def main() -> None:
    ap = argparse.ArgumentParser(description="raw/ → work/extract/ 提取器")
    ap.add_argument("--raw", default=str(C.RAW_DIR))
    ap.add_argument("--out", default=str(C.EXTRACT_DIR))
    ap.add_argument("--force", action="store_true", help="忽略哈希，全部重跑")
    ap.add_argument("--only", default="", help="只处理路径包含该字符串的文件")
    ap.add_argument("--docx-format", default="gfm", choices=["gfm", "html", "commonmark"],
                    help="docx 转换目标格式，复杂表格建议 html")
    ap.add_argument("--pdf-table", default="auto", choices=["auto", "html", "markdown", "image", "none"],
                    help="PDF 表格处理方式；auto = 结构干净转 HTML，否则整块渲染成图片")
    args = ap.parse_args()

    C.ensure_dirs()
    raw_dir = Path(args.raw).resolve()
    out_dir = Path(args.out).resolve()
    if not raw_dir.exists():
        C.die(f"找不到原始目录：{raw_dir}")

    manifest = C.manifest_index()
    files = [p for p in sorted(raw_dir.rglob("*"))
             if p.is_file() and p.suffix.lower() in C.SOURCE_EXT]
    if args.only:
        files = [p for p in files if args.only in str(p)]

    print(f"扫描 {raw_dir}  →  发现 {len(files)} 个可处理文件")
    report: list[dict] = []
    done = skipped = failed = 0

    for src in files:
        key = C.rel(src)
        rel_inside = src.relative_to(raw_dir)
        out_md = out_dir / rel_inside.with_suffix(".md")
        assets_dir = out_dir / (str(rel_inside.with_suffix("")) + ".assets")

        rec = manifest.get(key) or {}
        src_sha = C.sha1_file(src)
        if not args.force and rec.get("source_sha1") == src_sha and out_md.exists():
            skipped += 1
            continue

        handler = HANDLERS.get(src.suffix.lower())
        print(f"  · {rel_inside}  [{handler}]")
        try:
            if handler == "plain":
                meta = extract_plain(src, out_md, assets_dir)
            elif handler == "docx":
                meta = extract_docx(src, out_md, assets_dir, args.docx_format)
            elif handler == "doc":
                meta = extract_doc(src, out_md, assets_dir, args.docx_format)
            elif handler == "pdf":
                meta = extract_pdf(src, out_md, assets_dir, args.pdf_table)
            else:
                raise RuntimeError(f"不支持的类型 {src.suffix}")
        except Exception as e:
            failed += 1
            print(f"      ! 失败：{e}")
            report.append({"source": key, "status": "failed", "error": str(e)})
            rec.update({"key": key, "stage": "extract_failed", "error": str(e), "updated": now()})
            C.upsert_manifest(rec)
            continue

        meta["key"] = key
        meta.pop("source", None)
        entry = {**rec, **meta, "stage": "extracted", "extract": C.rel(out_md),
                 "extract_sha1": C.sha1_file(out_md), "updated": now()}
        entry.setdefault("pages_done", [])
        entry.setdefault("packs", [])
        entry.setdefault("items", [])
        C.upsert_manifest(entry)
        manifest[key] = entry

        chars = len(C.read_text(out_md))
        warn = entry.get("warnings") or []
        print(f"      → {C.rel(out_md)}  ({chars} 字符"
              + (f"，{entry.get('images')} 图 / {entry.get('tables')} 表" if entry.get("images") or entry.get("tables") else "")
              + ")")
        for w in warn:
            print(f"      ⚠ {w}")
        report.append({"source": key, "status": "ok", "output": C.rel(out_md),
                       "chars": chars, "pages": entry.get("pages"),
                       "images": entry.get("images"), "tables": entry.get("tables"),
                       "warnings": warn})
        done += 1

    rpt = Path(args.out).resolve().parent / "reports" / "extract-report.json"
    rpt.parent.mkdir(parents=True, exist_ok=True)
    rpt.write_text(json.dumps({
        "at": now(), "raw": str(raw_dir), "out": str(out_dir),
        "total": len(files), "ok": done, "skipped": skipped, "failed": failed,
        "files": report,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    C.print_report("提取完成", [
        ("新提取", done), ("跳过（未改动）", skipped), ("失败", failed),
        ("产物目录", C.rel(out_dir)), ("报告", C.rel(rpt)),
    ])
    if failed:
        print("有文件提取失败，详见报告与上面的错误信息。\n")


if __name__ == "__main__":
    main()
