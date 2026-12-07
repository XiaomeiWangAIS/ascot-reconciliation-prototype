# Hard-coding and generalization audit

Audit date: 2026-10-28. Audit only: no production code, matchers, sanitizers, gold labels or tests modified; no commit/merge. Risk is about monthly operation, not whether a deterministic rule is aesthetically generic.

## Decision and counts

**5 HIGH findings (4 in active operational paths, 1 in an isolated legacy executable); 14 MEDIUM findings.** Findings count distinct assumptions, not repeated literal occurrences. These are not 19 July-specific matcher exceptions: several are configuration or boundary-validation risks. The tables label legitimate rules separately.

**The system is not ready for an unconditional unattended new-month run across the whole requested scope.** The narrow `ascot.reconcile_aic` AIC Concur/State workflow can process August without changing matchers when input schemas, Windows date epoch, naming and source-period assertions remain valid; synthetic August end-to-end tests pass. This does not qualify arbitrary August exports or the separate WF/Previous-Day controls. No August production source has been validated in this audit. Previous-Day year discovery blocks 2027, not August 2026. Historical QA scripts must not be used as a universal August gate.

No active production dependency on July IMS IDs, July support counts, manually separated gold workbooks, or diagnostic CSV/JSON was found. No active source path under `/workspaces/...` was found. The root legacy `ims_verify.py` DOES contain absolute user paths and July fixtures; it is outside the current import graph and should not be executed as the approved matcher.

## Scope and entrypoints

Inspected all 31 `src/ascot/*.py` modules, `ascot/__init__.py`, root `ims_verify.py`, and production-facing test modules. Reviewed full executable logic of relevant parsing/control functions using AST/source reads, with repository-wide literal, filename, path, numeric/ID and header/position searches; comment/docstring history was separated from conditions.

- Active monthly chain: `reconcile_aic` → `aic_source_workbooks` / `run_aic_workpaper` → IMS sanitizer, Concur adapter and State sanitizer → `route_ims_evidence` → `verify_ims_transactions` → `concur_evidence` → `concur_payments` / `verify_ims_sun`; State residual → `verify_state_payments` / `state_payments_state`; assembly → `assemble_aic_workpaper`, `aic_xlsx_parts`, `qa_aic_workpaper`, `verification_records`.
- Separate operational controls: `sanitize_aic_wf`, `sanitize_previous_day`, `extract_aic_wf_legacy_categories`, `reconcile_previous_day_to_wf`, `reconcile_current_month_ims_to_wf`. Their current commands consume repository batch/canonical paths; IMS/WF exposes `--period` and `--tolerance`, not explicit source paths. Previous-Day/WF main reads fixed canonical CSVs. **No additional raw-workbook WF/Composite or IMS/WF CLI wrappers are present in this checkout.**
- QA/inspection: `qa_aic_ims`, `qa_aic_wf`, `qa_previous_day`, `inspect_current_month_ims_wf_control`, `inspect_previous_day_wf_alignment`, `inspect_ims_sun_allocations`. The legacy category extractor imports shared XML helpers from the current-month inspector, so not everything named “inspect” is disconnected from operations.
- Prototypes/demos: `aic_cash_reconciliation`, `workflow`, `review_rejections`; these do not replace the implemented production controls. `reconcile_wf_to_composite()` uses synthetic aggregate metrics, not a Composite parser. Composite file format beyond the implemented Previous-Day export is not qualified.

## Ranked top ten

| Rank | Finding | Operational consequence |
|---|---|---|
| 1 | H1: IMS fixed Excel epoch | Silent date corruption on valid 1904-system workbook. |
| 2 | H2: native Concur period assigned, not established | Wrong-month evidence can be relabeled into the target period; guard requires source-period design, not new matching policy. |
| 3 | H3: incomplete WF required-header validation | Missing accounting fields can be accepted instead of fail-closed. |
| 4 | H4: separate controls use shared unbound canonical CSVs | Stale/mixed same-period artifacts can be mistaken for current inputs. |
| 5 | H5: obsolete root verifier with July/user paths and old rules | Accidental use runs incompatible legacy workflow; current CLI unaffected. |
| 6 | M1: State physical sheet1.xml assumption | Valid equivalent OOXML packaging rejected. |
| 7 | M2: historical QA hard-wires Jan–Jul | August operational QA fails or raises despite valid input. |
| 8 | M4: native Concur exact decorative 18-column width | Export cosmetics can invalidate structurally usable future inputs. |
| 9 | M9: WF historical fill/G positional contract | Changed workpaper presentation/control semantics need explicit profile validation. |
| 10 | M8: July-observed jurisdiction vocabulary | New states/agencies lose known-state specificity, though approved global fallback remains. |

