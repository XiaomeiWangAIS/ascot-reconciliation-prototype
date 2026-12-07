# Run monthly AIC reconciliation

## Files needed

- The monthly Resource Pro Cash workbook, named `<Month> <Year> Resource Pro Cash.xlsx`.
- The complete Concur source workbook in the accepted source format.
- The complete State Payments source workbook in the accepted source format.

The manually separated IMS gold workbooks are validation fixtures; do not supply them.

## Command

From the project directory, using Python with the project dependencies installed:

```bash
python -m ascot.reconcile_aic \
  --resource-pro "data/raw/August 2026 Resource Pro Cash.xlsx" \
  --concur "data/raw/August Concur.xlsx" \
  --period 2026-08 \
  --state-payments "data/raw/August State Payments.xlsx"
```

Use the actual source filenames. Relative and absolute paths are accepted. Existing source-format restrictions still apply; renaming a file does not convert its format. In the project's virtual environment, use `.venv/bin/python` in place of `python`.

## Output

The command creates `August 2026 Resource Pro Cash_concur_state.xlsx` beside the Resource Pro input. To choose another directory, add `--output-dir "output"`.

The original workbook stays unchanged. The output retains its worksheets and IMS layout, adds one `unverified` column, and inserts the accepted Concur and State Payments backup rows immediately after IMS. Outstanding transactions are deferred with blank flags. The terminal shows the period, counts and output path; detailed run artifacts are stored in the output directory's `internal` folder.

An existing output causes a clear error. Move the previous output or choose a different output directory before rerunning. Invalid inputs stop the run without publishing a partial workpaper.

## What to do next

Open the output's IMS sheet and filter the `unverified` column for `unverified` to identify transactions requiring human review.

Native Concur requires `--period YYYY-MM` to assert its source snapshot period. See [production input boundaries and bank-control snapshots](PRODUCTION_INPUT_HARDENING.md).
