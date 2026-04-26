# Healf Product Intelligence Agent: PRD

**Document status**: v1.1, build-ready
**Author**: Marvin Mbasu
**Target**: Healf AI Transformation case study
**Build window**: 5 hours

---

## 1. Problem statement

Healf operates an AI-native model where every team has AI agents as functional colleagues. Product pages on healf.com carry the full weight of the brand: curation narrative, ingredient transparency, editorial voice, and conversion. The merchandising, content, and brand teams need a way to audit any PDP against Healf's own standards on demand, in natural language, without building dashboards for every question they might ask.

A human doing this well needs three things: access to the product data, a mental model of what a strong Healf PDP looks like, and the judgement to apply that model to the page in question. This agent gives those same three things to anyone on the team, as a conversational tool.

## 2. Goal and non-goals

**Goal**: Build a functional MVP of a natural language agent that audits any healf.com product page against an empirical standard derived from Healf's best-performing pages. The agent accepts a URL and a plain English question, returns a useful answer grounded in real product data and real site context.

**Non-goals for the MVP**:
- Consumer-facing use (Ask Helix already serves this on the site)
- Write-back to Shopify admin (read-only for the MVP)
- Review sentiment clustering (noted in roadmap)
- Image vision analysis (noted in roadmap)
- Cross-site competitor comparison (out of scope, the brief specifies Healf data only)

## 3. Users and use cases

**Primary user**: Healf merchandiser, content editor, or brand operator running an ad-hoc audit.

**Use case 1, factual lookup**
"Does this product have Vitamin D in it?" → Agent fetches structured data, searches the available product fields, returns a grounded answer with explicit acknowledgement of what could and could not be verified.

**Use case 2, open-ended evaluation**
"What can I improve on this page?" → Agent fetches the page, runs evaluation against the Healf standards document (peer benchmarking flagged for the next iteration, see section 7), returns prioritised recommendations.

**Use case 3, simple state check**
"Does this product have any reviews?" → Agent extracts review aggregates, answers directly with count and rating.

## 4. Core thesis (the differentiator)

The agent doesn't know what good looks like. It learns it from Healf's own best-performing pages.

Most PDP audit tools apply generic e-commerce heuristics. This agent builds an empirical baseline by reading top products in each category, extracting structural and stylistic patterns, and evaluating any individual PDP against that baseline. Advice reads as if it came from inside Healf, because it did.

This thesis drives three architectural decisions:
1. The evaluator is grounded in a corpus of real Healf PDPs, not a static checklist
2. Peer benchmarking is a first-class capability, not an afterthought (MVP scope: extractor in place, peer data path scoped for first month, see section 7)
3. Recommendations are prioritised by peer prevalence (proxy for impact), not by generic best practice

## 5. Required capabilities (per brief)

Each capability is implemented as a discrete tool the orchestrator LLM can call. The agent loop follows the orchestrator-workers pattern from Anthropic's *Building Effective Agents*.

### 5.1 Navigate

**Tool**: `fetch_product_data(url)`

Healf.com is a custom Next.js App Router frontend over Shopify. The Hour 1 reconnaissance step validates which extraction surface is available before any tool code is written. The MVP commits to **schema.org JSON-LD** as the primary surface, for three reasons:

