# Guia de Execução — Conversor de Apostila PDF em Markdown (v2)

Este documento detalha todos os passos para instalar, parametrizar, executar e validar a conversão de apostilas PDF para Markdown modular com imagens otimizadas.

---

## 1. Preparação do Ambiente

### 1.1 Verificar o `pdftohtml` no sistema

O pipeline utiliza o utilitário nativo `pdftohtml` (pacote `poppler-utils`):

```bash
which pdftohtml && pdftohtml -v
```

Se não estiver instalado:

```bash
# Debian / Ubuntu
sudo apt-get update && sudo apt-get install -y poppler-utils python3-venv

# Rocky Linux / RHEL / Fedora
sudo dnf install -y poppler-utils python3
```

### 1.2 Criar ambiente virtual Python e instalar dependências

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Dependências instaladas (`requirements.txt`):
- `lxml`: parsing rápido do XML estrutural gerado pelo `pdftohtml -xml`.
- `Pillow`: otimização de PNG/JPEG mantendo nitidez.
- `pytest`: suíte de testes unitários.

---

## 2. Parâmetros da CLI (`conversor_apostila.py`)

```text
python conversor_apostila.py (--pdf ARQUIVO.pdf | --xml ARQUIVO.xml) [opções]
```

| Flag | Obrigatório | Padrão | Descrição |
| :--- | :---: | :--- | :--- |
| `--pdf` | Sim (ou `--xml`) | — | Caminho do arquivo PDF de entrada. Executa `pdftohtml -xml` automaticamente em pasta temporária. |
| `--xml` | Sim (ou `--pdf`) | — | Caminho de um XML já extraído manualmente com `pdftohtml -xml`. |
| `--out-dir` | Não | `./output` | Diretório raiz onde serão criadas as pastas `docs/` e `assets/`. |
| `--config` | Não | — | Arquivo JSON de preset (módulos, página inicial, hashes de banner). |
| `--slug` | Não | Nome do PDF / preset | Nome da subpasta dentro de `docs/` e `assets/`. |
| `--source-title` | Não | Nome do arquivo / preset | Título exibido no cabeçalho `> **Fonte oficial:**` de cada módulo. |
| `--start-page` | Não | `1` (ou valor do preset) | Página inicial de leitura (útil para pular capa e sumário inicial). |

---

## 3. Exemplos Práticos de Execução

### Cenário A — Converter qualquer PDF no modo automático

Indicado quando você quer testar uma apostila nova sem criar arquivo de configuração antes:

```bash
.venv/bin/python conversor_apostila.py \
  --pdf "/caminho/Apostila_Nova.pdf" \
  --out-dir ./output \
  --start-page 4
```

O script irá:
1. Remover automaticamente imagens largas repetidas em `>= 40%` das páginas (banners de cabeçalho/rodapé).
2. Detectar capítulos numerados (`1.0 ...`, `2.0 ...`) com base no estilo de título ou gerar um único módulo `00_documento_completo.md` caso não haja divisão numerada.
3. Desduplicar ícones pequenos em `output/assets/<slug>/comum/`.

### Cenário B — Converter a Apostila Total IP com o preset oficial

```bash
.venv/bin/python conversor_apostila.py \
  --pdf "/caminho/Apostila Aplicação Total IP Completa (6.52.0).pdf" \
  --config presets/totalip_6_52.json \
  --out-dir ./output
```

Resultado gravado em:
- Markdowns e índice: `output/docs/apostila_6_52/`
- Imagens otimizadas: `output/assets/apostila_6_52/`

### Cenário C — Reprocessar XML já extraído (mais rápido para ajustes finos)

Se você está ajustando regras de formatação ou editando um `preset.json` em um PDF grande, extraia o XML uma única vez e reexecute usando `--xml`:

```bash
mkdir -p tmp_xml
pdftohtml -xml -enc UTF-8 "minha_apostila.pdf" tmp_xml/documento.xml

.venv/bin/python conversor_apostila.py \
  --xml tmp_xml/documento.xml \
  --config presets/totalip_6_52.json \
  --out-dir ./output
```

---

## 4. Como Criar ou Atualizar um Preset (`presets/*.json`)

Para novas versões da apostila ou outros sistemas, copie `presets/totalip_6_52.json` e ajuste:

```json
{
  "source_title": "Manual do Sistema v2.0",
  "readme_title": "Manual Oficial v2.0",
  "readme_description": "Descrição exibida no topo do README gerado.",
  "slug": "manual_v2",
  "start_page": 5,
  "header_banner_hashes": [
    "md5_do_banner_se_necessario"
  ],
  "modules": [
    {
      "id": "00",
      "slug": "00_introducao",
      "title": "Módulo 0.0 — Introdução",
      "start_marker": "Introdução",
      "keywords": "Login, Acesso inicial"
    }
  ]
}
```

- **`start_page`**: número da primeira página de conteúdo real após capa e sumário.
- **`start_marker`**: texto exato que inicia o título do módulo no PDF.
- **`header_banner_hashes`**: opcional; o conversor já detecta banners repetidos em `>= 40%` das páginas automaticamente, mas hashes MD5 explícitos garantem filtragem imediata.

---

## 5. Validação e Testes

Execute os testes unitários do projeto sempre após editar o script:

```bash
.venv/bin/pytest -v
```

Para validar rapidamente se todos os links de imagens de uma conversão gerada em `output/docs/<slug>` existem em disco, você pode verificar visualmente `output/docs/<slug>/README.md` no VS Code (atalho `Ctrl + Shift + V` para preview com renderização das figuras).

---

## 6. Solução de Problemas Comuns

- **`Binário 'pdftohtml' não encontrado no PATH`**: instale o pacote `poppler-utils` do seu sistema operacional.
- **Módulos vazios ao usar `--config`**: confirme se o texto configurado em `start_marker` aparece exatamente igual no início dos capítulos e se `start_page` não está pulando o primeiro módulo.
- **Banner repetido apareceu em poucas páginas**: adicione o hash MD5 da imagem indesejada na chave `header_banner_hashes` do arquivo JSON de preset.
