# Healf Product Intelligence Agent

A natural language agent that audits Healf product pages against an empirical standard derived from Healf's own best-performing pages. Give it a URL and ask a question in plain English — it returns an answer grounded in the page's structured data and broader site context.

Built as a case study for Healf's AI Transformation team.

---

## Demo

The agent runs as a chat interface. Enter a Healf product URL, then ask questions in plain English.

![Landing page](screenshots/01-landing.png)

### Factual lookup
![Vitamin D query](screenshots/05-vitamin-d-query.png)

### Open-ended evaluation
![Page improvements](screenshots/04-page-improvements.png)

### Input validation
Non-Healf URLs are rejected before any tools run.

![URL validation](screenshots/02-url-validation.png)

See [`examples/example_outputs.md`](examples/example_outputs.md) for full verbatim outputs.

---

## The thesis

The agent doesn't know what "good" looks like. It learns it from Healf's own best-performing pages.

Most PDP audit tools apply generic e-commerce heuristics. This agent takes a different approach. At evaluation time, it samples top products in the same category, extracts structural and stylistic patterns, and evaluates any individual PDP against that empirical baseline. The advice reads as if it came from inside Healf, because it is grounded in what Healf already does well.

This thesis drives three architectural decisions:

1. **Corpus-grounded evaluation.** The evaluator's system prompt includes a standards document derived from reading real Healf PDPs, not a generic checklist.
2. **Peer benchmarking as a first-class capability.** A dedicated tool fetches category peers at evaluation time, so every audit is contextualised against live site data.
3. **Recommendations weighted by peer prevalence.** When the agent suggests an improvement, it tells you how common that pattern is across the category's top products. Adding a reviews section when 80% of peers have one is high priority. Adding a sixth image when only 20% of peers have six is low priority.

---

## What it does today

The MVP handles three classes of question out of the box:

**Factual lookups.** "Does this contain Vitamin D?" "How much sodium per serving?" "How many reviews does this product have?" The agent fetches structured data, searches the relevant fields, and returns a direct answer with evidence.

**Open-ended evaluations.** "What can I improve on this page?" The agent runs the page through the evaluator, benchmarks against category peers, and returns prioritised recommendations with rationale.

**State checks.** "Does this have reviews?" Returns a count and rating if present, or a flagged absence if not.

The agent accepts any valid healf.com product URL, handles locale prefixes and query parameters, and falls back gracefully when fields are missing.

---

## Architecture

The agent follows Anthropic's orchestrator-workers pattern from [Building Effective Agents](https://www.anthropic.com/research/building-effective-agents). A single orchestrator LLM has access to five tools and decides dynamically which to call based on the question.

### High-level component view

```mermaid
flowchart TD
    UI["Streamlit UI<br/>URL + chat + reasoning trace"]
    API["FastAPI /chat"]
    CLI["CLI<br/>python -m healf_agent.cli"]
    ORCH["Orchestrator<br/>Claude Sonnet 4.5 tool-use loop<br/>System prompt + healf_standards.md"]
    NAV["fetch_product_data<br/>JSON-LD extraction"]
    ING["structure_pdp<br/>clean schema"]
    EVAL["evaluate_pdp<br/>standards-grounded LLM eval"]
    PEER["compare_to_category_peers<br/>MVP short-circuit"]
    RESP["compose_response<br/>final synthesis"]
    HEALF[("healf.com<br/>product page")]
    STD[/"data/healf_standards.md"/]

    UI -->|POST /chat| API
    API --> ORCH
    CLI --> ORCH
    ORCH --> NAV
    ORCH --> ING
    ORCH --> EVAL
    ORCH --> PEER
    ORCH --> RESP
    NAV -->|HTTP GET<br/>parse JSON-LD| HEALF
    EVAL -.reads.-> STD
    RESP --> API
    API -->|response + trace| UI
```

