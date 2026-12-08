#!/usr/bin/env python3
"""Conversor genérico de apostilas PDF para Markdown modular via pdftohtml -xml.

Extrai estrutura textual (títulos, listas, negrito/itálico), remove cabeçalhos/rodapés
repetidos, desduplica ícones compartilhados, otimiza imagens com Pillow e gera arquivos
Markdown modulares prontos para leitura humana e indexação por agentes de IA.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

import lxml.etree as ET
from PIL import Image


PRIMARY_HEADING_COLORS = {"#4a0082", "#5d1285"}
SUB_HEADING_COLORS = {"#7900cc", "#4a0082", "#5d1285"}


@dataclass
class ConversionConfig:
    """Configuração resolvida para execução do pipeline de conversão."""

    source_title: str
    readme_title: str
    readme_description: str
    slug: str
    start_page: int
    header_banner_hashes: set[str]
    modules: list[dict[str, str]]
    auto_banner_ratio: float = 0.40


def clean_spaces(text: str) -> str:
    """Remove caracteres invisíveis e colapsa espaços múltiplos."""
    text = text.replace("\u200b", "").replace("\xa0", " ")
    return re.sub(r" {2,}", " ", text)


def normalize_bold(text: str) -> str:
    """Normaliza marcadores de negrito adjacentes após mesclagem de spans."""
    text = re.sub(r"\*{3,}", "**", text)
    text = re.sub(r"\*\*\s+\*\*", " ", text)
    return clean_spaces(text).strip()


def render_text_node(el: ET._Element) -> str:
    """Converte um nó <text> preservando formatação <b> e <i> em Markdown."""
    parts: list[str] = []
    if el.text:
        parts.append(el.text)
    for child in el:
        inner = clean_spaces("".join(child.itertext())).strip()
        if inner:
            if child.tag == "b":
                parts.append(f"**{inner}**")
            elif child.tag == "i":
                parts.append(f"*{inner}*")
            else:
                parts.append(inner)
        if child.tail:
            parts.append(child.tail)
    return normalize_bold("".join(parts))


def slugify(text: str, max_len: int = 42) -> str:
    """Gera identificador ASCII seguro para nomes de arquivos e diretórios."""
    s = text.lower()
    for chars, target in [
        ("áàãâä", "a"),
        ("éèêë", "e"),
        ("íìîï", "i"),
        ("óòõôö", "o"),
        ("úùûü", "u"),
        ("ç", "c"),
    ]:
        for ch in chars:
            s = s.replace(ch, target)
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s[:max_len].strip("_") or "imagem"


def github_anchor(heading: str) -> str:
    """Calcula âncora compatível com renderização Markdown no GitHub."""
    s = heading.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE)
    return re.sub(r"\s+", "-", s)


def optimize_copy_image(src: Path, dst: Path) -> tuple[int, int]:
    """Copia e otimiza PNG/JPG mantendo nitidez sem aumentar o tamanho original."""
    ext = src.suffix.lower()
    orig_size = src.stat().st_size
    try:
        with Image.open(src) as im:
            if ext == ".png":
                im.save(dst, format="PNG", optimize=True)
            elif ext in (".jpg", ".jpeg"):
                if im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                im.save(dst, format="JPEG", quality=85, optimize=True)
            else:
                shutil.copy2(src, dst)
    except Exception:
        shutil.copy2(src, dst)

    if dst.exists() and dst.stat().st_size > orig_size:
        shutil.copy2(src, dst)
    return orig_size, dst.stat().st_size


def extract_pdf_to_xml(pdf_path: Path, work_dir: Path) -> Path:
    """Executa pdftohtml -xml no PDF informado e retorna o caminho do XML gerado."""
    pdftohtml_bin = shutil.which("pdftohtml")
    if not pdftohtml_bin:
        raise RuntimeError(
            "Binário 'pdftohtml' não encontrado no PATH. Instale o pacote 'poppler-utils'."
        )

    xml_out = work_dir / "documento.xml"
    cmd = [pdftohtml_bin, "-xml", "-enc", "UTF-8", str(pdf_path), str(xml_out)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not xml_out.is_file():
        raise RuntimeError(
            f"Falha ao executar pdftohtml (código {result.returncode}): {result.stderr.strip()}"
        )
    return xml_out


def _detect_auto_modules(raw_pages: list[list[dict[str, Any]]]) -> list[dict[str, str]]:
    """Detecta capítulos numerados automaticamente quando nenhum preset é fornecido."""
    modules: list[dict[str, str]] = []
    seen_markers: set[str] = set()
    for page_items in raw_pages:
        for item in page_items:
            if item["kind"] != "text":
                continue
            plain = item["text"].replace("**", "").replace("*", "").strip()
            match = re.match(r"^(\d+)\.0\s+(.+)$", plain)
            if item["size"] >= 19 and match and plain not in seen_markers:
                seen_markers.add(plain)
                mod_num = int(match.group(1))
                mod_id = f"{mod_num:02d}"
                modules.append({
                    "id": mod_id,
                    "slug": f"{mod_id}_{slugify(match.group(2), 32)}",
                    "title": f"Módulo {plain}",
                    "start_marker": plain,
                    "keywords": match.group(2),
                })

    if not modules:
        return [{
            "id": "00",
            "slug": "00_documento_completo",
            "title": "Documento Completo",
            "start_marker": "",
            "keywords": "Documentação completa convertida",
        }]
    return modules


def parse_xml_elements(
    xml_path: Path, config: ConversionConfig
) -> tuple[list[dict[str, str]], list[list[dict[str, Any]]], Counter]:
    """Lê páginas XML a partir de start_page, filtra banners repetidos e segmenta módulos."""
    img_dir = xml_path.parent
    tree = ET.parse(str(xml_path))
    root = tree.getroot()

    fontspecs: dict[str, dict[str, Any]] = {}
    pages_xml = root.findall("page")
    for page in pages_xml:
        for fs in page.findall("fontspec"):
            fontspecs[fs.attrib["id"]] = {
                "size": int(fs.attrib.get("size", 14)),
                "color": fs.attrib.get("color", "#000000").lower(),
            }

    raw_pages: list[list[dict[str, Any]]] = []
    img_hash_counts: Counter = Counter()
    wide_image_pages: dict[str, set[int]] = {}

    for page in pages_xml:
        pnum = int(page.attrib["number"])
        if pnum < config.start_page:
            continue
        page_items: list[dict[str, Any]] = []
        for el in page:
            if el.tag not in ("text", "image"):
                continue
            top = int(el.attrib["top"])
            left = int(el.attrib["left"])
            if el.tag == "image":
                src = os.path.basename(el.attrib["src"])
                w = int(el.attrib.get("width", 0))
                h = int(el.attrib.get("height", 0))
                fpath = img_dir / src
                if not fpath.is_file() or top < 0:
                    continue
                hsh = hashlib.md5(fpath.read_bytes()).hexdigest()
                if hsh in config.header_banner_hashes:
                    continue
                img_hash_counts[hsh] += 1
                if w >= 250:
                    wide_image_pages.setdefault(hsh, set()).add(pnum)
                page_items.append({
                    "kind": "image",
                    "page": pnum,
                    "top": top,
                    "left": left,
                    "w": w,
                    "h": h,
                    "src": fpath,
                    "hash": hsh,
                })
            else:
                txt = render_text_node(el)
                if not txt:
                    continue
                if top > 1130 and re.fullmatch(r"\*{0,2}\d{1,3}\*{0,2}", txt):
                    continue
                fid = el.attrib.get("font", "")
                fs = fontspecs.get(fid, {"size": 17, "color": "#000000"})
                page_items.append({
                    "kind": "text",
                    "page": pnum,
                    "top": top,
                    "left": left,
                    "size": fs["size"],
                    "color": fs["color"],
                    "text": txt,
                })
        page_items.sort(key=lambda x: (x["top"], x["left"]))
        raw_pages.append(page_items)

    # Descarta banners largos repetidos em grande fração das páginas (quando sem preset explícito)
    total_pages = max(1, len(raw_pages))
    auto_banners = {
        hsh
        for hsh, pset in wide_image_pages.items()
        if total_pages >= 5 and len(pset) / total_pages >= config.auto_banner_ratio
    }
    if auto_banners:
        for idx, page_items in enumerate(raw_pages):
            raw_pages[idx] = [
                it for it in page_items if not (it["kind"] == "image" and it["hash"] in auto_banners)
            ]

    modules = config.modules or _detect_auto_modules(raw_pages)
    marker_to_mod_idx = {
        m["start_marker"]: idx for idx, m in enumerate(modules) if m.get("start_marker")
    }
    mod_elements: list[list[dict[str, Any]]] = [[] for _ in modules]
    current_mod_idx = 0

    for page_items in raw_pages:
        for item in page_items:
            if item["kind"] == "text" and marker_to_mod_idx:
                plain = item["text"].replace("**", "").strip()
                matched_mod = None
                if item["size"] >= 19 or (item["page"] == config.start_page and plain.startswith("A Total IP")):
                    for marker, midx in marker_to_mod_idx.items():
                        if plain.startswith(marker):
                            matched_mod = midx
                            break
                if matched_mod is not None:
                    current_mod_idx = matched_mod
            mod_elements[current_mod_idx].append(item)

    return modules, mod_elements, img_hash_counts


def merge_same_line(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agrupa nós de texto na mesma linha visual mantendo ordenação horizontal."""
    merged: list[dict[str, Any]] = []
    i = 0
    while i < len(elements):
        cur = elements[i]
        if cur["kind"] == "text":
            line_parts = [cur]
            j = i + 1
            while (
                j < len(elements)
                and elements[j]["kind"] == "text"
                and elements[j]["page"] == cur["page"]
                and abs(elements[j]["top"] - cur["top"]) <= 6
                and abs(elements[j]["size"] - cur["size"]) <= 1
            ):
                line_parts.append(elements[j])
                j += 1
            line_parts.sort(key=lambda x: x["left"])
            combined_text = normalize_bold(" ".join(p["text"] for p in line_parts))
            cur_merged = dict(cur)
            cur_merged["text"] = combined_text
            merged.append(cur_merged)
            i = j
        else:
            merged.append(cur)
            i += 1
    return merged