M3 (2026-only discovery) is mandatory before year rollover, not an August code blocker. M5 (canonical Concur filename pattern) applies to Page1_1 exports; the native filename defect is fixed.

## Hard-coding inventory

Locations refer to the current working tree. A semicolon-delimited file cell groups the same assumption across modules; each H/M identifier counts once. “Configuration candidate” does not authorize changing acceptance scope or matching tolerances.

| File | Function / line | Assumption | Current value | Classification | Risk | Why | Recommended action |
|---|---|---|---|---|---|---|---|
| src/ascot/sanitize_aic_ims.py | H1 · excel_serial_to_iso:1001; sanitize_one_workbook:1597 | Excel epoch is always Windows 1900 | datetime(1899,12,30) | BRITTLE_HARDCODING | HIGH | Workbook date1904 is ignored; controlled 1904 workbook dated 2026-08-02 decodes as 2022-08-01 without rejection. | Read workbookPr date1904 and decode accordingly, or fail closed explicitly for unsupported epoch. Preserve linkage rules. |
| src/ascot/aic_source_workbooks.py | H2 · read_concur_workbook:83–96 | Native evidence belongs to caller accounting period | accounting_period copied into every native row; native Period not used as a control | BRITTLE_HARDCODING | HIGH | A July-dated native workbook is admitted as August when caller says August. This proves no independent native snapshot-period control, not that every cross-month paid date is invalid. | Require explicit source-period assertion/metadata with clear validation; do not infer accounting month from filename or impose a new paid-date matching rule. |
| src/ascot/sanitize_aic_wf.py | H3 · sanitize_workbook:939–1004 | Four of five anchors are sufficient schema validation | len(matches)>=4; no complete required-field/duplicate-field gate | BRITTLE_HARDCODING | HIGH | Controlled header omitting Credit Amt is accepted and produces a transaction with no credit_amount field. A date/account or side can likewise be absent. | Keep flexible discovery, then require every mandatory named field exactly once before interpreting transactions; reject missing/duplicate accounting fields. |
| src/ascot/reconcile_current_month_ims_to_wf.py; src/ascot/reconcile_previous_day_to_wf.py | H4 · input constants:117–170 / 134–160; main:2235 / 1921 | Controls read the intended latest canonical snapshot from shared repository CSVs | Fixed data/processed all-months CSV paths; no source-run hash contract | CONFIGURATION_CANDIDATE | HIGH | Controls can operate on an older same-period snapshot after files are edited; they do not take current source workbooks or verify a matching fresh-run receipt. This is a capability risk, not evidence that latest July ownership was cached. | Add explicit canonical input/output paths plus run/source manifest binding; refresh sanitizers before controls and reject mixed snapshots. Retain aggregate/multiset logic. |
| ims_verify.py | H5 · module paths:38–47; legacy matching functions | Standalone root script is portable/current production verifier | Absolute /mnt/user-data, /root/.claude, /home/claude July paths; fuzzy/subset legacy matcher | BRITTLE_HARDCODING | HIGH | Executable legacy script has incompatible historical rules and environment paths. It is NOT imported by current monthly CLI. Risk is accidental invocation, not contamination of current matcher. | Quarantine/deprecate entrypoint and document supported CLI; do not port its fuzzy/subset rules into production. |
| src/ascot/sanitize_state_payments.py | M1 · sanitize_workbook:97 | Visible Sheet1 is always physical OOXML sheet1.xml | archive.open("xl/worksheets/sheet1.xml") | BRITTLE_HARDCODING | MEDIUM | Valid relationship-target-only perturbation preserves visible workbook but fails; other readers already resolve relationships. | Use aic_xlsx_parts.sheet_parts/target_part to resolve actual Sheet1 part. |
| src/ascot/qa_aic_ims.py; qa_aic_wf.py; qa_previous_day.py | M2 · EXPECTED_PERIODS:124 /111 /110; EXPECTED_STRUCTURE:146; EXPECTED:130 | January–July historical acceptance is universal monthly QA | 2026-01…2026-07; exact counts/header/source rows | TEST_ONLY_FIXTURE | MEDIUM | Historical checks live in production package; August can fail period equality or dictionary lookup if these are used as operational QA. Monthly CLI does NOT invoke these; qa_aic_workpaper is dynamic. | Separate historical-baseline mode from general invariants; retain exact expectations as tests, not monthly gate. |
| src/ascot/sanitize_previous_day.py | M3 · main:2362 | Batch discovery only needs year 2026 | WF Previous*2026.xlsx | BRITTLE_HARDCODING | MEDIUM | 2027 workbooks are not discovered even though extract_accounting_period accepts other years; August 2026 is not blocked. | Remove year from discovery or accept explicit paths; keep validated period extraction. |
| src/ascot/aic_source_workbooks.py | M4 · NATIVE_HEADERS:16; read_concur_workbook:78–81 | Native workbook dimensions and decorative headings are exact schema | Single Sheet1; exactly 18 columns including blank G and blank R; CCY trailing space | BRITTLE_HARDCODING | MEDIUM | Semantically valid export can fail if unused R disappears, formatting extends columns, or harmless header whitespace changes. Paid Date G is genuinely positional because unlabeled. | Version native schema; validate exact mandatory field identity/order and G semantics; explicitly permit only verified cosmetic differences, no fuzzy accounting mapping. |
| src/ascot/sanitize_sun_jnl.py; aic_source_workbooks.py | M5 · accounting_period:47; read_concur_workbook:70–72 | Canonical Concur filename is period authority | Paid Invoices for SUN JNL <Month> <Year>.xlsx | CONFIGURATION_CANDIDATE | MEDIUM | Native basename guard is removed, but Page1_1 branch still rejects arbitrary renames. Not a July-only check; caller already knows period. | Allow explicit canonical accounting_period with existing filename derivation as fallback; validate conflicting metadata. |
| src/ascot/sanitize_aic_ims.py; sanitize_previous_day.py | M6 · sanitize_one_workbook:1640; find_header_row:706 | Header appears within small fixed prefix | First 5 XML row records / first 10 physical rows | CONFIGURATION_CANDIDATE | MEDIUM | Observed header variation is handled, including Previous-Day March row 2; a longer future preamble fails. No evidence of an existing unsupported monthly header. | Document bounds or scan meaningful preamble until unique exact header; keep ambiguity rejection. |
| src/ascot/sanitize_state_payments.py | M7 · HEADERS:24; sanitize_workbook:95–113; _decoded_row:52 | State export always has one sheet and header row 1 in positional schema | Sheet1 only; exact 15-column row including CK# trailing space and blank O | SCHEMA_CONTRACT | MEDIUM | Only one inspected State template establishes this; extra harmless tabs/whitespace/preamble fail. Required State/Company/Date/Total fields are legitimate. | Document/version exact export contract; add deterministic aliases only for demonstrated variants, parameterize sheet/header only when needed. |
| src/ascot/state_payments_state.py | M8 · OBSERVED_NAMES:14; AGENCY_PREFIXES:22; CITY_ALIASES:24; extract_state:34 | Observed jurisdiction vocabulary covers future descriptions | 13 jurisdiction names including DC; 2 agency aliases; 2 city aliases; 2 generic ambiguity labels | CONFIGURATION_CANDIDATE | MEDIUM | Controlled mapping is legitimate, but omits other states/agencies. Unknown state uses approved global stages, potentially less specific; not a fixture amount/ID exception. | Version approved mapping as data with tests; review August vocabulary; never infer state from successful amount matches or add fuzzy aliases. |
| src/ascot/extract_aic_wf_legacy_categories.py; inspect_current_month_ims_wf_control.py | M9 · extract_one_month:194; discover_wf_structure:746 | WF legacy IMS category and control amount live in fixed cells/fills | IMS legend fill, G-cell matching; anchors A/D/G; amount G; E/F sides; H ref; I description | SCHEMA_CONTRACT | MEDIUM | Explicit historical control definition is valid and fill discovered dynamically (not fixed yellow RGB), but relies on positional layout and signed G meaning. Previous-Day G is explicitly NOT stable. | Document WF-specific G contract independently of Previous-Day; validate mapped positions and amount semantics; parameterize layout only for approved alternatives. |
| src/ascot/aic_source_workbooks.py; sanitize_aic_ims.py; sanitize_aic_wf.py; sanitize_previous_day.py | M10 · monthly_identity:25; extract_accounting_period:335 /314 /371 | English workbook naming establishes month/year | <Month> <Year> Resource Pro Cash.xlsx; Previous-Day Month Year token | CONFIGURATION_CANDIDATE | MEDIUM | Reasonable existing input contract, not July overfit; arbitrary IMS renames fail and month is not independently proved by transaction dates. %B uses process locale. | Retain as documented default; add explicit --period for renamed sources with conflict checks and deterministic month map if needed. |
| src/ascot/verify_ims_sun.py; aic_source_workbooks.py; sanitize_previous_day.py; reconcile_previous_day_to_wf.py | M11 · AIC_ACCOUNT:22; native scope:85; account constants:210 /172 | Same AIC entity/account identifiers across modules | AIC; AIC Disbursements (2693); SUN 13012085; WF [bank account identifier withheld] | CONFIGURATION_CANDIDATE | MEDIUM | Exact business scope must remain, but duplicated identifiers can diverge on a bank/account change. These are distinct bank-system codes, not interchangeable. | Centralize one immutable AIC profile retaining source-specific code/name distinctions; no expanded acceptance without approval. |
| src/ascot/sanitize_aic_ims.py; sanitize_aic_wf.py; sanitize_previous_day.py; extract_aic_wf_legacy_categories.py; inspection helpers | M12 · module path constants and main entrypoints | Working directory and shared default paths are valid operational configuration | data/raw, data/processed; module-import mkdir; batch discovery and output names | CONFIGURATION_CANDIDATE | MEDIUM | Legacy entrypoints cannot take arbitrary user paths without Python rebinding; imports create dirs. Monthly Concur/State CLI does accept user paths, but IMS adapter starts subprocess from source checkout. | Add explicit input/output args to affected legacy commands, defer mkdir to execution; preserve defaults. Avoid arbitrary repository relocation assumptions in packaged deployment. |
| src/ascot/sanitize_aic_ims.py; sanitize_aic_wf.py; sanitize_previous_day.py | M13 · generated transaction IDs and batch main | Period+physical row uniquely identifies a snapshot | IMS/WF/PD-<period>-R<row>; multiple same-month input files not explicitly excluded in batch discovery | CONFIGURATION_CANDIDATE | MEDIUM | Legitimate IDs within one workbook, not historical lookups. Two same-period snapshots can collide; later verifiers reject duplicates in some paths, but provenance must not be joined solely by row ID. | Enforce one snapshot/company/period per run and bind IDs to source hash/run manifest; do not rewrite locked IDs casually. |
| src/ascot/sanitize_aic_wf.py | M14 · MAX_COLUMNS_TO_READ:108; sanitize_workbook:768 | Meaningful WF fields fit first 20 columns | max_col=20 | CONFIGURATION_CANDIDATE | MEDIUM | Performance bound is intentional for formatting tails but fields moved beyond T disappear; with weak required-field gate this compounds H3. | Validate complete field map inside supported schema width; make width a documented profile or discover actual header width safely. |
| src/ascot/aic_source_workbooks.py; verify_ims_sun.py; concur_payments.py | read_concur_workbook:58; aic_population:166; verify_payments:125 | Native filename independence | No ConcurSUNNewJuly basename predicate | SCHEMA_CONTRACT | NONE | Full source scan finds no downstream historical basename gate; identical contents rename/relocate invariant, with provenance intentionally different. | Retain tests; do not synthesize a historical source_file. |
| src/ascot/sanitize_aic_ims.py | EXPECTED_HEADERS:244; read_aic_ims_rows:836; row unpacking:1597 | IMS fixed A:M table with duplicate Description fields | 13-column schema; AIC IMS sheet | SCHEMA_CONTRACT | LOW | Observed identical Jan–Jul; positional meanings distinguish source Description E from allocation Description K and Credit G from Amount L. Generic dict-by-name would lose duplicate fields. | Keep explicit named semantic positions and version schema; do not fuzzy-match or reorder IMS adjacency-sensitive rows. |
| src/ascot/sanitize_aic_ims.py | sanitize_one_workbook:1597; parse_date_cleared:1377 | Continuation/allocation linking and lifecycle interpretation | Previous/next parent reconciled amounts; matching descriptions; existing 0.02 float tolerance | BUSINESS_RULE | NONE | Accounting evidence/physical block semantics, not fixed July row numbers. Clearing statuses retained, ambiguous linkage exposed. | Preserve locked logic; modernize only boundary validation/configuration. |
| src/ascot/sanitize_aic_wf.py; sanitize_previous_day.py | is_zba_or_sweep:503; type constants:250–266 | Deterministic ZBA/sweep classification | ZBA DEBIT/CREDIT TRANSFER; SWEEP PRINCIPAL BUY/SELL; WF subtotal boundary | BUSINESS_RULE | NONE | Controlled transaction descriptions and explicit sections; no blank-gap heuristic or monthly row cutoffs. | Keep; review new bank vocabulary as explicit controlled changes. |
| src/ascot/sanitize_previous_day.py | SOURCE_SHEET:205; EXPECTED_HEADER:224; find_header_row:706 | Previous-Day authoritative sheet and nine fields | DEP_1101_TRAN; header row detected; extra sheets ignored | SCHEMA_CONTRACT | LOW | Observed Jan–Jul vendor export contract; March variation already handled. Derives debit-credit from E/F and retains G only as source metadata. | Document supported export; approved exact sheet aliases only if new exports justify them. |
| src/ascot/sanitize_sun_jnl.py | ALIASES:25; sanitize_workbook:90 | Canonical Concur named columns with deterministic aliases | Page1_1; normalized header names; Custom 9 stripped; reordered columns supported | SCHEMA_CONTRACT | LOW | Stable business fields, no fuzzy accounting inference; unknown columns remain raw; missing optional fields reported. | Retain deterministic aliases and duplicate-field failure; document parser anchors versus matcher requirements. |
| src/ascot/concur_payments.py; concur_evidence.py; verify_ims_sun.py | reconstruct:24; verify_payments:127; aic_population:166; verify_transactions:468 | Locked parent-payment matching | Exact normalized vendor; direct first; full residual vendor/date buckets; global nonreuse; precision tolerance 0.00001 | BUSINESS_RULE | NONE | No July amounts, gold IDs, row counts, or description+amount transaction exceptions found in active matching. Historical allocation helpers remain in verifier but current facade uses payment matcher. | Keep rules; distinguish legacy helper tests from active production behavior. |
| src/ascot/verify_state_payments.py | eligibility:28; verify_state_payments:110 | State hierarchy and eligibility | Direct Debit; excludes Concur-owned/outstanding/void; exact cents; 3 stages; no subset/cross-date sums | BUSINESS_RULE | NONE | Deterministic accounting requirements explicitly locked; no gold lookup or July transaction exception. company defaults to AIC. | Keep fixed; configuration must not silently alter hierarchy or ownership. |
| src/ascot/route_ims_evidence.py | route_ims_evidence:24 | Concur first; one owner; State receives residual | Current supported IDs → residual → verify_state_payments | BUSINESS_RULE | NONE | Each run recomputes ownership from supplied sources; no historical cache or 28-gold subset. Internal verification separate from source ownership. | Preserve; maintain runtime population conservation tests. |
| src/ascot/reconcile_aic.py; run_aic_workpaper.py | validate_inputs:17; main:65; run_month:17 | Three explicit files; isolated IMS artifacts; Outstanding display defer | User path arguments; temporary validation; outstanding_review=False | BUSINESS_RULE | NONE | Reviewed current display policy and routing, not July-specific. CLI only covers Concur/State workflow, not all WF controls. | Keep; expose an explicit reviewed display option only if requested, not a matcher tweak. |
| src/ascot/aic_source_workbooks.py; assemble_aic_workpaper.py | monthly_identity:25; assemble_aic_workpaper:181 | Output naming and base workbook preservation | Derived Month/Year Resource Pro Cash_concur_state.xlsx; concur/state payments + Month; Resource Pro base | BUSINESS_RULE | NONE | Month/year dynamically derived; last meaningful IMS row and far-right flag column dynamic; accepted rows use current provenance and full source column order. | Keep; no July output basename or fixed IMS last row/column found. |
| src/ascot/assemble_aic_workpaper.py; aic_xlsx_parts.py; qa_aic_workpaper.py | assemble_aic_workpaper:181; copy_backup_sheet:113; validate_workbook:23 | Supported workbook packaging/preservation boundaries | AIC IMS default sheet; no structured IMS table; unique far-right unverified; exact-case reserved tabs; current SHA/path checks | SCHEMA_CONTRACT | LOW | Explicit fail-closed unsupported layouts; XML relationship resolver is general; 1904 backup epoch supported even though IMS sanitizer H1 is not. | Document restrictions; validate new templates; do not silently modify tables or infer old row positions. |
| src/ascot/sanitize_state_payments.py | decimal_cents:30; sanitize_workbook:81 | Component arithmetic and provenance | Total=Owed Amount+Bank Fee; cents; signed/duplicate/undated retained; hash-based source row ID | BUSINESS_RULE | NONE | 121 is current data, not hard-coded row count. Arbitrary filenames accepted; dates checked against explicit source period. | Keep; no need to introduce generic payment grouping during sanitization. |
| tests/test_native_concur_input.py; test_reconcile_aic.py; test_concur_payments.py; test_state_payments_july.py | Historical acceptance/invariance tests | July baselines, gold labels, frozen Git hashes | 190/164 rows; 114 ownership; 28/20 State benchmark; finalized-source hashes | TEST_ONLY_FIXTURE | NONE | Not imported by active matching; local-file tests may skip when data absent. Exact frozen-source tests permit only reviewed scope edit. | Keep historical regression; add separate boundary perturbation tests for issues above. Do not load test gold into production. |
| src/ascot/aic_cash_reconciliation.py; workflow.py; review_rejections.py | reconcile_wf_to_composite:393; demo:899 and synthetic episode setup | Synthetic episode controls are real monthly automation | demo_metrics; July demo period; sample vendors/amounts; synthetic LLM workflow | TEST_ONLY_FIXTURE | NONE | Explicit synthetic prototypes, not imported by monthly CLI. Composite demo does not parse bank files; Previous-Day control is implemented separately. | Document as demos; do not present synthetic Composite node as production coverage or route its conclusions into monthly output. |

