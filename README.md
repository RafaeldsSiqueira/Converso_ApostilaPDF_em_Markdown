# Conversor de Apostila PDF em Markdown (v2 — `pdftohtml -xml`)

Pipeline leve e determinístico para converter apostilas e manuais técnicos em **Markdown modular** com **referências visuais numeradas**, remoção automática de cabeçalhos repetidos e desduplicação/otimização de ícones e capturas de tela.

> **Evolução em relação à v1 (Docling + Flask):** substitui a stack pesada (PyTorch/Docling/CUDA) por extração estrutural direta via `pdftohtml -xml` (`poppler-utils`) + `lxml` + `Pillow`, processando apostilas de centenas de páginas em ~1 minuto com uso mínimo de RAM e CPU.

---

## Principais Recursos

- **Conversão direta de `.pdf` ou `.xml`:** executa `pdftohtml -xml` automaticamente em diretório temporário ao usar `--pdf`.
- **Modularização automática ou por preset:** detecta capítulos (`1.0 ...`, `2.0 ...`) automaticamente ou segue um arquivo JSON em `presets/` (como [presets/totalip_6_52.json](./presets/totalip_6_52.json)).
- **Limpeza de ruído visual:** remove cabeçalhos/banners repetidos entre páginas e numeração solta de rodapé.
- **Desduplicação de ícones compartilhados:** ícones pequenos repetidos na interface são salvos uma única vez por hash MD5 em `assets/<slug>/comum/ico_XXX.png`.
- **Otimização de imagens (`Pillow`):** comprime PNGs (lossless) e JPEGs mantendo nitidez sem aumentar o tamanho original.
- **Índice navegável automático:** gera `README.md` com tabela de módulos, páginas, contagem de figuras e links relativos válidos no GitHub/VS Code.

---

## Pré-requisitos

1. **Linux / macOS / WSL2** com Python `>= 3.10`.
2. **`poppler-utils`** instalado no sistema (fornece o comando `pdftohtml`).

```bash
# Ubuntu / Debian
sudo apt-get update && sudo apt-get install -y poppler-utils python3-venv

# Rocky Linux / RHEL / CentOS / Fedora
sudo dnf install -y poppler-utils python3
```

---

## Instalação Rápida

```bash
git clone git@github.com:RafaeldsSiqueira/Converso_ApostilaPDF_em_Markdown.git
cd Converso_ApostilaPDF_em_Markdown

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## Como Executar

### 1. Conversão genérica (qualquer PDF)

```bash
python conversor_apostila.py --pdf "/caminho/para/sua_apostila.pdf" --out-dir ./output
```

### 2. Usando o preset oficial da Total IP v6.52.0

```bash
python conversor_apostila.py \
  --pdf "/caminho/para/Apostila Aplicação Total IP Completa (6.52.0).pdf" \
  --config presets/totalip_6_52.json \
  --out-dir ./output
```

Para mais cenários (reuso de XML, parâmetros completos, criação de novos presets e validação), consulte o guia detalhado em **[docs/COMO_EXECUTAR.md](./docs/COMO_EXECUTAR.md)**.

---

## Estrutura Gerada na Saída

```text
output/
├── assets/
│   └── <slug>/
│       ├── comum/                     # Ícones pequenos desduplicados (ico_001.png...)
│       └── 00_introducao.../          # Figuras únicas por módulo (fig_00_001_....png)
└── docs/
    └── <slug>/
        ├── README.md                  # Índice navegável + estatísticas
        ├── 00_introducao....md
        └── ...
```

---

## Testes

```bash
.venv/bin/pytest -v
```