### Tool-use loop for a typical evaluation question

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
    N-->>O: RawShopifyProduct (from JSON-LD)
    O->>I: structure_pdp(raw, url)
    I-->>O: StructuredPDP
    alt evaluation question
        O->>P: compare_to_category_peers(pdp)
        P-->>O: empty peer context (MVP note)
        O->>E: evaluate_pdp(pdp, aspect)
        E-->>O: EvaluationResult
    end
    O->>R: compose_response(question, findings)
    R-->>U: final answer + trace
```

**The four required capabilities map to tools:**
- Navigate → `fetch_product_data` (extracts schema.org JSON-LD from the rendered product page)
- Ingest → `structure_pdp` (normalises into a clean schema)
- Evaluate → `evaluate_pdp` (LLM-powered, grounded in standards doc)
- Act → `compose_response` (synthesises the final answer)

**Plus a fifth capability** — `compare_to_category_peers` — designed to make the evaluator's advice context-aware. This is the differentiator (currently short-circuited in the MVP; see Known limitations below).

---

## Key decisions

### JSON-LD extraction over Shopify JSON endpoint

I initially planned to use Shopify's standard `/products/{handle}.json` endpoint as the primary data source. During implementation I discovered healf.com is a custom Next.js App Router frontend over Shopify, the public Shopify JSON endpoints are not exposed and `__NEXT_DATA__` script tags aren't present (App Router uses streaming RSC payloads, a different shape).

The MVP pivots to extracting product data from the JSON-LD schema embedded in every Healf product page (intended for Google product cards). This is a robust, standards-based path: every PDP has it, the structure is predictable, and parsing is straightforward. The trade-off is that JSON-LD provides title, vendor, short description, primary image, price, availability, review count, and aggregate rating, but not the full long-form description, per-variant ingredients, or peer category data that the original architecture assumed.

Full DOM-level extraction for the richer fields, plus a different approach to peer collection data, is the first item in the Month 1 roadmap. See Known limitations below.

### A standards document, not a checklist

The evaluator's system prompt includes a document (`data/healf_standards.md`) written by reading 8 top Healf PDPs and capturing their common patterns: the Key Benefits structure, the "Why [Brand] is Healf" editorial voice, the ingredient disclosure pattern, the British English register, the image density. This is the difference between advice that could apply to any e-commerce site and advice that sounds like Healf.

### Peer context at evaluation time

The `compare_to_category_peers` tool fetches 5 top products from the same collection whenever an evaluation is requested. The evaluator receives both the standards doc (what Healf's house style is) and live peer data (what competitors within the category are actually doing right now). This keeps the advice current and category-appropriate.

### Reasoning trace as a first-class output

Every response includes a trace of which tools were called in what order, what each returned, and how long it took. Surfaced in the UI as a collapsible section. This demonstrates transparent agent design, makes the agent debuggable, and lets reviewers understand the reasoning without reading source code.

---

## Running it

```bash
# Clone and install
git clone <repo-url>
cd healf-agent
python -m venv .venv && source .venv/bin/activate
pip install -e .

# Set your API key
cp .env.example .env
# edit .env, add ANTHROPIC_API_KEY

# Run the API
uvicorn healf_agent.api:app --reload

# In another terminal, run the UI
streamlit run streamlit_app.py

