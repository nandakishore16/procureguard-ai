# Release verification

Release branch `round1-enhancement`. The local release verification used application
revision `523de30`. The Docker follow-up used the same Python application with the
container configuration fixes described below.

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
- External Langfuse export and direct Kaya Amber integration remain unverified.

Use the [timed demo](../DEMO_SCRIPT.md) to prepare the seven synthetic source
files, demonstrate the recommendation change in Gradio, and run both assessments
through the external MCP client.

## Docker runtime verification

Docker Desktop Engine 29.8.0 and Compose v5.5.1 ran Linux x86-64 containers.
Ports 8000 and 7860 had no existing listeners before the stack started.
Compose built the shared `procureguard-ai:local` image
(`sha256:7eb19e1c18c92d733d9da7c2c72ce8bec6ccabbfd4ce41b98760efaf19ff88cc`) and started the isolated
`procureguard-release` project.

Gradio previously inherited the API health probe on port 8000. Compose now
uses the standard Gradio entry point and probes its own configuration endpoint
on port 7860. The image includes the generated evaluation JSON so the reviewer
can display the recorded regression metrics. Both services run as UID 10001.

| Runtime check | Observed result |
|---|---|
| API container health | Healthy before and after recreation |
| Gradio container health | Healthy before and after recreation |
| FastAPI `GET /health` | HTTP 200, Gemini disabled |
| Gradio `GET /` and `GET /config` | HTTP 200 and 200, Assessment and Evaluation tabs present |
| Bundled deterministic assessment | `docker-release-bundled-01d451f4`, status `escalated`, recommended `SUP-COBALT` for human review in 4341.482 ms |
| Uploaded-document assessment | `docker-release-upload-01d451f4`, status `ok`, recommended `SYN-SUP-FEN` for human review in 3067.799 ms |
| Runtime dependency consistency | `pip check` passed inside the API container |

The upload assessment ingested 7 synthetic text documents through
the upload endpoint and evaluated Fenridge at USD 161.00. Both runs
reported zero model calls.

Both containers were replaced while retaining `procureguard-release_procureguard_data` and
`procureguard-release_procureguard_artifacts`. The API retrieved both original run records from SQLite
after recreation. All 7 uploaded files matched their original SHA-256
hashes when read from both containers. SQLite `PRAGMA quick_check` returned
`ok` in both services.

The deterministic verification supplied blank Gemini and Langfuse credentials.
The image and running containers had no local dotenv file under `/app`.
The scan found no matching configured credentials or known credential patterns
in the image configuration, image history, container metadata, inspected HTTP
responses, or 30 captured service log lines across both starts. The
inspected logs contained no exception tracebacks or error entries.

The [Docker startup instructions](../README.md#docker-startup) describe how to
run the stack. The smoke-test project remained running and healthy at the end
of verification.
