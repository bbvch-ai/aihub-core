# Adopt MinerU for Document Parsing

## Context

Swiss AI Hub requires robust document parsing capabilities to extract structured content from PDFs, Word documents, and
other file formats for the document ingestion pipeline. The platform must support both GPU-enabled deployments (with
local model inference) and CPU-only environments (with remote model access).

We initially adopted Docling, which offers two operational modes:

- **Pipeline Mode**: Uses multiple specialized models (OCR, table recognition, layout analysis) orchestrated through
  transformers/PyTorch. Provides excellent quality but requires significant compute resources.
- **VLM Pipeline Mode**: Uses a single fine-tuned vision-language model (granite-docling) for unified processing.

While Docling's pipeline mode produced high-quality results, it faced critical scalability challenges:

- **CPU Performance**: Processing took minutes per PDF page on CPU-only infrastructure, making it impractical for
  production use without GPU acceleration.
- **VLM Limitations**: Switching to VLM mode with remotely-hosted granite-docling improved speed but degraded parsing
  quality compared to pipeline mode. The VLM approach still underperformed relative to expectations.
- **Deployment Constraints**: No clear path to serve both GPU and CPU environments with acceptable performance/quality
  trade-offs.

## Decision Drivers

- **Dual Environment Support**: Must work efficiently in both GPU-enabled (local inference) and CPU-only (remote
  inference) deployments
- **Scalability**: Document parsing should complete in seconds, not minutes, regardless of infrastructure
- **Quality**: Maintain high accuracy for OCR, table extraction, and layout preservation
- **Licensing Compliance**: Respect open-source license boundaries while integrating with proprietary code
- **VLM Performance**: VLM mode should be production-ready, not a degraded fallback

## Decision

We adopt **MinerU** as the document parsing engine, replacing Docling entirely. MinerU operates in VLM mode exclusively,
using its custom-trained vision-language model (MinerU2.5-2509-1.2B) for unified document understanding.

**Architecture**:

1. **mineru-api** (CPU-only container): Lightweight API service that handles document parsing requests. Routes VLM
   inference to LiteLLM proxy rather than loading models locally.
2. **mineru-vlm** (GPU container, optional): Hosts MinerU's VLM via vLLM for local inference when GPU is available. Not
   deployed in CPU-only environments.
3. **LiteLLM Integration**: Unified routing layer directs VLM requests to either:
   - Local `mineru-vlm` container (GPU deployments)
   - Partner-hosted cloud endpoint (CPU deployments)

**AGPL Licensing Isolation**: MinerU is AGPL-licensed, requiring strict network isolation to avoid viral licensing
effects:

- MinerU code runs only in dedicated Docker containers (`mineru-api`, `mineru-vlm`)
- Communication exclusively via REST API (HTTP network boundary)
- No direct library imports into proprietary `swiss_ai_hub.core` or other packages
- Containers added to license exclusion list (`licenses.config.json`)

**API Strategy Change**:

- **Removed Docling-Specific API**: The `/api/v1/docling` endpoint was removed as we no longer offer Docling-compatible
  APIs
- **Generic Parsing Endpoint**: `/api/v1/parsing` added exclusively for OpenWebUI integration (OpenWebUI still relies on
  backend parsing)
- **Implementation Agnostic**: The parsing endpoint abstracts away the underlying implementation (MinerU), unlike the
  previous Docling-specific endpoint

**Configuration Changes**:

- Removed: `DOCLING_*` environment variables, `DoclingLoader`, `DoclingSettings`, `DoclingController`
- Added: `MINERU_*` environment variables, `MineruLoader`, `MineruSettings`, `ParsingController`

## Consequences

### Positive

- **Universal Scalability**: CPU environments achieve acceptable performance via remote VLM inference, GPU environments
  get optimal performance via local vLLM
- **Simplified Model Strategy**: Single VLM model handles all document types, eliminating multi-model orchestration
  complexity
- **Superior Quality**: MinerU's VLM produces better parsing quality than Docling's pipeline mode while also being
  significantly faster
- **Flexible Deployment**: GPU/CPU decision made at deployment time via Docker Compose stage, not hardcoded in
  application logic
- **License Safety**: Network isolation prevents AGPL contamination of proprietary codebase

### Negative

- **AGPL License Risk**: Must maintain strict network boundaries; accidental library imports could trigger viral
  licensing
- **Container Proliferation**: Two additional containers (`mineru-api`, `mineru-vlm`) increase deployment complexity
- **Partner Dependency**: CPU deployments rely on partner-hosted VLM endpoint availability and performance
- **Model Lock-in**: Committed to MinerU's VLM model; switching would require rewriting integration
- **Network Overhead**: REST API calls add latency compared to in-process function calls (acceptable trade-off for
  license safety)
- **Image Size**: `mineru-vlm` container includes baked-in models (~4GB) for faster startup at cost of storage

### Trade-offs