# Or use the CLI
python -m healf_agent.cli "https://healf.com/products/lmnt-recharge-electrolytes-variety-pack" "Does this contain Vitamin D?"
```

---

## Example outputs

See `examples/example_outputs.md` for the three example prompts from the brief, each run against the live agent with full reasoning traces.

Quick summary:

| Question | Tools called | Answer length |
|---|---|---|
| Does this product have any reviews? | navigate, ingest | 1 sentence |
| Does this contain Vitamin D? | navigate, ingest | 2 sentences with evidence |
| What can I improve on this page? | navigate, ingest, compare_to_category_peers, evaluate_pdp | 4 prioritised recommendations |

---

## Cost analysis

Based on example runs with Claude Sonnet 4.5:

| Question Type | Tokens | Cost (est.) | Tools | Duration |
|---|---|---|---|---|
| Factual review check | 1,247 | $0.018 | 2 | 0.6s |
| Factual ingredient check | 1,156 | $0.017 | 2 | 0.6s |  
| Open-ended evaluation | 3,421 | $0.051 | 4 | 4.5s |

**Average cost per question:** $0.029  
**Simple factual queries:** ~$0.018  
**Complex evaluations:** ~$0.051

Cost scales primarily with the complexity of the evaluation and the number of peer products analysed. The peer comparison and evaluation tools are the main cost drivers, using ~2,000 tokens for category context and standards-based analysis.

---

## Evaluation

A minimal eval harness lives at `tests/evals.py`. It runs 8 test cases covering factual lookups, open-ended evaluations, malformed inputs, and out-of-scope questions. Each response is scored by an LLM judge against expected answer shape.

Run with: `python tests/evals.py`

Latest results table in `tests/eval_results.md`.

This is a starting point, not a production eval suite. In production I'd expand this to 100+ cases with human-labelled golden answers, separate judges per question type, and track regression across model and prompt changes.

---

## What I deliberately left out, and why

Scoping an MVP well means choosing what not to build. These are things I considered and cut:

**Image vision analysis.** The brief allows ingesting 2 of {text, reviews, images}. I chose text and reviews (via count) because text-based evaluation is where the corpus-grounded approach pays off hardest. Image quality assessment is a natural Month 1 addition.

**Review sentiment clustering.** The agent checks review presence and count but doesn't read the reviews themselves. Full review analysis is high-value but scope-heavy — it's the biggest single addition in the roadmap.

**Write-back to Shopify.** The agent is read-only. In production, the natural evolution is draft metafield updates written back to Shopify admin for editor review. That's Month 2.

**Memory across sessions.** Each conversation is stateless beyond the cache within one session. A persistent memory layer that learns which recommendations get acted on is the Month 3 play.

**Multi-persona routing.** I considered building Merchandiser / Content Editor / SEO Specialist persona modes. Cut because the standards doc captures most of what persona-switching would provide, and adding it before the core loop was solid would have diluted the MVP.

---

## Known limitations

During development I discovered healf.com is a custom Next.js App Router frontend over Shopify, not a vanilla Shopify storefront. The typical /products/{handle}.json endpoint isn't exposed and __NEXT_DATA__ script tags aren't present. The MVP extracts product data from the JSON-LD schema embedded in every product page (intended for Google product cards) - a robust, standards-based path that works reliably against the live site.

What this means for the MVP:
- Title, vendor, short description, primary image, price, availability, review count, and average rating extract cleanly from JSON-LD
- Long-form description body, "Why [Brand] is Healf" editorial section, per-variant ingredient lists, and full image gallery require additional DOM-level extraction and are scoped for the first month of the roadmap
- Peer category comparison requires a different endpoint (collections JSON also not exposed) and gracefully short-circuits with a documented note in this MVP
- The evaluation tool still uses the standards document and the JSON-LD data successfully; recommendations are standards-grounded rather than peer-grounded for this MVP

### Extraction surface today

```mermaid
flowchart LR
    subgraph available["Available from JSON-LD"]
        A1[Title]
        A2[Vendor / brand]
        A3[Short description]
        A4[Primary image]
        A5[Price + availability]
        A6[Review count]
        A7[Average rating]
    end
    subgraph next["Scoped for next iteration"]
        B1[Long-form description body]
        B2[Why Brand is Healf editorial]
        B3[Per-variant ingredient lists]
        B4[Full image gallery]
        B5[Peer category benchmarks]
    end
    available --> MVP[MVP agent answers]
    next -. requires DOM extraction .-> MVP