## Input schemas: required contract versus observed layout

### IMS

`AIC IMS`; ordered A:M fields: `TransactionDate`, `CheckOrRef`, `Method`, `PaymentType`, source `Description`, `Debit`, `Credit`, `Date Cleared`, `Account`, `Cost Center`, allocation `Description`, ` Amount`, `Backup`. Header whitespace is stripped for comparison; the two Description columns are semantically different. Header detected within first five XML row records, not fixed to July row 1. Columns beyond M are ignored by sanitizer, while assembler preserves the base workbook and dynamically appends/reuses the review column. Main rows, inherited metadata and supplemental blocks follow physical accounting relationships. **Do not permute raw IMS rows** as an invariance test. Period derives from leading English month/year in filename. Dates currently assume 1900 epoch (H1). Amount/linkage tolerance 0.02 is a locked existing sanitizer choice, not proposed for expansion. No July row count or hard-coded parent ID gate exists.

### Concur

Native supported profile: sole `Sheet1`, header row 1; columns `Account`, `Description`, `CCY `, `Amount`, `Total Amount`, `D/C`, blank-G Paid Date, `Trans Ref`, `Period`, `T0 YOA`, `T1 Trust Fund`, `T3 Cost Center`, `LOC`, `Company`, `Bank Account Name (Custom 9)`, `Line Description`, `Payment Type`, blank-R auxiliary column. Positional G is necessary for current unlabeled schema; exact blank-R width/trailing whitespace are weakly justified cosmetics. Adapter normalizes amounts/dates, requires nonempty Paid Date and cached Amount, and filters exact AIC/bank. It does not independently establish native accounting month (H2). Exact entity/bank identity is essential because no native bank code exists; keep truthful absence.