- **Performance vs Licensing**: Network isolation adds latency but ensures AGPL compliance
- **Speed Improvement**: MinerU VLM achieves 4-10x speedup over Docling while maintaining superior quality
- **Flexibility vs Complexity**: Supporting both GPU/CPU environments requires additional infrastructure but enables
  broader deployment scenarios

## Amendment 2026-12-04: MinerU 3.4 and the Pro model on GPU (issue #1990)

GPU deployments parse with `MinerU2.5-Pro-2605-1.2B`, which needs MinerU 3.2 or newer; both images move to MinerU 3.4.5,
the last 3.x release. Swiss LLM Cloud serves only `MinerU2.5-2509-1.2B`, so CPU deployments keep that model and run the
same `mineru-api` image. The compose template picks the model per hardware variant (`ocr_model`), as it does for chat
and speech-to-text, so one `.env` cannot pair the GPU stack with the CPU model.

**Licensing changes, the isolation stays.** MinerU 3.1 replaced AGPL-3.0 with the MinerU Open Source License: Apache-2.0
plus two conditions. A separate commercial license is needed above 100 million monthly active users or USD 20 million
monthly revenue, and whoever offers an online service built on MinerU must name MinerU in the product or its public
documentation; breaking either ends the license. The Pro-2605 weights are Apache-2.0. The AGPL argument above no longer
applies, but MinerU stays behind its HTTP API: its dependencies stay out of the platform's packages, and it upgrades
without touching them.

**`--allow-public-http-client`.** MinerU 3.x refuses `vlm-http-client` and a caller-supplied `server_url` when bound to
`0.0.0.0`, because any caller can then make it send requests, with `MINERU_VL_API_KEY` attached, to an address of the
caller's choice. Every parse uses that backend, so the image sets the flag in its `ENTRYPOINT`, where compose `command:`
and Helm `args:` cannot drop it. This is no wider than MinerU 2.7.5, which had no such check: only services on the
`backend` network reach `mineru-api`, and each one that calls it already holds the LiteLLM master key. The dev, local
and build stages publish its port on `127.0.0.1` only, so nobody else on a developer's network can reach it. A LiteLLM
key scoped to the OCR model, in place of the master key, would narrow this further and is a follow-up.

**What the callers change.** MinerU 3.x waits in one queue for every caller instead of answering 503, and it keeps
parsing a request whose caller gave up. The loader therefore does not resend a request that timed out, whether its read
timeout or the conversion deadline ran out first (both raise `MineruNoAnswerError`), and the ingestion op skips
Dagster's retries for it and for a PDF MinerU cannot open. The loader retries 409, MinerU's answer for a failed parse
task, and no longer sends `model_name`, which MinerU now takes from `MINERU_VL_MODEL_NAME`. It turns off
`image_analysis`, which MinerU 3.x enables by default and only the Pro models were trained for. The image keeps finished
task output for 10 minutes instead of 24 hours, because the parse cache already holds every result. Sizing the timeout
and the caller limits against the queue is #2440.

**GPU driver.** `mineru-vlm` builds on `vllm/vllm-openai:v0.21.0-cu129`, the CUDA 12.9 base the `vllm` services already
use, so the host needs an NVIDIA driver of R575 or newer. vLLM's default 0.21 image needs CUDA 13.0 (R580).

## Amendment 2026-12-29: repairs from the PDF's text layer

`MinerU2.5-2509-1.2B` leaves cells empty in table rows whose description runs over many lines, the same cells on every
parse and with MinerU 2.7.5 and 3.4.5 alike, so an invoice position loses its price and amount and a total comes out too
low. It also reads capital I as small l ("Al on Demand"). MinerU's VLM backend has no option to use the text a PDF
already holds.

`MineruLoader` therefore compares MinerU's markdown with the PDF's text layer (`PdfTextLayer`, read with pypdf, which is
already a dependency) before it is cached. `MineruTextLayerRepair` fills the empty cells at the end of a row only when a
line on the row's own page starts with the row's own text, a letter included, and holds exactly as many values as cells
are empty. A matching line without values counts as well: the row then stays as it is, because the PDF may leave the
cells empty itself. It takes capital I and small l from that same line. Everything else stays as MinerU wrote it.

- *Not chosen*: another OCR model, because Swiss LLM Cloud serves only this one; asking a language model to fill the
  cells, because it can invent an amount.
- *Not chosen*: correcting I and l in all text by the PDF's words. In a file with scanned and native pages, a correct
  "Il contratto" became "II contratto" because another page held "II". The mix-up therefore stays in text outside
  tables.
- *Not chosen*: looking a row up in the whole PDF. A position without an amount took the one from a summary on another
  page, so its table added up to twice the total. Rows MinerU puts on another page than the PDF therefore stay empty.
- A table MinerU continues on the next page without its header is not filled, nor is a row whose cells span columns.
- Scans gain nothing: they have no text layer, and text drawn invisibly over a scan is ignored, as it is OCR too.
- The parse cache starts fresh, and documents already ingested keep their old text until they are ingested again.