def is_redundant_section_button(
    img_item: dict[str, Any], recent_heading_page: int, recent_heading_age: int
) -> bool:
    """Identifica capturas pequenas de botão repetindo o título logo abaixo do heading."""
    if recent_heading_age > 1 or img_item["page"] != recent_heading_page:
        return False
    is_small_icon = (img_item["w"] <= 48) or (img_item["w"] * img_item["h"] < 2500)
    if is_small_icon:
        return False
    return img_item["w"] <= 230 and img_item["h"] <= 65


def build_module(
    mod: dict[str, str],
    raw_elements: list[dict[str, Any]],
    doc_dir: Path,
    asset_base: Path,
    common_asset_dir: Path,
    asset_rel_prefix: str,
    source_title: str,
    common_hashes: dict[str, str],
    stats: dict[str, int],
) -> dict[str, Any]:
    """Constrói o Markdown e os assets otimizados de um módulo."""
    merged = merge_same_line(raw_elements)
    mod_asset_dir = asset_base / mod["slug"]
    mod_asset_dir.mkdir(parents=True, exist_ok=True)
    out_md = doc_dir / f"{mod['slug']}.md"

    pages = [el["page"] for el in merged]
    page_range = f"{min(pages)}–{max(pages)}" if pages else "-"

    body_lines: list[str] = []
    sub_headings: list[tuple[int, str]] = []
    para_buf: list[str] = []
    hash_to_rel: dict[str, str] = {}
    fig_counter = 0
    current_section_title = mod["title"]
    heading_age = 99
    heading_page = -1

    def flush_para() -> None:
        if para_buf:
            text = normalize_bold(" ".join(para_buf))
            if text:
                text = re.sub(r"\s+(?=\*\*[A-ZÀ-Ú][^:*]{2,45}:\*\*)", "\n\n", text)
                body_lines.append(text)
                body_lines.append("")
            para_buf.clear()

    idx = 0
    while idx < len(merged):
        item = merged[idx]
        if item["kind"] == "text":
            txt = item["text"]
            plain = txt.replace("**", "").replace("*", "").strip()

            if item["size"] >= 23 and item["color"] in PRIMARY_HEADING_COLORS:
                flush_para()
                current_section_title = plain
                heading_age = 0
                heading_page = item["page"]
                if not (mod.get("start_marker") and plain.startswith(mod["start_marker"])):
                    body_lines.extend([f"## {plain}", ""])
                    sub_headings.append((2, plain))
                idx += 1
                continue

            if item["size"] >= 19 and item["color"] in SUB_HEADING_COLORS:
                flush_para()
                current_section_title = plain
                heading_age = 0
                heading_page = item["page"]
                body_lines.extend([f"### {plain}", ""])
                sub_headings.append((3, plain))
                idx += 1
                continue

            if item["size"] == 18 and plain:
                flush_para()
                heading_age = 0
                heading_page = item["page"]
                body_lines.extend([f"#### {plain}", ""])
                idx += 1
                continue

            heading_age += 1

            if plain.startswith("●"):
                flush_para()
                clean_bullet = re.sub(r"^●\s*", "", plain).strip()
                body_lines.append(f"- **{clean_bullet}**" if txt.startswith("**") else f"- {clean_bullet}")
                idx += 1
                continue

            if plain.startswith("✓"):
                flush_para()
                clean_check = re.sub(r"^✓\s*", "", plain).strip()
                body_lines.extend([f"- ✓ {clean_check}", ""])
                idx += 1
                continue

            if re.match(r"^(?:\d+\.\s*)?\*\*[^*]{2,55}:\*\*", txt):
                flush_para()
                para_buf.append(txt)
                idx += 1
                continue

            if body_lines and body_lines[-1].startswith("- ") and not para_buf:
                if item["left"] >= 125:
                    prev = body_lines[-1]
                    if prev.endswith("**") and prev.startswith("- **"):
                        body_lines[-1] = prev[:-2] + " " + plain + "**"
                    else:
                        body_lines[-1] = prev + " " + txt
                    idx += 1
                    continue
                body_lines.append("")

            para_buf.append(txt)
            if plain.endswith(":"):
                flush_para()
            idx += 1
        else:
            if is_redundant_section_button(item, heading_page, heading_age):
                stats["skipped_title_buttons"] += 1
                idx += 1
                continue

            is_icon = (item["w"] <= 48) or (item["w"] * item["h"] < 2500)
            if is_icon:
                hsh = item["hash"]
                if hsh not in common_hashes:
                    stats["common_icons"] += 1
                    ext = item["src"].suffix
                    fname = f"ico_{stats['common_icons']:03d}{ext}"
                    dst = common_asset_dir / fname
                    o_sz, n_sz = optimize_copy_image(item["src"], dst)
                    stats["orig_bytes"] += o_sz
                    stats["opt_bytes"] += n_sz
                    common_hashes[hsh] = f"{asset_rel_prefix}/comum/{fname}"
                rel = common_hashes[hsh]
                flush_para()
                if (
                    idx + 1 < len(merged)
                    and merged[idx + 1]["kind"] == "text"
                    and merged[idx + 1]["page"] == item["page"]
                ):
                    next_txt = merged[idx + 1]["text"]
                    next_plain = next_txt.replace("**", "").strip()
                    if not next_plain.startswith("●") and merged[idx + 1]["size"] < 18:
                        body_lines.extend([f"![Ícone]({rel}) {next_txt}", ""])
                        idx += 2
                        continue
                body_lines.extend([f"![Ícone]({rel})", ""])
                idx += 1
                continue

            flush_para()
            caption = None
            if (
                idx + 1 < len(merged)
                and merged[idx + 1]["kind"] == "text"
                and merged[idx + 1]["page"] == item["page"]
                and merged[idx + 1]["size"] <= 15
                and merged[idx + 1]["top"] >= item["top"]
            ):
                caption = merged[idx + 1]["text"].replace("**", "").strip()
                idx += 1

            fig_counter += 1
            hsh = item["hash"]
            if hsh in common_hashes:
                rel = common_hashes[hsh]
            elif hsh in hash_to_rel:
                rel = hash_to_rel[hsh]
            else:
                ext = item["src"].suffix
                cap_slug = slugify(caption or current_section_title, 40)
                fname = f"fig_{mod['id']}_{fig_counter:03d}_{cap_slug}{ext}"
                dst = mod_asset_dir / fname
                o_sz, n_sz = optimize_copy_image(item["src"], dst)
                stats["orig_bytes"] += o_sz
                stats["opt_bytes"] += n_sz
                stats["module_figs"] += 1
                rel = f"{asset_rel_prefix}/{mod['slug']}/{fname}"
                hash_to_rel[hsh] = rel

            fig_label = f"Fig. {int(mod['id'])}.{fig_counter:02d}"
            alt_txt = (
                f"{fig_label} — {caption}"
                if caption
                else f"{fig_label} — {current_section_title} (pág. {item['page']})"
            )
            body_lines.extend([f"> **{alt_txt}**  ", f"> ![{alt_txt}]({rel})", ""])
            heading_age += 1
            idx += 1

    flush_para()

    header = [
        f"# {mod['title']}",
        "",
        f"> **Fonte oficial:** *{source_title}* (páginas {page_range})  ",
        f"> **Escopo / Palavras-chave:** {mod['keywords']}  ",
        f"> **Referências visuais:** {fig_counter} figura(s) numerada(s) vinculadas às respectivas telas.",
        "",
    ]
    if sub_headings:
        header.append("## Índice de Seções")
        for lvl, sh in sub_headings:
            indent = "  " if lvl == 3 else ""
            header.append(f"{indent}- [{sh}](#{github_anchor(sh)})")
        header.append("")
    header.extend(["---", ""])

    final_lines: list[str] = []
    prev_blank = False
    for ln in header + body_lines:
        is_blank = ln.strip() == ""
        if is_blank and prev_blank:
            continue
        final_lines.append(ln)
        prev_blank = is_blank

    out_md.write_text("\n".join(final_lines).strip() + "\n", encoding="utf-8")
    return {
        "id": mod["id"],
        "slug": mod["slug"],
        "title": mod["title"],
        "pages": page_range,
        "lines": len(final_lines),
        "figures": fig_counter,
        "keywords": mod["keywords"],
    }