Canonical profile: `Page1_1`, dynamically found header containing Account/Description/Amount/Paid Date; named reordered fields supported. Deterministic whitespace/case normalization and `Custom 9` suffix handling already exist. The complete recognized alias vocabulary is listed below. These are recognized fields, not all mandatory sanitizer anchors. Matcher separately needs exact entity/bank and usable parent-payment vendor/amount/date. Formulas/Excel errors in canonical detail are rejected; native formulas use existing cached values. Canonical period still derives from filename (M5), unlike native arbitrary filename support. Core matching uses normalized vendor, amount, paid-date buckets and evidence nonreuse, not every retained accounting column.

Recognized canonical header keys: `layout identifier`, `account`, `description`, `ccy`, `amount`, `d/c`, `paid date`, `trans date`, `trans ref`, `company`, `bank account name`, `bank account code`, `payment type`, `t1 trust fund`, `t3 cost center`, `t4 inter co`, `loc`, `line description`, `request total`, `tax amount`, `payment amount`, `vat amount`, `total amount`, `period`, `t0 yoa`, `t2 class`, `t5 vat`, `t6 lca`, `t8 emp`.

### State Payments

Sole `Sheet1`, row-1 ordered fields `State`, `Company`, `Date`, `Filing`, `PY/CY Expense`, `Cost Center`, `GL Account`, `Business Unit(s)`, `Owed Amount`, `Bank Fee`, `Total`, `Pay Type`, `CK# `, `Notes/Comments`, blank O. Exact positions are safe only behind this validated schema. State is uppercase two-letter code, company nonempty; verifier demands requested company and one aligned period. Dates are valid July/August/etc for supplied period or explicitly absent; midnight requirement preserved. Owed/fee blanks become zero; Total is required exact finite cents and equals owed+fee. Signs, duplicates and undated components retained. No 121-row condition exists. Sheet1/row1/blank-O exactness is an inspected profile rather than independently universal business requirement. No arbitrary filename restriction; physical XML part limitation is M1.

