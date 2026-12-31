# Search Console

The offline tool expects query/page pairs, not separate query-only and page-only exports.
Save a CSV with these columns: query,page,clicks,impressions,position.
Position is the Search Console average position and CTR is calculated from observed clicks
and impressions. For query/page duplicates, position is impression-weighted.
Data is limited to the first 2,000 input rows.

```bash
seoscore gsc-csv examples/sample_gsc_rows.csv
```

Optional API mode

1. Enable the Search Console API in a Google Cloud project.
2. Obtain an OAuth access token for your own authorized Search Console property using
   the scope `https://www.googleapis.com/auth/webmasters.readonly`.
   Use a trusted OAuth workflow; do not paste credentials into a chat or source file.
3. Set the local environment variables (PowerShell example):
   ```powershell
   $env:SEOSCORE_GSC_ACCESS_TOKEN = Read-Host "Short-lived read-only access token"
   $env:SEOSCORE_GSC_PROPERTIES = "sc-domain:example.com"
   .\.venv\Scripts\python.exe -m seoscore_mcp.cli gsc "sc-domain:example.com" 2026-11-01 2026-11-30
   Remove-Item Env:SEOSCORE_GSC_ACCESS_TOKEN
   ```
   The prompt may display input as you type; use a trusted private local terminal. Do not save
   the token to command history or commit it. Multiple properties may be separated with commas.
4. For MCP, pass these settings through the client's private environment configuration or launch
   the client/server with the variables available. No credential is passed as a tool argument.

Official API reference:
https://developers.google.com/webmaster-tools/v1/searchanalytics/query

The request uses the fixed Google API endpoint and query/page dimensions and returns up to 1,000
rows. Google determines available top rows; sampling, privacy restrictions and data latency apply.
This implementation has mock API coverage only; a real OAuth-authorized account was not used.
No OAuth token acquisition or refresh is implemented. If a token expires, replace it locally.