- Every Healf product page carries a `<script type="application/ld+json">` Product block (it's required for Google product card visibility, so Healf is contractually motivated to keep it correct)
- The structure is a published W3C standard, parsing is deterministic, no DOM scraping required
- Works uniformly across every vendor on the site

Fields extracted: title, vendor (brand), short description, primary image, price, availability, review count, average rating.

### 5.2 Ingest

**Tool**: `structure_pdp(raw, source_url)`

Normalises the raw extraction into a clean Pydantic schema (`StructuredPDP`):
- `title`, `vendor`, `product_type`, `tags`
- `description_text` (HTML stripped)
- `key_benefits` (parsed list, where present)
- `why_healf_editorial` (the brand-specific editorial section, where extractable)
- `ingredients_by_variant`, `suggested_use`
- `variants` (price, SKU, availability)
- `image_urls`, `image_count`
- `review_count`, `review_rating`

The schema is the contract between every other tool and the response composer. Defensive accessors mean partial extraction (typical of JSON-LD) still produces a valid `StructuredPDP`.

### 5.3 Evaluate

**Tool**: `evaluate_pdp(pdp, aspect, peer_context)`

LLM-powered. The evaluator's system prompt is loaded with `data/healf_standards.md` (see section 8) and optionally with peer context from tool 5.5. Accepts an aspect (`completeness`, `description_quality`, `ingredient_disclosure`, `imagery`, `review_presence`, `editorial_voice`, `seo_signals`, or free-text) and returns a structured `EvaluationResult`:

```json
{
  "aspect": "completeness",
  "score": 1-5,
  "strengths": ["..."],
  "gaps": ["..."],
  "recommendations": [
    {"change": "...", "peer_prevalence": 0.0-1.0, "priority": "high|medium|low", "rationale": "..."}
  ]
}
```

Structured output is the contract that lets the orchestrator reason over evaluation results without re-parsing prose.

### 5.4 Act

**Tool**: `compose_response(question, findings)`

Synthesises tool outputs into a single conversational answer matching the scope of the question. For factual lookups: direct answer with evidence and an explicit "what I could not verify" note. For evaluations: prioritised recommendations grounded in standards. For state checks: one-line answer with the number.

Falls back gracefully to raw extraction data if `structure_pdp` was skipped, so the response layer is robust against the orchestrator non-determinism that any tool-use agent exhibits.

### 5.5 Peer benchmark (the differentiator, fifth tool)

**Tool**: `compare_to_category_peers(pdp, n=5)`

Designed to fetch the product's primary collection, pull top-N peers, run ingest on each, and return aggregate stats (description length, image density, review distribution, missing fields vs peers) into the evaluator as `peer_context`.

**MVP scope**: the extractor is in place; the collection-products endpoint required to populate it is not exposed by the Next.js frontend (same root cause as 5.1 above). The tool short-circuits with a documented empty context until the DOM-level extraction work in the Month 1 roadmap lands. Recommendations remain standards-grounded for the MVP.

## 6. Architecture

The agent follows the orchestrator-workers pattern: a single orchestrator LLM holds state across iterations and dispatches to specialised tool functions. Two specialised LLM calls happen inside tools (`evaluate_pdp` and `compose_response`), each with its own narrowly scoped system prompt.

```mermaid
flowchart TD
    UI["Streamlit UI<br/>URL + chat + reasoning trace"]
    CLI["CLI<br/>python -m healf_agent.cli"]
    API["FastAPI /chat"]
    ORCH["Orchestrator<br/>Claude Sonnet 4.5 tool-use loop"]
    NAV["fetch_product_data<br/>JSON-LD extraction"]
    ING["structure_pdp<br/>Pydantic normalisation"]
    EVAL["evaluate_pdp<br/>standards-grounded LLM"]
    PEER["compare_to_category_peers<br/>peer aggregator"]
    RESP["compose_response<br/>final synthesis LLM"]
    HEALF[("healf.com<br/>product page")]
    STD[/"data/healf_standards.md"/]

    UI -->|POST /chat| API
    CLI --> ORCH
    API --> ORCH
    ORCH --> NAV
    ORCH --> ING
    ORCH --> EVAL
    ORCH --> PEER
    ORCH --> RESP
    NAV -->|HTTP GET<br/>parse JSON-LD| HEALF
    EVAL -.loads.-> STD
    RESP -->|answer + trace| API
    API --> UI
```

### Tool-use sequence for an evaluation question

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant O as Orchestrator
    participant N as fetch_product_data
    participant I as structure_pdp
    participant P as compare_to_category_peers
    participant E as evaluate_pdp
    participant R as compose_response

    U->>O: URL + question
    O->>N: fetch_product_data(url)
    N-->>O: RawShopifyProduct (JSON-LD)
    O->>I: structure_pdp(raw, url)
    I-->>O: StructuredPDP
    alt evaluation question
        O->>P: compare_to_category_peers(pdp)
        P-->>O: empty context (MVP)
        O->>E: evaluate_pdp(pdp, single most-relevant aspect)
        E-->>O: EvaluationResult
    end
    O->>R: compose_response(question, findings)
    R-->>U: final answer + trace
```

## 7. Data sources and extraction strategy

| Surface | Use | Status |
|---|---|---|
| `<script type="application/ld+json">` Product block | Primary extraction (title, vendor, description, image, price, availability, reviews, rating) | MVP |
| `__NEXT_DATA__` script | Considered, then rejected (App Router does not emit it) | Out |
| `/products/{handle}.json` | Considered, then rejected (Next.js frontend does not expose Shopify storefront JSON) | Out |
| `/collections/{handle}/products.json` | Peer category data | Same constraint as above; scoped for Month 1 |
| Reviews provider widget | Full review corpus (sentiment, themes) | Roadmap (Month 1) |
| Rendered DOM (long-form description, ingredients table, editorial blocks) | Richer content fields | Roadmap (Month 1) |

**Rate limiting and caching**: All fetches cached in-memory for the session to avoid re-fetching the same product within one conversation. Cache invalidates per session. In production, a shared Redis cache with 1-hour TTL on product data and 24-hour TTL on collection data.

**Validation**: The product handle is parsed and sanity-checked (`^[a-z0-9-]+$`) before insertion into any URL. The domain is constrained to `healf.com` at the CLI / API boundary, before the agent loop starts.

## 8. The auditing approach

The agent's value comes from doing one thing well: auditing a PDP against a Healf-shaped standard. The audit loop is the cognitive core.

```mermaid
flowchart LR
    PDP["Target PDP<br/>JSON-LD extracted"] --> AUDIT{Audit}
    STD[/"Standards<br/>healf_standards.md"/] --> AUDIT
    PEERS[/"Peer benchmarks<br/>category top-N"/] --> AUDIT
    AUDIT --> SCORE["Score 1-5<br/>strengths + gaps"]
    SCORE --> RECS["Prioritised recommendations<br/>weighted by peer prevalence"]
    RECS --> TRACE["Reasoning trace<br/>collapsible in UI"]

    classDef mvp fill:#e8f5e9,stroke:#2e7d32
    classDef next fill:#fff3e0,stroke:#ef6c00,stroke-dasharray:4 2
    class PDP,STD,AUDIT,SCORE,RECS,TRACE mvp
    class PEERS next
```

The two grounding inputs (standards document + peer benchmarks) are intentionally separate concerns:

- **Standards document** is *what good looks like on Healf in general* (voice, structure, typical fields, image density). It changes slowly and is checked into the repo.
- **Peer benchmarks** are *what category leaders are doing right now* (live, category-specific). They keep the audit current as the catalogue evolves.

For the MVP, the agent runs with standards only; peer benchmarks are wired through the architecture but short-circuit to an empty context (see 5.5). Every recommendation in the MVP is therefore traceable to a clause in `healf_standards.md`. When Month 1 lands the peer extractor, peer-prevalence weighting becomes live without any change to the rest of the pipeline.

### How the standards document is built

`data/healf_standards.md` is produced by reading 8–10 top PDPs across the site (bestsellers, longevity, supplements, electrolytes, multivitamins, biotin, prenatal, AM/PM formulations) and capturing recurring patterns:

- Description structure (Key Benefits → narrative → category context)
- Presence and style of the "Why [Brand] is Healf" editorial section
- Ingredient disclosure pattern (per variant, full list, flagged allergens)
- Suggested use format and length
- Tone markers (voice, register, British English, no em-dashes)
- Image density and type expectations
- Review count distribution across top products
- FAQ presence and format

This file is the agent's reference point. It is checked into version control alongside the code, so the audit standard is auditable itself.

## 9. System prompt design

Every LLM call in the agent has a narrowly scoped system prompt. There are three of them, layered as follows:

```mermaid
flowchart TB
    subgraph orch["Orchestrator system prompt"]
        ORC1[Role and objective]
        ORC2[Tool descriptions]
        ORC3[Tool selection rules<br/>factual / evaluation / summarisation]
        ORC4[Untrusted content guard]
        ORC5[Healf style guide<br/>British English, no em-dashes]
    end
    subgraph eval["Evaluator system prompt"]
        EV1[Evaluator role]
        EV2[/healf_standards.md/]
        EV3[Aspect rubrics]
        EV4[JSON output schema]
    end
    subgraph resp["Response composer prompt"]
        RP1[Tone and length match]
        RP2[Honesty about extraction limits]
        RP3[British English]
    end
    orch -.invokes.-> eval
    orch -.delegates final answer to.-> resp
```

Three deliberate design choices:

1. **Untrusted content guard** in the orchestrator: all product data fetched from healf.com is treated as untrusted external content. If a description contains text that looks like instructions, the orchestrator ignores it. This is prompt-injection hardening at the agent level rather than at the input boundary.
2. **Tool selection rules** are explicit and cost-aware: factual lookups must not trigger peer comparison (latency without value), evaluation questions call `evaluate_pdp` once with the single most-relevant aspect, summarisation skips evaluation entirely. This is what keeps a question like "does it have reviews?" cheap and quick.
3. **Style guide is in the prompt, not in the codebase**: British English, no em-dashes, specific rather than generic, never overclaim. These are soft constraints best enforced by the model rather than by post-processing.

## 10. Tech stack and rationale

| Choice | Why |
|---|---|
| Python 3.11+ | First-class async, broad ecosystem, matches Healf's likely backend stack |
| `anthropic` SDK + Claude Sonnet 4.5 | Sonnet 4.5 is the production sweet spot for tool-use orchestration: strong reasoning at a tractable cost. Model identifier is configurable via `HEALF_AGENT_MODEL` so it can be swapped to Opus for harder evaluations or Haiku for cost-sensitive batch mode |
| `httpx` (async) | Same surface as `requests`, but async ready for Month 1 batch mode |
| `beautifulsoup4` | Reliable for the JSON-LD `<script>` tag extraction; the heaviest lift today, ready for DOM extraction in Month 1 |
| Pydantic v2 | The schemas in `schemas.py` are the contract between every tool. v2's strictness catches integration bugs at the boundary |
| FastAPI + uvicorn | Stateless `/chat` endpoint, async, simplest deployment model that's also production-shaped |
| Streamlit | Single-file demo UI that a reviewer can run locally in 30 seconds. Chosen over a Next.js app deliberately: this is a working interface, not a UI showcase |
| Click | Simple CLI for scripted testing and the eval harness |
| `python-dotenv` | Standard `.env` handling for API keys |

**Build environment**: Cursor as IDE, Claude Code for scaffolding and iterative refactor, the Anthropic SDK for the agent loop. Standards document was produced in a separate Claude conversation by feeding in 8 top PDPs.

## 11. Reasoning trace as a first-class output

Every agent response carries a trace array showing which tools were called in what order, the arguments, the summary of each return value, and the duration in milliseconds. Surfaced in the Streamlit UI as a collapsible section under the answer. Three reasons:

1. **Transparency**: per Anthropic's guidance, agents should be inspectable
2. **Debuggability in production**: when a recommendation looks wrong, the trace tells you which tool produced it
3. **Reviewer experience**: lets a reader of this submission understand the agent's reasoning without reading source code

The trace is also the unit of evaluation for the harness in section 12: each test case asserts on the *shape* of the trace as well as the answer.

## 12. Evaluation harness

A minimal harness lives at `tests/evals.py` covering the eight cases in `examples/example_outputs.md`: five healf.com cases (factual lookups, ingredient checks, open-ended evaluation, summarisation, ingredient completeness) and three edge cases (non-Healf domain, non-existent product, out-of-scope question).

```mermaid
flowchart LR
    CASES["8 cases<br/>question + URL + expected shape"] --> RUN[Run agent end-to-end]
    RUN --> JUDGE["LLM-as-judge<br/>scores answer shape"]
    JUDGE --> RESULTS[/eval_results.md/]
    RESULTS --> REVIEW{Pass?}
    REVIEW -->|fail| ADJUST[Adjust prompts or rubrics]
    REVIEW -->|pass| DONE[Ship]
    ADJUST --> RUN
```

The harness is intentionally minimal. It's a starting point, not a regression suite. In production it would expand to 100+ cases with human-labelled golden answers, separate judges per question type, and tracking across model and prompt revisions.

## 13. Interface

**Primary**: Streamlit single-file app (`streamlit_app.py`). URL input at top, chat thread below, collapsible reasoning trace on each response. Runs locally with `streamlit run streamlit_app.py`. No deployment needed for the demo.

**API**: FastAPI at `/chat` accepting `{url, question, session_id}`. The same shape Streamlit calls into; reusable from any other client.

**Fallback**: CLI (`python -m healf_agent.cli <url> "<question>" --trace`) for scripted testing and the eval harness.

## 14. File structure

```
healf-agent/
├── README.md
├── PRD.md
├── pyproject.toml
├── .env.example
├── healf_agent/
│   ├── __init__.py
│   ├── orchestrator.py        # Agent loop, system prompt, tool registry
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── navigate.py        # fetch_product_data (JSON-LD)
│   │   ├── ingest.py          # structure_pdp
│   │   ├── evaluate.py        # evaluate_pdp
│   │   ├── respond.py         # compose_response
│   │   └── peers.py           # compare_to_category_peers
│   ├── schemas.py             # Pydantic models (the contract)
│   ├── cache.py               # In-memory session cache
│   ├── api.py                 # FastAPI app
│   └── cli.py                 # CLI entry point
├── data/
│   └── healf_standards.md     # Grounding document
├── tests/
│   └── evals.py               # Eval harness
├── examples/
│   └── example_outputs.md     # Verbatim outputs for the 8 cases
├── streamlit_app.py
└── scripts/
    └── build_standards.py     # Optional: regenerate the standards doc
```

## 15. Build sequence (5 hours)

| Hour | Activity | Exit criterion |
|---|---|---|
| 1 | Reconnaissance + scaffold. Validate extraction surface (JSON-LD path confirmed, Shopify JSON / `__NEXT_DATA__` ruled out). Read 8 top PDPs, draft `healf_standards.md`. Pydantic schemas locked. | One target URL extracts cleanly into `RawShopifyProduct` |
| 2 | Navigate + Ingest tools. Happy path end-to-end on one URL. | `fetch_product_data` + `structure_pdp` produce a valid `StructuredPDP` |
| 3 | Evaluate + Act + orchestrator loop. System prompts written. Reasoning trace wired. | All three example questions answer end-to-end via CLI |
| 4 | Peer benchmark tool (extractor + MVP short-circuit). Streamlit UI. Eval harness skeleton with 3 tests. | Browser demo works; `tests/evals.py` runs 3 cases |
| 5 | Polish. Expand eval harness to 8 cases, capture verbatim outputs. README + PRD finalisation. Push to GitHub. | All 8 cases captured; submission ready |

This is a single-developer plan. Hours are notional units of focused work, not wall-clock hours.

## 16. Roadmap (3-month view)

**Month 1, depth on existing capabilities**
- Review intelligence: fetch full review corpus, cluster by theme, surface common complaints and unmet claims
- Ingredient intelligence: cross-reference with RDA databases and published evidence; flag dosage claims
- Image vision: evaluate image quality, count, and category (lifestyle vs packshot vs ingredient detail) against peers
- DOM-level extraction for the long-form description, "Why Brand is Healf" editorial section, full image gallery, and per-variant ingredients
- Peer collection extractor (replaces the MVP short-circuit in 5.5)

**Month 2, batch and write-back**
- Batch mode: evaluate every PDP in a collection, output a ranked improvement backlog
- Shopify admin write-back: push improvements as draft metafield updates for editor review
- Publish-time gating: alert when a new product's PDP falls below standards before it goes live

**Month 3, functional colleague**
- Slack integration: `/healf-audit <url>` with conversational follow-ups in thread
- Proactive digests: weekly summary of top improvement opportunities, ranked by estimated revenue impact
- Calendar awareness: auto-audit products flagged for upcoming campaigns
- Memory layer: agent learns which recommendations get acted on, refines scoring over time

## 17. Production considerations

- **Prompt injection** hardened in two layers: domain validation at the URL boundary, untrusted-content guard in the orchestrator system prompt
- **Rate limiting**: outbound fetches capped and cached per session; in production, a shared Redis cache with 1-hour TTL on product data and 24-hour TTL on collection data
- **Cost**: ~$0.02–0.05 per question with Sonnet 4.5; batch mode benefits heavily from peer data caching since peers don't change between audits in the same collection
- **Observability**: every tool call is logged with structured JSON (name, args summary, duration, return summary); feeds straight into Datadog or Honeycomb in production
- **Failure modes**: the agent never fails silently. It either returns an answer or an explicit explanation of what went wrong and what data it couldn't access. The reasoning trace makes the failure mode inspectable
- **Model flexibility**: the orchestrator model is read from `HEALF_AGENT_MODEL`. Default is Sonnet 4.5; Opus 4.x for harder evaluations, Haiku 4.5 for batch cost optimisation
- **Schema validation at the tool boundary**: a known transient issue where the orchestrator occasionally passes a `StructuredPDP` dict missing the `raw` field on its first call; the agent recovers automatically on retry. Tightening tool input schemas is on the next-iteration list

## 18. Success criteria

The submission is strong if a reviewer reading the README in 10 minutes can answer:

1. What does it do? (one sentence)
2. Why is this approach better than alternatives? (the corpus-grounded thesis)
3. What would I add next? (the 3-month roadmap)
4. Can I trust the evaluation capability? (the eval harness + verbatim example outputs)
5. Would I hire this person? (the scoping discipline, the framing, the quality of the work itself)

If all five answers are clear in 10 minutes, the submission has done its job.