### WF

`AIC WF`; dynamically discovered header. Mapped vocabulary: `As-Of Date`, `Acct No`, `Acct Name`, `Tran Desc`, `Debit Amt`, `Credit Amt`, `0 Day Flt Amt`, `Check Number`, `Descriptive Text 1`, `Account`, `Cost Center`, `Description`, `Back Up` (case/outer whitespace normalized). Parser maps by header within first 20 columns; mandatory/duplicate validation is incomplete (H3). Main subtotal → ZBA/sweep structure is empirical contract, no fixed subtotal row. Legacy categories include IMS, Bank Items, Prior Month, State Payments, Reinsurance, Interco Transfers, Investment, Loss Funding/TPA; the legend’s actual fill is discovered, not an RGB constant. IMS/WF historical category extraction separately assumes columns A/D/G and uses G amount and IMS legend fill; this positional dependency is not solved by the general WF sanitizer’s header map. Need explicit approval of its continued contract, not a generic fuzzy classifier.

### Composite / Previous Day

Implemented source is `DEP_1101_TRAN`, ordered nine columns: `As-Of Date`, `Acct No`, `Acct Name`, `Tran Desc`, `Debit Amt`, `Credit Amt`, `0 Day Flt Amt`, `Customer Ref No`, `Descriptive Text 1`. Header scans first ten physical rows; March row-2 variation is already handled. Additional derived sheets do not determine source selection. Exactly one nonzero debit/credit side defines a transaction. AIC bank account is [bank account identifier withheld]. References normalize numeric/text/leading-zero presentation while retaining raw value. G is preserved but never used as authoritative bank amount because its meaning varied historically. Duplicate-visible transactions are conserved and compared as multisets, not greedily deduplicated. Period token accepts all English months/years; only batch discovery is 2026-limited. No production implementation for an arbitrary distinct “Composite” workbook format was found; the similarly named episode function is explicitly synthetic.