def write_index_readme(
    doc_dir: Path,
    asset_rel_prefix: str,
    config: ConversionConfig,
    summaries: list[dict[str, Any]],
    stats: dict[str, int],
) -> Path:
    """Escreve o README.md índice navegável dentro da pasta de saída dos módulos."""
    lines = [
        f"# {config.readme_title}",
        "",
        config.readme_description,
        "",
        "---",
        "",
        "## Índice de Módulos",
        "",
        "| Módulo | Arquivo Markdown | Páginas | Figuras | Principais Tópicos |",
        "| :---: | :--- | :---: | :---: | :--- |",
    ]
    for s in summaries:
        lines.append(
            f"| **{s['id']}** | [{s['title']}](./{s['slug']}.md) | {s['pages']} | {s['figures']} | {s['keywords']} |"
        )

    orig_mb = stats["orig_bytes"] / (1024 * 1024)
    opt_mb = stats["opt_bytes"] / (1024 * 1024)
    lines.extend([
        "",
        "---",
        "",
        "## Estatísticas da Conversão",
        f"- **Módulos gerados:** `{len(summaries)}` arquivos Markdown",
        f"- **Figuras principais preservadas:** `{stats['module_figs']}` imagens únicas por módulo",
        f"- **Ícones compartilhados desduplicados:** `{stats['common_icons']}` arquivos em `{asset_rel_prefix}/comum/`",
        f"- **Capturas redundantes de botões removidas:** `{stats['skipped_title_buttons']}`",
        f"- **Tamanho total das imagens:** `{orig_mb:.2f} MB` → **`{opt_mb:.2f} MB`** após otimização",
        "",
    ])
    readme_path = doc_dir / "README.md"
    readme_path.write_text("\n".join(lines), encoding="utf-8")
    return readme_path


