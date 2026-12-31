# Examples

The sample CSV and sample report use invented fixture values and example domains.
They demonstrate the report format only. Do not pass them off as actual client data.

Run the offline GSC analysis:
`seoscore gsc-csv examples/sample_gsc_rows.csv`

Run a fresh public audit against a site you are authorized to test:
`seoscore report https://example.com/ --max-pages 3 --output my-report.md`