### Canonical control fields

IMS/WF canonical control requires WF `transaction_id`, `accounting_period`, `legacy_category`, `wf_control_amount`; IMS `transaction_id`, `accounting_period`, `cleared_status`, `source_signed_amount`. Both enforce unique IDs. WF selector is explicit IMS category; IMS selector is cleared/multiple-cleared-dates credit activity, counted once per parent. Previous-Day/WF signature includes period/date/direction/amount/description/normalized reference/descriptive text and section checks. These named canonical contracts are appropriate; fixed filesystem selection/freshness binding is H4.

## Generalization checks actually run

Temporary workbooks/probes were created under `/tmp`, not by editing sources or tests. Results below separate content-preserving invariance checks from deliberately malformed/unsupported-boundary probes.

| Check | Observation | Interpretation |
|---|---|---|
| Actual 164-row native Concur renamed AND relocated into a temporary subdirectory | 164 rows; canonical population equal except source_file | Native historical filename guard is removed; relocation changes audit path, not content. |
| Existing native identical-bytes rename regression, including full local July matcher comparison | Passed | Same populations and semantic matching results excluding expected provenance-path differences. Run/snapshot IDs may legitimately change with provenance. |
| Existing Concur/State row-order invariance tests | Passed | Canonical record matching remains deterministic; no raw IMS/WF adjacency permutation attempted. |
| Existing unrelated vendor/entity/period and routing exclusion tests | Passed | Exact scope boundaries preserved; adding competing legitimate evidence can correctly alter ambiguity, so blanket extra-row invariance is NOT promised. |
| Output identities August 2026 and January 2027 | Correct period, output filename and backup sheet names | No embedded July output naming. |
| State visible Sheet1 unchanged; OOXML relationship target renamed sheet1.xml → sheet7.xml and workbook opens | Sanitizer raises missing sheet1.xml | Reproducible representation-only brittleness M1. |
| Valid IMS 1904 epoch, true transaction date 2026-08-02 | Sanitizer emits 2022-08-01 | H1 silent date corruption; business date content intended unchanged relative to ordinary epoch encoding. |
| WF synthetic table omits Credit Amt but retains four anchor headers | Accepted one transaction, credit_amount key absent | H3 incomplete schema validation. Not a valid-source invariance test. |
| Native July Paid Date supplied with accounting_period=2026-08 | Accepted, labeled August | H2 period authority is caller-only; this is not permission to add a paid-date accounting veto (cross-month dates may be legitimate). |