def run_conversion(
    xml_path: Path, out_dir: Path, config: ConversionConfig
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Executa o pipeline completo a partir de um arquivo XML gerado pelo pdftohtml."""
    doc_dir = out_dir / "docs" / config.slug
    asset_base = out_dir / "assets" / config.slug
    common_asset_dir = asset_base / "comum"
    asset_rel_prefix = f"../../assets/{config.slug}"

    if doc_dir.exists():
        shutil.rmtree(doc_dir)
    if asset_base.exists():
        shutil.rmtree(asset_base)
    doc_dir.mkdir(parents=True, exist_ok=True)
    common_asset_dir.mkdir(parents=True, exist_ok=True)

    modules, mod_elements, _ = parse_xml_elements(xml_path, config)
    common_hashes: dict[str, str] = {}
    stats = {
        "common_icons": 0,
        "module_figs": 0,
        "skipped_title_buttons": 0,
        "orig_bytes": 0,
        "opt_bytes": 0,
    }

    summaries: list[dict[str, Any]] = []
    for mod, elems in zip(modules, mod_elements):
        summary = build_module(
            mod=mod,
            raw_elements=elems,
            doc_dir=doc_dir,
            asset_base=asset_base,
            common_asset_dir=common_asset_dir,
            asset_rel_prefix=asset_rel_prefix,
            source_title=config.source_title,
            common_hashes=common_hashes,
            stats=stats,
        )
        summaries.append(summary)

    write_index_readme(doc_dir, asset_rel_prefix, config, summaries, stats)
    return summaries, stats


def load_config(args: argparse.Namespace) -> ConversionConfig:
    """Constrói ConversionConfig combinando preset JSON opcional e flags de CLI."""
    preset: dict[str, Any] = {}
    if args.config:
        preset = json.loads(Path(args.config).read_text(encoding="utf-8"))

    inferred_name = Path(args.pdf).stem if args.pdf else Path(args.xml).stem
    slug = args.slug or preset.get("slug") or slugify(inferred_name, 36)
    source_title = args.source_title or preset.get("source_title") or inferred_name
    readme_title = preset.get("readme_title") or f"Documentação — {source_title}"
    readme_description = preset.get("readme_description") or (
        "Documentação operacional convertida via `pdftohtml -xml`, dividida por módulos "
        "com índice navegável e imagens otimizadas."
    )
    start_page = args.start_page if args.start_page is not None else int(preset.get("start_page", 1))
    banner_hashes = set(preset.get("header_banner_hashes", []))
    modules = list(preset.get("modules", []))

    return ConversionConfig(
        source_title=source_title,
        readme_title=readme_title,
        readme_description=readme_description,
        slug=slug,
        start_page=start_page,
        header_banner_hashes=banner_hashes,
        modules=modules,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Define a interface CLI do conversor."""
    parser = argparse.ArgumentParser(
        description="Converte apostilas PDF em Markdown modular com referências de imagens otimizadas."
    )
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument("--pdf", help="Caminho do arquivo PDF de entrada.")
    source_group.add_argument("--xml", help="Caminho de um XML já extraído com 'pdftohtml -xml'.")
    parser.add_argument(
        "--out-dir",
        default="./output",
        help="Diretório base de saída (padrão: ./output).",
    )
    parser.add_argument(
        "--config",
        help="Arquivo JSON opcional com módulos, página inicial e hashes de banner.",
    )
    parser.add_argument("--slug", help="Subdiretório de saída (padrão: derivado do nome ou preset).")
    parser.add_argument("--source-title", help="Nome exibido no cabeçalho de fonte oficial.")
    parser.add_argument("--start-page", type=int, help="Página inicial para extração (ignora capa/sumário).")
    return parser


def main() -> int:
    """Ponto de entrada CLI."""
    parser = build_arg_parser()
    args = parser.parse_args()
    config = load_config(args)
    out_dir = Path(args.out_dir).resolve()

    if args.pdf:
        pdf_path = Path(args.pdf).resolve()
        if not pdf_path.is_file():
            raise FileNotFoundError(f"PDF não encontrado: {pdf_path}")
        with tempfile.TemporaryDirectory(prefix="conversor_apostila_") as tmp_dir:
            xml_path = extract_pdf_to_xml(pdf_path, Path(tmp_dir))
            summaries, stats = run_conversion(xml_path, out_dir, config)
    else:
        xml_path = Path(args.xml).resolve()
        if not xml_path.is_file():
            raise FileNotFoundError(f"XML não encontrado: {xml_path}")
        summaries, stats = run_conversion(xml_path, out_dir, config)

    for s in summaries:
        print(
            f"[{s['id']}] {s['slug']}.md | págs={s['pages']} | linhas={s['lines']} | figs={s['figures']}"
        )
    print(f"\nSaída gerada em: {out_dir / 'docs' / config.slug}")
    print("Resumo:", stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
