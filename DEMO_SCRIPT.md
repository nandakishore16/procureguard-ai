# ProcureGuard AI demo

The presentation runs approximately 4 minutes 30 seconds. Prepare the files and start Gradio before the timer. All inputs use fictional suppliers and synthetic data.

## Prepare in PowerShell

From the repository root, after installing the project:

```powershell
$fixture = Get-Content -Raw datasets/synthetic/evaluation-holdout/synthetic-holdout.json | ConvertFrom-Json
foreach ($scenario in @('baseline', 'delayed-fenridge')) {
    $demoDir = New-Item -ItemType Directory -Force "artifacts/release-demo/$scenario"
    foreach ($source in $fixture.sources.PSObject.Properties) {
        $content = $source.Value
        if ($scenario -eq 'delayed-fenridge' -and $source.Name -eq 'synthetic-quotation-fen.txt') {
            $content = $content.Replace('Delivery: 4 weeks', 'Delivery: 12 weeks')
        }
        [IO.File]::WriteAllText((Join-Path $demoDir.FullName $source.Name), $content)
    }
}
.\.venv\Scripts\python.exe -m procureguard.ui
```

Open **http://127.0.0.1:7860**. Each scenario directory should contain exactly these seven files:

- `synthetic-rfq.txt`
- `synthetic-specification.txt`
- `synthetic-schedule.txt`
- `synthetic-quotation-fen.txt`
- `synthetic-quotation-lark.txt`
- `synthetic-submittal-fen.txt`
- `synthetic-submittal-lark.txt`

Keep the scenario folders separate. The delayed scenario changes only the lead-time line in the Fenridge quotation.

## Run of show

| Time | Demo |
|---|---|
| 0:00–0:20 | Explain that ProcureGuard reconciles supplier documents and recommends a supplier for human review. All actions are advisory. |
| 0:20–1:15 | In **Assessment**, leave **Custom procurement pack JSON** blank and keep **Use Gemini-assisted extraction** off. Add all seven files from `artifacts/release-demo/baseline` under **Upload procurement documents**. Click **Preview extraction / missing information** and confirm `ok`. Click **Run LangGraph assessment**. Show Fenridge, `SYN-SUP-FEN`, and its USD 161.00 evaluated total in **Bid Analysis**. Larkhaven totals USD 200.50. |
| 1:15–2:05 | Clear the file selection and upload all seven files from `delayed-fenridge`. Preview and rerun. Larkhaven, `SYN-SUP-LARK`, is now recommended. Open **Compliance & Risk** and show Fenridge's delivery variance. In **Evidence & Human Review**, show the `late_delivery` row and its `corrective_action` in **Escalations (blocking/non-blocking)**. The **Evidence index JSON** resolves the cited source. |
| 2:05–2:50 | Clear the uploads, select `dc-electrical-01`, check **Include product discovery**, set category to `ups` and paste `{"rating_kva": ">=500"}` into **Mandatory attributes (JSON)**. Run the assessment and open **Compliance & Risk → Catalog technical suitability**. Point to the suitability, constraint status and evidence columns. |
| 2:50–3:35 | In a second PowerShell terminal, run the MCP demo command below. Show the seven discovered tools and both recommendations returned over stdio. |
| 3:35–4:30 | Open **Evaluation** and click **Run evaluation suite**. Show **Evaluation summary** and **Scenario results** with expected and actual outcomes. Close on the two recommendations driven by the document change and the human review requirement. |

## MCP and API commands

The one MCP client command runs both modes sequentially. It starts its own stdio server and ingests the uploaded example from the same synthetic fixture.

```powershell
.\.venv\Scripts\python.exe scripts/mcp_client_demo.py
```

The `BUNDLED SYNTHETIC DATASET` call uses `dataset_id=dc-electrical-01` and recommends `SUP-COBALT`. The `INGESTED SYNTHETIC UPLOADS` call passes seven ingested document records and recommends `SYN-SUP-FEN`.

For the REST API, use a separate terminal:

```powershell
.\.venv\Scripts\python.exe -m procureguard
```

Open **http://127.0.0.1:8000/docs**, or check **http://127.0.0.1:8000/health**. See the [held-out evaluation report](docs/evaluation-report.md) for denominators and local timing.
