"""Testes unitários e de integração leve do conversor de apostilas PDF → Markdown."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import sys

from PIL import Image
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import conversor_apostila as conv


IMG_LINK_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")


def _make_png(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> str:
    img = Image.new("RGB", size, color=color)
    img.save(path, format="PNG")
    return hashlib.md5(path.read_bytes()).hexdigest()


def test_helpers_slugify_and_normalize() -> None:
    """Valida normalização de texto e geração de slugs/âncoras."""
    assert conv.slugify("9.37 Córtex / Agentes de Voz!") == "9_37_cortex_agentes_de_voz"
    assert conv.github_anchor("3.10 Nível de Serviço") == "310-nível-de-serviço"
    assert conv.normalize_bold("**Olá**  **mundo**\u200b") == "**Olá mundo**"


def test_run_conversion_auto_modules_banner_filter_and_icon_dedup(tmp_path: Path) -> None:
    """Testa conversão completa com XML sintético, detecção automática e links válidos."""
    work_dir = tmp_path / "xml_src"
    out_dir = tmp_path / "out"
    work_dir.mkdir()

    # Banner repetido em 5 de 5 páginas (>= 40%): deve ser removido automaticamente
    _make_png(work_dir / "banner.png", (750, 80), (20, 20, 20))
    # Ícone pequeno compartilhado em 2 páginas: deve ir para comum/ e não duplicar
    _make_png(work_dir / "icon.png", (32, 32), (0, 128, 255))
    # Telas principais de módulos
    _make_png(work_dir / "fig_m1.png", (640, 360), (200, 100, 50))
    _make_png(work_dir / "fig_m2.png", (640, 360), (50, 180, 100))

    pages_xml = []
    for p in range(1, 6):
        extra = ""
        if p == 1:
            extra = (
                '<text top="120" left="80" width="200" height="24" font="1"><b>1.0 Introdução</b></text>'
                '<text top="160" left="80" width="200" height="16" font="3">Texto inicial da apostila.</text>'
                '<image top="200" left="80" width="32" height="32" src="icon.png"/>'
                '<text top="205" left="120" width="120" height="16" font="3"><b>Abrir Menu</b></text>'
                '<image top="260" left="80" width="640" height="360" src="fig_m1.png"/>'
                '<text top="630" left="100" width="200" height="14" font="4">Tela Principal</text>'
            )
        elif p == 3:
            extra = (
                '<text top="120" left="80" width="220" height="24" font="1"><b>2.0 Administração</b></text>'
                '<text top="160" left="80" width="200" height="16" font="2">### Subseção Config</text>'
                '<image top="200" left="80" width="32" height="32" src="icon.png"/>'
                '<image top="260" left="80" width="640" height="360" src="fig_m2.png"/>'
                '<text top="630" left="100" width="200" height="14" font="4">Configurações Gerais</text>'
            )
        pages_xml.append(
            f'<page number="{p}" position="absolute" top="0" left="0" height="1200" width="900">'
            '<fontspec id="1" size="24" family="Sans" color="#4a0082"/>'
            '<fontspec id="2" size="20" family="Sans" color="#7900cc"/>'
            '<fontspec id="3" size="16" family="Sans" color="#000000"/>'
            '<fontspec id="4" size="14" family="Sans" color="#444444"/>'
            '<image top="10" left="50" width="750" height="80" src="banner.png"/>'
            f"{extra}"
            '<text top="1150" left="450" width="20" height="14" font="4">99</text>'
            "</page>"
        )

    xml_file = work_dir / "documento.xml"
    xml_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><pdf2xml>' + "".join(pages_xml) + "</pdf2xml>",
        encoding="utf-8",
    )

    config = conv.ConversionConfig(
        source_title="Apostila Teste",
        readme_title="Índice Teste",
        readme_description="Descrição teste.",
        slug="apostila_teste",
        start_page=1,
        header_banner_hashes=set(),
        modules=[],
    )

    summaries, stats = conv.run_conversion(xml_file, out_dir, config)
    assert len(summaries) == 2
    assert stats["common_icons"] == 1
    assert stats["module_figs"] == 2

    docs_root = out_dir / "docs" / "apostila_teste"
    assets_root = out_dir / "assets" / "apostila_teste"
    assert (docs_root / "README.md").is_file()

    # Confirma remoção do banner repetido
    all_assets = list(assets_root.rglob("*.png"))
    assert len(all_assets) == 3  # 1 ícone comum + 2 figuras

    # Valida que todos os links de imagem nos MDs apontam para arquivos existentes
    for md_path in docs_root.glob("*.md"):
        if md_path.name == "README.md":
            continue
        content = md_path.read_text(encoding="utf-8")
        for rel in IMG_LINK_RE.findall(content):
            assert (md_path.parent / rel).resolve().is_file()


def test_load_preset_totalip_and_cli_help(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida carregamento do preset Total IP 6.52.0 e interface CLI."""
    preset_path = PROJECT_ROOT / "presets" / "totalip_6_52.json"
    parser = conv.build_arg_parser()
    args = parser.parse_args(["--pdf", "exemplo.pdf", "--config", str(preset_path)])
    cfg = conv.load_config(args)

    assert cfg.slug == "apostila_6_52"
    assert cfg.start_page == 6
    assert len(cfg.modules) == 11
    assert "e6125c18e0ec765a1db16c235fa06d31" in cfg.header_banner_hashes

    monkeypatch.setattr(sys, "argv", ["conversor_apostila.py", "--help"])
    with pytest.raises(SystemExit) as exc:
        conv.main()
    assert exc.value.code == 0