Command run:

```text
.venv/bin/python -m pytest tests/test_native_concur_input.py tests/test_concur_payments.py tests/test_verify_state_payments.py tests/test_reconcile_aic.py -q -k 'not july_command'
94 passed, 1 deselected in 3.10s
```

The deselected test reruns the large July CLI/workbook comparison, not a failed generalization test. Full suite was not rerun for this documentation-only audit. These targeted tests include synthetic August CLI execution, relative-path execution, native rename/row-removal/malformed input checks and State/Concur order-independence. Raw probe results are reproduced in the appendix. Passing tests do not establish arbitrary future-schema or unseen-state coverage.

## Legitimate fixed rules: retain

- Concur precedes State Payments; no double source ownership; current residual only; source ownership separate from internal-control success.
- State candidate is Direct Debit, with locked lifecycle and cash-outflow eligibility; Same Month Void and Outstanding do not become new source matches.
- Exact State cents, approved three-stage hierarchy, complete residual groups, global claim conflicts; no arbitrary subset/cross-date aggregation.
- Concur exact normalized vendor boundary, direct-first/full-date-bucket reconstruction, existing precision tolerance and global nonreuse; no payment/GL/dimension changes inferred by this audit.
- IMS parent/supplemental physical linkage and ambiguity handling, existing tolerances and sign/control semantics.
- Resource Pro base workbook; all original source backup columns/order; current row/path/hash provenance; duplicate preservation; dynamic review column and monthly naming.
- Exact source-specific AIC company/bank identities; their values may be centralized, their acceptance boundary must stay exact.
- Deterministic approved state aliases; move to controlled data if helpful, never derive identity from gold/amount or fuzzy vendor/state matching.

