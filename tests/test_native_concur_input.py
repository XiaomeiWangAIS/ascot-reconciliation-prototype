"""Native input scope is structural; filenames remain audit provenance only."""
from datetime import datetime
from pathlib import Path
import shutil

import openpyxl
import pytest

from src.ascot.aic_source_workbooks import NATIVE_HEADERS, read_concur_workbook
from src.ascot import verify_ims_sun as v


def native(path, count=2):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Sheet1'
    sheet.append(NATIVE_HEADERS)
    for i in range(count):
        sheet.append([100, 'Vendor Inc', 'USD', 100 + i, 100 + i, 'D',
                      datetime(2026, 7, 2), f'INV{i}', None, None, 'ZZ',
                      'FINU', 'ZZZ', 'AIC', 'AIC Disbursements (2693)',
                      'Invoice', 'ACH', 'Vendor Inc'])
    book.save(path)
    book.close()


def without_filename(value):
    # Source paths legitimately change in evidence provenance, never decisions.
    if isinstance(value, dict):
        return {k: without_filename(v) for k, v in value.items() if k != 'source_file'}
    if isinstance(value, list):
        return [without_filename(v) for v in value]
    return value


def test_identical_native_bytes_have_identical_population_and_matching(tmp_path):
    from test_concur_evidence import parent, allocation
    original = tmp_path / 'ConcurSUNNewJuly.xlsx'
    native(original)
    baseline = None
    for name in ('ConcurSUNNewJuly.xlsx', 'NewConcurBackupJuly.xlsx', 'August Concur.xlsx'):
        path = tmp_path / name
        if path != original:
            shutil.copyfile(original, path)
        rows, qa = read_concur_workbook(path, '2026-07', source_snapshot_period='2026-07')
        assert len(rows) == len(v.aic_population(rows)) == 2
        assert all(r['source_file'] == str(path) for r in rows)
        result = without_filename(rows)
        matches = without_filename(v.verify_transactions([parent()], rows, [allocation()]))
        assert matches[0]['sun_support_status'] == 'SUPPORTED'
        actual = (result, matches, qa['source_sha256'])
        if baseline is None:
            baseline = actual
        assert actual == baseline
    book = openpyxl.load_workbook(path)
    book.active.delete_rows(3)
    book.save(path)
    book.close()
    rows, _ = read_concur_workbook(path, '2026-07', source_snapshot_period='2026-07')
    assert len(rows) == len(v.aic_population(rows)) == 1


@pytest.mark.parametrize('cell,value,error', [
    ('A1', 'Wrong header', 'headers'),
    ('N2', 'OTHER', 'company/bank scope'),
    ('O2', 'Wrong bank', 'company/bank scope'),
    ('D2', None, 'missing cached Amount'),
    ('D2', 'invalid', 'Invalid amount'),
    ('G2', None, 'missing Paid Date'),
    ('G2', 'invalid', 'Invalid isoformat'),
])
def test_native_invalid_inputs_rejected(tmp_path, cell, value, error):
    path = tmp_path / 'Any filename.xlsx'
    native(path, count=1)
    book = openpyxl.load_workbook(path)
    book.active[cell] = value
    book.save(path)
    book.close()
    with pytest.raises(ValueError, match=error):
        read_concur_workbook(path, '2026-07', source_snapshot_period='2026-07')


def test_native_wrong_sheet_rejected(tmp_path):
    path = tmp_path / 'August Concur.xlsx'
    native(path)
    book = openpyxl.load_workbook(path)
    book.active.title = 'Other'
    book.save(path)
    book.close()
    with pytest.raises(ValueError, match='Unsupported Concur workbook layout'):
        read_concur_workbook(path, '2026-07', source_snapshot_period='2026-07')


@pytest.mark.parametrize('name,count', [('ConcurSUNNewJuly.xlsx', 190), ('NewConcurBackupJuly.xlsx', 164)])
def test_local_july_population(name, count):
    path = Path(__file__).resolve().parents[1] / 'temp_test' / name
    if not path.exists():
        pytest.skip('Local production workbooks are not versioned')
    rows, _ = read_concur_workbook(path, '2026-07', source_snapshot_period='2026-07')
    assert len(rows) == len(v.aic_population(rows)) == count


def test_local_july_renamed_population_and_matching(tmp_path):
    import csv
    root = Path(__file__).resolve().parents[1] / 'temp_test'
    original = root / 'ConcurSUNNewJuly.xlsx'
    canonical = root / 'internal/canonical/July 2026 Resource Pro Cash'
    if not original.exists() or not canonical.exists():
        pytest.skip('Local July production artifacts are not versioned')
    def read(name):
        with (canonical / name).open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))
    parents = read('aic_ims_transactions.csv')
    allocations = read('aic_ims_allocations.csv')
    renamed = tmp_path / 'August Concur.xlsx'
    shutil.copyfile(original, renamed)
    before, _ = read_concur_workbook(original, '2026-07', source_snapshot_period='2026-07')
    after, _ = read_concur_workbook(renamed, '2026-07', source_snapshot_period='2026-07')
    assert len(v.aic_population(after)) == 190
    assert without_filename(before) == without_filename(after)
    assert without_filename(v.verify_transactions(parents, before, allocations)) == without_filename(
        v.verify_transactions(parents, after, allocations))


def expected_filename_independent_verifier(baseline):
    """Allow only the approved source-scope change in otherwise frozen code."""
    return (baseline
        .replace(b'Exact inspected AIC bank scope for canonical and native July layouts.',
                 b'Exact AIC bank scope for canonical and validated native layouts.')
        .replace(b"            and Path(r.get('source_file', '')).name == 'ConcurSUNNewJuly.xlsx'\n", b'')
        .replace(b'inspected ConcurSUNNewJuly.xlsx Sheet1 with exact company/bank name',
                 b'native Sheet1 with exact company/bank name'))
