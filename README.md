# PrismKE

<div align="center">
  <img src="assets/branding/prismke-logo-4k.png" alt="PrismKE logo" width="520">
  <p><strong>An evidence-grounded multi-agent system for multimodal knowledge extraction</strong></p>
  <p>
    <a href="README.md">English</a> |
    <a href="README.zh-CN.md">简体中文</a> |
    <a href="vedio/demo.mp4">Demo Video</a>
  </p>
</div>

<!-- Demo placeholder: upload the actual video to vedio/demo.mp4. -->

PrismKE extracts knowledge from heterogeneous documents and builds knowledge graphs
with traceable evidence. It brings together schema-guided extraction, entity
governance, conflict detection, human review, and versioned graph commits through
an integrated CLI, HTTP API, and bilingual Web workspace.

## Table of Contents

- [Overview](#overview)
- [Core Capabilities](#core-capabilities)
- [Quick Start and Environment Setup](#quick-start-and-environment-setup)
- [Further Usage](#further-usage)
- [Experiments and Results](#experiments-and-results)
- [Acknowledgements](#acknowledgements)

## Overview

PrismKE organizes knowledge extraction around three cooperating agents. The
**Extraction Agent** combines text, visual, and OCR evidence; the **Governance
Agent** checks schema constraints, resolves entities, and normalizes facts; the
**Review Agent** retrieves cases, supports bounded reflection, and routes uncertain
results for human review. Deterministic validation protects graph commits, while
checkpoints and audit records preserve the history of each run.

![PrismKE system architecture](docs/images/prismke-architecture.png)

## Core Capabilities

| Capability | Description |
| --- | --- |
| Multimodal ingestion | Process text, Markdown, HTML, JSON, Office documents, PDFs, and images. |
| Schema guidance | Define entity and relation types, aliases, domain/range constraints, cardinality, symmetry, and inverse relations. |
| Evidence grounding | Link extracted knowledge to source hashes, text spans, pages, image regions, and derived assets. |
| Entity governance | Link mentions to canonical entities, manage aliases, and review merge/split proposals. |
| Review and refinement | Detect conflicts, assess risk, retrieve cases, and support bounded reflection and human decisions. |
| Media knowledge | Preserve media content and occurrences, image-to-entity links, and reviewed visual assertions. |
| Reliable execution | Resume checkpointed runs, manage document batches, reuse requests, and track revisions and audit events. |
| Evaluation and export | Run benchmark studies, component ablations, and agent progression experiments; export structured results and evidence. |
| Storage and interfaces | Use local JSON or Neo4j through the CLI, HTTP API, and English/Chinese Web workspace. |

## Quick Start and Environment Setup

The following instructions use Linux or WSL2 with Conda and Git already installed.
Use Python **3.11**. An NVIDIA GPU with a compatible driver is recommended for local
BGE-M3 embeddings and GPU OCR. Text and vision generation use the model endpoints
configured in `.env`.

### 1. Clone the repository

```bash
git clone https://github.com/wanqian-bjtu/PrismKE.git
cd PrismKE
```

Run the following commands from the repository root.

### 2. Create the Conda environment

```bash
conda create -n prismke python=3.11 pip -y
conda activate prismke
```

### 3. Install uv and project dependencies

```bash
python -m pip install --upgrade pip
python -m pip install uv

export UV_PROJECT_ENVIRONMENT="$CONDA_PREFIX"
export PRISMKE_RUNTIME_DIR="$PWD/runtime"
export PRISMKE_PYTHON_BIN="$CONDA_PREFIX/bin/python"
export PRISMKE_CLI_BIN="$CONDA_PREFIX/bin/prismke"

if [ ! -e .venv ] && [ ! -L .venv ]; then
  ln -s "$CONDA_PREFIX" .venv
fi

uv sync --inexact \
  --extra dev \
  --extra evaluation \
  --extra web \
  --extra neo4j \
  --extra ocr \
  --extra embedding
```

uv installs the dependencies into the active Conda environment. `--inexact`
preserves additional tools such as pip and uv. The compatibility link supports
scripts that use `.venv`; an existing `.venv` is preserved, and the explicit
Python/CLI variables point the scripts to Conda.

When opening a new terminal, activate `prismke` and repeat the four `export`
commands above from the repository root.

### 4. Install system components

For Ubuntu/Debian, use administrator privileges. Omit `sudo` when running as root.

```bash
sudo apt-get update
sudo apt-get install -y \
  build-essential ca-certificates curl git \
  openjdk-17-jre-headless libreoffice-writer fonts-noto-cjk \
  libgl1 libglib2.0-0 openssl tar tmux util-linux nano
```

Java runs Neo4j, LibreOffice converts legacy `.doc` files, and tmux keeps the Web
workspace running in the background. CJK fonts support Chinese Office documents.

### 5. Configure model services and components

Create `.env` while preserving an existing file. Generate separate values for the
Neo4j password and API token, then edit the configuration:

```bash
test -f .env || cp .env.example .env
openssl rand -hex 32
openssl rand -hex 32
nano .env
```

Update the corresponding keys in the template, keeping one entry per key. Replace
all placeholder credentials and model names with values from your provider. The
vision endpoint must accept image inputs through an OpenAI-compatible interface.

```dotenv
PRISMKE_LLM_BASE_URL=https://your-text-endpoint.example/v1
PRISMKE_LLM_API_KEY=your-text-api-key
PRISMKE_LLM_MODEL=your-text-model
PRISMKE_VLM_BASE_URL=https://your-vision-endpoint.example/v1
PRISMKE_VLM_API_KEY=your-vision-api-key
PRISMKE_VLM_MODEL=your-vision-model
PRISMKE_VLM_TIMEOUT=120
PRISMKE_REQUEST_TIMEOUT=120

PRISMKE_RUNTIME_DIR=runtime
PRISMKE_GRAPH_STORE=neo4j
PRISMKE_NEO4J_URI=bolt://127.0.0.1:7687
PRISMKE_NEO4J_USER=neo4j
PRISMKE_NEO4J_PASSWORD=replace-with-first-random-value
PRISMKE_NEO4J_DATABASE=neo4j

PRISMKE_API_HOST=127.0.0.1
PRISMKE_API_PORT=8000
PRISMKE_API_TOKEN=replace-with-second-random-value

PRISMKE_EMBEDDING_PROVIDER=bge-m3
PRISMKE_EMBEDDING_MODEL=BAAI/bge-m3
PRISMKE_EMBEDDING_MODEL_REVISION=5617a9f61b028005a4858fdac845db406aefb181
PRISMKE_EMBEDDING_DEVICE=cuda:0
PRISMKE_EMBEDDING_USE_FP16=true
PRISMKE_EMBEDDING_BATCH_SIZE=32
PRISMKE_EMBEDDING_MODEL_CACHE=runtime/models/huggingface
PRISMKE_EMBEDDING_MAX_TOKENS=512

PRISMKE_OCR_DEVICE=auto
PRISMKE_OCR_LANG=mixed
PRISMKE_OCR_MODEL=PP-OCRv5

PRISMKE_PDF_PARSE_MODE=auto
PRISMKE_MINERU_BASE_URL=http://127.0.0.1:18020
PRISMKE_MINERU_VERSION=4.0.12
PRISMKE_MINERU_TIER=standard

PRISMKE_LIBREOFFICE_BIN=/usr/bin/libreoffice
PRISMKE_DOCUMENT_CONVERSION_TIMEOUT_SECONDS=120
```

Keep the other template settings unchanged. Save nano with `Ctrl+O`, Enter, then
`Ctrl+X`. PrismKE reads `.env` itself; do not run `source .env` or commit credentials.

### 6. Install Neo4j Community

The installer uses **Neo4j Community 5.26.30**:

```bash
bash scripts/install_neo4j.sh
bash scripts/start_neo4j.sh --prepare
```

If the installer cannot download the archive, obtain the Linux archive from the
[Neo4j Deployment Center](https://neo4j.com/deployment-center/), place it at
`runtime/neo4j/neo4j-community-5.26.30-unix.tar.gz`, and rerun the installer. It reuses
that archive. The database will be started in Step 10.

### 7. Prepare BGE-M3 entity linking

The configuration above enables BGE-M3 with a fixed model revision and a local
cache. Prepare the model before starting extraction:

```bash
prismke prepare-model --embedding BAAI/bge-m3
```

For CPU embeddings, set `PRISMKE_EMBEDDING_DEVICE=cpu` and
`PRISMKE_EMBEDDING_USE_FP16=false` before preparing the model. Entity index management
is described under [Entity Linking and Review](#entity-linking-and-review).

### 8. Configure PaddleOCR PP-OCRv5

The `ocr` extra installs PaddleOCR and CPU PaddlePaddle. For GPU OCR, first remove
the CPU package, then install the GPU package in the same Conda environment:

```bash
python -m pip uninstall -y paddlepaddle
python -m pip install paddlepaddle-gpu==3.3.1 \
  -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
```

This GPU package targets CUDA 12.6; use a compatible NVIDIA driver. See the
[official Paddle installation instructions](https://www.paddlepaddle.org.cn/install/quick)
for other builds. `PRISMKE_OCR_DEVICE=auto` selects an available Paddle GPU or CPU;
`PRISMKE_OCR_LANG=mixed` enables Chinese/English OCR with PP-OCRv5. OCR models are
downloaded on first use.

The project's `ocr` extra declares the CPU package. If you later synchronize
dependencies again, repeat the GPU replacement above. Use the installed `prismke`
command for the remaining instructions to avoid an automatic dependency sync.

### 9. Install MinerU Standard

MinerU **4.0.12 Standard** runs in its own Python environment. The installation
script downloads its local ONNX and llama-cpp models and requires at least 10 GiB
of free disk space before installation.

```bash
PRISMKE_MINERU_PYTHON="$CONDA_PREFIX/bin/python" \
  bash scripts/install_mineru.sh
```

The environment and models are stored under `runtime/mineru`. The remote LLM/VLM
settings in `.env` configure PrismKE extraction; MinerU manages its PDF models
separately.

<details>
<summary>MinerU / DocVortex compatibility</summary>

If PDF parsing reports a `private_ranges` type error with an incompatible DocVortex
release, pin the dependency inside the MinerU environment:

```bash
"$PRISMKE_RUNTIME_DIR/mineru/venv/bin/python" -m pip install "docvortex==0.5.16"
```

Apply this before starting MinerU. If it is already running, use
`bash scripts/stop_mineru.sh`, apply the pin, then start it again.

</details>

### 10. Start Neo4j, MinerU, and the Web workspace

Run the following from the configured Conda shell:

```bash
bash scripts/start_neo4j.sh
bash scripts/start_mineru.sh

tmux new-session -d -s prismke-web -c "$PWD" \
  -e "PRISMKE_RUNTIME_DIR=$PRISMKE_RUNTIME_DIR" \
  -e "PRISMKE_CLI_BIN=$PRISMKE_CLI_BIN" \
  'exec bash scripts/start_web.sh'
```

Open [the Web workspace](http://127.0.0.1:8000/ui). Upload your documents and Schema,
select a task mode, and choose `openai-compatible` for text and vision and `paddle`
for OCR. Start the run, then review any entity, evidence, or claim decisions shown
by the workspace.

The HTTP API is available under `http://127.0.0.1:8000/api/v1`. API requests require
`Authorization: Bearer YOUR_API_TOKEN` when a token is configured.

To access the Web process:

```bash
tmux attach -t prismke-web
```

Detach with `Ctrl+B`, then `D`. After changing `.env`, restart the Web process in
that tmux session so it reloads the configuration. For foreground operation, run
`bash scripts/start_web.sh` directly instead of creating the tmux session.

## Further Usage

### Task Modes and Model Invocation

| Task mode | Purpose | Graph commit |
| --- | --- | :---: |
| `entity_extraction` | Extract typed entity mentions. | No |
| `relation_extraction` | Extract relations using supplied or automatically detected entities. | No |
| `schema_information_extraction` | Extract schema-defined attributes and events. | No |
| `joint_entity_relation_extraction` | Extract entities and relations together. | No |
| `joint_entity_relation_disambiguation` | Jointly extract and resolve canonical entities. | No |
| `knowledge_graph_construction` | Run extraction, governance, review, and graph construction. | Yes |

For CLI extraction, replace `INPUT.pdf` and the example Schema with your own files.
This example uses a separate CLI runtime so it can coexist with the Web worker:

```bash
PRISMKE_RUNTIME_DIR="$PWD/runtime/cli" prismke run INPUT.pdf \
  --schema configs/schemas/example.yaml \
  --provider openai-compatible \
  --ocr-provider paddle \
  --vlm-provider openai-compatible \
  --task-mode knowledge_graph_construction \
  --output runtime/results/extraction.json
```

Use the same runtime for later CLI review and resume operations. A runtime has one
execution worker; submit Web tasks through the workspace. For document batches,
use `prismke run-batch` or the Web batch uploader. The vision provider must support
image input; text and vision endpoints may use different models.

### Supported Inputs

| Input | Processing |
| --- | --- |
| TXT / Markdown | Preserve text structure and local image references. |
| HTML | Extract body text and local image context. |
| JSON / DocumentIR JSON | Preserve JSONPath evidence or load a portable intermediate representation. |
| DOCX | Extract paragraphs, embedded images, and neighboring context. |
| DOC | Convert to DOCX through LibreOffice headless. |
| PDF | Route between PyMuPDF and MinerU according to document complexity. |
| PNG / JPEG / WebP / TIFF / BMP | Process image evidence through OCR and vision models. |

Keep HTML/Markdown files together with their referenced local image assets. Remote
image retrieval requires an explicit `--allow-remote-assets` option.

### Entity Linking and Review

BGE-M3 provides embeddings for canonical entity retrieval. After adding entities,
build or refresh the Neo4j entity index:

```bash
prismke rebuild-entity-index --backend neo4j --batch-size 32
```

The Web workspace exposes entity, validation, visual, and claim review queues.
Decisions retain the reviewer, reason, evidence, and run history. For a claim review
in the CLI runtime used above:

```bash
PRISMKE_RUNTIME_DIR="$PWD/runtime/cli" prismke review RUN_ID \
  --claim-id CLAIM_ID --decision approve
PRISMKE_RUNTIME_DIR="$PWD/runtime/cli" prismke resume RUN_ID
```

### Evaluation and Result Export

The CLI provides `prismke twitter2017`, `prismke mnre-v2`,
`prismke component-ablation`, and `prismke agent-progression` command groups.
Dataset preparation, licenses, local data paths, and split conventions are described
in [the data guide](data/README.md). Benchmark source data must be obtained according
to its applicable licenses.

Completed runs can be exported with entities, relations, attributes, events, media,
evidence, and review records. To download an API export, substitute the run ID and
your API token:

```bash
mkdir -p runtime/results
curl --fail \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  "http://127.0.0.1:8000/api/v1/runs/RUN_ID/export" \
  --output runtime/results/run-export.zip
```

Source documents are included only when `include_source=true` is explicitly
requested. Graph changes retain revision history and support compensating rollback.

## Experiments and Results

We evaluate multimodal named entity recognition on **Twitter-2017** and multimodal
relation extraction on **MNRE-V2**. All values below are percentages; F1 denotes
**Micro-F1**. MNRE-V2 metrics are computed over positive relations, with
`NoRelation` treated as the negative class.

### Component Ablation

This study progressively adds schema guidance and multimodal extraction to the
Vanilla baseline, then evaluates the Full PrismKE configuration.

**Twitter-2017**

| Model | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 74.58 | 76.24 | 75.40 |
| + Schema Guidance | 75.35 | 76.46 | 75.90 |
| + Multimodal Extraction | 75.95 | 76.68 | 76.32 |
| Full PrismKE | **81.57** | **81.57** | **81.57** |

**MNRE-V2**

| Model | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 22.66 | 27.19 | 24.72 |
| + Schema Guidance | 49.66 | 22.97 | 31.41 |
| + Multimodal Extraction | 49.19 | 23.59 | 31.89 |
| Full PrismKE | **58.01** | **40.16** | **47.46** |

Full PrismKE reaches F1 scores of **81.57%** on Twitter-2017 and **47.46%** on
MNRE-V2, improving over Vanilla by **6.17** and **22.74 percentage points**,
respectively.

### Agent Progression

This study starts with the Vanilla baseline and an Extraction Agent, then adds
governance and fusion/review stages to examine their incremental contribution.
The stage names and results below refer to this agent progression study.

**Twitter-2017**

| Stage | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 74.58 | 76.24 | 75.40 |
| Extraction Agent Only | 75.33 | 76.39 | 75.85 |
| + Governance | 76.71 | 75.57 | 76.14 |
| + Fusion/Review | **77.86** | **77.57** | **77.72** |

**MNRE-V2**

| Stage | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 22.66 | 27.19 | 24.72 |
| Extraction Agent Only | **49.34** | 23.28 | 31.63 |
| + Governance | 37.25 | **47.03** | 41.57 |
| + Fusion/Review | 46.35 | 43.59 | **44.93** |

The final fusion/review stage reaches F1 scores of **77.72%** and **44.93%**,
respectively. On MNRE-V2, governance achieves the highest recall (**47.03%**);
fusion/review increases precision from **37.25%** to **46.35%**, while recall
changes from **47.03%** to **43.59%**, yielding the highest F1 in this study.

## Acknowledgements

PrismKE builds on the open-source ecosystems around
[LangGraph](https://github.com/langchain-ai/langgraph),
[PyMuPDF](https://github.com/pymupdf/PyMuPDF),
[MinerU](https://github.com/opendatalab/MinerU),
[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR),
[Neo4j](https://neo4j.com/), and
[BGE-M3](https://huggingface.co/BAAI/bge-m3).

The project metadata declares the Apache License 2.0 in
[`pyproject.toml`](pyproject.toml).