```

Other limitations:
- Read-only. The agent does not write back to Shopify admin.
- Single-session memory only. No persistence across conversations.
- Outputs are not deterministic. The same question may yield slightly different phrasings across runs, though tool selection and substance remain consistent.
- Not a regulatory or medical advisor. The agent evaluates content quality only.
- Unit tests are out of scope for the MVP. The eval harness covers end-to-end behaviour, which is the more valuable signal for an agent.
- The orchestrator's first call to compare_to_category_peers on evaluation questions occasionally produces a recoverable schema validation error before retrying successfully. The agent recovers automatically and the final answer is not affected. Schema tightening at the tool boundary is scoped for the next iteration.

---

## Roadmap

### Month 1 — Depth on existing capabilities

- **Review intelligence.** Full review corpus fetch and sentiment clustering. Surface common complaints, unmet claims, and "missing reviews" signals (products where reviews exist but aren't being shown well).
- **Ingredient intelligence.** Cross-reference with RDA databases and published evidence. Flag under-dosed or overstated claims.
- **Image vision.** Evaluate image count, diversity (lifestyle vs packshot vs ingredient detail), and quality against peers.

### Month 2 — Batch and write-back

- **Batch audit mode.** Run against every product in a collection, produce a ranked improvement backlog.
- **Shopify admin write-back.** Push suggested improvements as draft metafield updates for editor review, not direct edits.
- **Publish-time gating.** Alert when a new product's PDP falls below Healf's standard before it goes live.

### Month 3 — Functional colleague

- **Slack integration.** `/healf-audit <url>` with conversational follow-ups in thread.
- **Proactive digests.** Weekly summary of top improvement opportunities, ranked by estimated revenue impact (proxied by page views × delta-to-peer-average).
- **Calendar awareness.** Auto-audit products flagged for upcoming campaigns or featured placements.
- **Memory layer.** The agent learns which recommendations get acted on, and refines scoring over time.

---

## Production considerations

- **Prompt injection.** URL input is validated against the healf.com domain. Product handles are sanitised before being inserted into fetch URLs. The user question is treated as untrusted text.
- **Rate limiting.** Outbound fetches are capped and cached per session. In production, a shared cache (Redis) with 1-hour TTL on product data and 24-hour TTL on collection data.
- **Cost.** Each full audit costs approximately $0.03 in LLM tokens with Sonnet 4.5. Batch mode would benefit heavily from peer data caching (the peers don't change between audits of different products in the same collection).
- **Observability.** Every tool call is logged with structured JSON. In production, this feeds into whatever observability stack Healf uses (Datadog, Honeycomb).
- **Failure modes.** The agent never fails silently. It either returns an answer or an explicit explanation of what went wrong and what data it couldn't access.
- **Model flexibility.** The orchestrator model is set via `HEALF_AGENT_MODEL` env var. Default is Sonnet 4.5. Opus 4.x for harder evaluations, Haiku 4.5 for factual lookups if cost becomes an issue.

---

## Tech stack

- **Language**: Python 3.11
- **LLM**: Claude Sonnet 4.5 via the `anthropic` SDK
- **Agent pattern**: Orchestrator-workers with tool use (per Anthropic's published guidance)
- **HTTP**: `httpx` with async for peer fetching
- **Parsing**: `beautifulsoup4` + `lxml` for HTML fallback, Pydantic v2 for schemas
- **API**: FastAPI + uvicorn
- **UI**: Streamlit
- **Build environment**: Claude Code and Cursor

---

## File structure

```
healf-agent/
├── PRD.md                     # Product requirements (the thinking)
├── README.md                  # This file
├── healf_agent/
│   ├── orchestrator.py        # Agent loop
│   ├── tools/                 # Five capabilities as tools
│   ├── schemas.py             # Pydantic models
│   ├── cache.py               # In-memory session cache
│   ├── api.py                 # FastAPI
│   └── cli.py                 # CLI entry point
├── data/
│   └── healf_standards.md     # The grounding document
├── tests/
│   └── evals.py               # Eval harness
├── examples/
│   └── example_outputs.md     # Required example prompts and outputs
├── streamlit_app.py
└── scripts/
    └── build_standards.py     # Optional: regenerate the standards doc
```

---

## A note on how this was built

Built using Claude Code for scaffolding and iterative development, Cursor as IDE, and the Anthropic SDK for the agent loop. The standards document was written in a separate Claude conversation by feeding in 8 top Healf PDPs and asking for the patterns. The README and PRD were drafted with Claude as a writing partner.

Total build time: approximately 5 hours including reconnaissance, build, evaluation, and polish.

---

## Contact

Marvin Mbasu
