# Release verification

Release branch `round1-enhancement`. The application code under verification was
`523de30`. Release preparation changed documentation only.

## Gemini authentication and calculation

The release check loaded the effective credential from the ignored `.env` via
`GEMINI_API_KEY`. The shell did not override either key alias, and the process had
no Vertex AI or endpoint override. The provider adapter, model configuration
code, and dependency definitions matched the pre-enhancement revision. The model
matched the successful December 7 run, `gemini-3.5-flash-lite`.

The sandboxed, non-generation model metadata probe failed to connect. The
network-authorized check used the same credential with the Gemini Developer API,
a 20-second deadline and one SDK attempt per operation. The metadata request
authenticated, confirmed `generateContent` was advertised, and took 3,094.020 ms.
The cause of the earlier provider rejection could not be established from the
available evidence. No credential, provider configuration, or model change was
needed.

A single generation request processed synthetic documents with an unstructured
Fenridge quotation. The control with model assistance disabled returned no
supplier. Gemini's extraction supplied a USD 80.50 unit price validated against
the source clause. Bid leveling calculated USD 161.00 for two units, and the
workflow recommended `SYN-SUP-FEN` for human review. Model validation and the
workflow both passed.

| Measurement | Observed |
|---|---:|
| Generation requests | 1 |
| Retries | 0 |
| Input tokens | 191 |
| Output tokens | 584 |
| Estimated cost at configured rates | USD 0.001517 |
| Model-assisted extraction plus workflow latency | 2,994.271 ms |

## Deterministic release checks

- Pytest passed 168/168 with one third-party OpenTelemetry deprecation warning.
- Ruff lint and formatting passed. Pip reported no broken requirements.
- The documented module commands served FastAPI health and API documentation
  and the Gradio reviewer page, all with HTTP 200. With the exact demo files,
  reviewer callbacks rendered `SYN-SUP-FEN` for the baseline and
  `SYN-SUP-LARK` after the Fenridge lead-time change. The evaluation tab returned
  58 check rows. The external MCP client discovered seven tools and returned
  `SUP-COBALT` and `SYN-SUP-FEN` for its bundled and uploaded runs.
- The enhancement history scan checked changed blobs and commit messages against
  recognizable credential patterns and exact configured credential values without
  printing them. The six implementation commits contained no detected credentials
  or unintended credential, database, archive, or binary files. The procurement
  fixture additions are labeled synthetic. The scan is pattern-based.
- The [held-out Markdown report](evaluation-report.md) and [JSON report](evaluation-report.json)
  record eight of eight correct recommendations, nine of nine correct source
  citations and three of three safe abstentions. All ten metric groups, nine
  scenario outcomes and local report links matched the regenerated evidence.
  Latency is a per-run local measurement.
- Docker's engine pipe was unavailable. Runtime verification was skipped.
  External Langfuse export and direct Kaya Amber integration remain unverified.

Use the [timed demo](../DEMO_SCRIPT.md) to prepare the seven synthetic source
files, demonstrate the recommendation change in Gradio, and run both assessments
through the external MCP client.