## Configuration candidates

Centralize one AIC source profile (distinct bank codes/names, authoritative sheets, schema versions, proven aliases/header discovery bounds). Parameterize input/output paths, explicit accounting period/source snapshot identity and supported legacy control entrypoints. Version state mapping data. Keep defaults compatible. Do NOT turn hierarchy, tolerances or source precedence into casually editable user switches merely because they are constants. Stable headers need documentation and validation, not configuration for every column.

## Minimal sequence before and after August

1. Declare supported production entrypoints; quarantine/deprecate `ims_verify.py` and clearly label synthetic Composite/LLM demos. This does not require implementing a new framework.
2. Fix H1 at the IMS parsing boundary (respect epoch or reject unsupported epoch) with a 1904 regression; retain locked linkage/matching.
3. Close H2 by making native source-period authority explicit and auditable. Reject conflicting authoritative metadata; do not reject dates merely because they cross months. Carry source snapshot assertion into receipt. Review actual August source before choosing its independent period check.
4. Fix H3 with mandatory unique WF header validation after flexible discovery; validate M14 bounds. Required fields must not silently disappear.
5. Bind separate WF/Previous-Day and IMS/WF controls to explicit fresh canonical sources/run receipts (H4); add input/output arguments, keeping current defaults. Monthly Concur/State command already uses current file inputs, so do not rewrite its routing.
6. Replace State fixed XML part (M1) using existing relationship helper. Separate historical QA expectations from general invariants (M2). Validate actual August templates against native/State exact-layout profiles (M4/M7) and WF legacy G/fill semantics (M9); only relax cosmetics demonstrated to preserve meaning.
7. Run August as a reviewable pilot: fresh paths/hashes, schema/period checks, canonical conservation, both bank controls, ownership/residual/evidence audit, independent workbook preservation QA. Inspect new jurisdiction vocabulary; do not require July counts or assume a nonzero State ownership count.
8. Before year rollover, remove 2026 discovery filter (M3). Add optional --period support for generic canonical Concur filenames (M5) and other renamed sources (M10), centralize duplicated account profile (M11), defer import-side directories / parameterize old scripts (M12). Enforce one snapshot per period (M13); keep old canonical IDs unless a reviewed migration is justified.

Steps 2–5 are required before claiming unattended robustness across the requested production scope. For a narrowly supervised August Concur/State run, Windows epoch can be checked explicitly, source period attested and strict schemas preflighted without matcher changes; that is a conditional pilot, not full generalization. Before any August acceptance, separate historical QA from runtime QA and validate the actual new files. Do not implement a large generic abstraction layer.

## Appendix: exact probe results

```json
{
  "native_rename_relocate": {
    "rows": 164,
    "same_except_path": true
  },
  "month_naming": [
    {
      "accounting_period": "2026-08",
      "month": "August",
      "year": 2026,
      "output_filename": "August 2026 Resource Pro Cash_concur_state.xlsx",
      "concur_sheet": "concur payments + August",
      "state_sheet": "state payments + August"
    },
    {
      "accounting_period": "2027-01",
      "month": "January",
      "year": 2027,
      "output_filename": "January 2027 Resource Pro Cash_concur_state.xlsx",
      "concur_sheet": "concur payments + January",
      "state_sheet": "state payments + January"
    }
  ],
  "state_ooxml_part": {
    "baseline_rows": 1,
    "error": "\"There is no item named 'xl/worksheets/sheet1.xml' in the archive\""
  },
  "ims_1904_epoch": {
    "expected": "2026-08-02",
    "actual": "2022-08-01"
  },
  "wf_missing_credit_header": {
    "accepted": true,
    "transactions": 1,
    "credit_field_present": false
  },
  "native_period_assignment": {
    "assigned_period": "2026-08",
    "paid_date": "2026-07-02",
    "note": "acceptance alone cannot prove source is August; date mismatch is not itself a proposed veto"
  }
}
```
