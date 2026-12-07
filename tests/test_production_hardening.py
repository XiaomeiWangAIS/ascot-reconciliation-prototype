"""Boundary regressions; locked reconciliation algorithms are exercised unchanged."""
import csv
import json
import shutil
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest
from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900

from src.ascot.aic_source_workbooks import read_ims_workbook, read_concur_workbook
from src.ascot.control_snapshot import sha256, validate_snapshot
from src.ascot import sanitize_aic_wf as wf
from src.ascot import reconcile_previous_day_to_wf as pd
from src.ascot.reconcile_current_month_ims_to_wf import reconcile_current_month_ims_to_wf
from test_native_concur_input import native


def test_ims_workbook_epoch_equivalence(tmp_path):
    results = []
    for name, epoch in [('windows', CALENDAR_WINDOWS_1900), ('mac', CALENDAR_MAC_1904)]:
        folder = tmp_path / name
        folder.mkdir()
        path = folder / 'August 2026 Resource Pro Cash.xlsx'
        book = openpyxl.Workbook(); book.epoch = epoch
        sheet = book.active; sheet.title = 'AIC IMS'
        sheet.append(['TransactionDate','CheckOrRef','Method','PaymentType','Description','Debit','Credit','Date Cleared','Account','Cost Center','Description',' Amount','Backup'])
        sheet.append([datetime(2026,8,2),'','O','Direct Debit','Vendor',None,-100,'2026/08/03',100,'FINU','Vendor',100])
        book.save(path); book.close()
        _, parents, _, _ = read_ims_workbook(path, folder / 'canonical')
        dates = {k: v for k, v in parents[0].items() if 'date' in k or 'datetime' in k}
        assert '2026-08-02' in dates.values()
        results.append(dates)
    assert results[0] == results[1]


def test_native_assertion_metadata_and_paid_date(tmp_path):
    path = tmp_path / 'unrelated.xlsx'; native(path, 1)
    # July Paid Date is legitimate in an August snapshot.
    with pytest.raises(ValueError, match='explicit source snapshot'):
        read_concur_workbook(path, '2026-08')
    rows, qa = read_concur_workbook(path, '2026-08', source_snapshot_period='2026-08')
    assert qa['source_snapshot_period'] == '2026-08'
    assert rows[0]['paid_date'].startswith('2026-07')
    with pytest.raises(ValueError, match='disagrees'):
        read_concur_workbook(path, '2026-08', source_snapshot_period='2026-07')
    book = openpyxl.load_workbook(path); book.active['I2'] = '2026-07'; book.save(path); book.close()
    relocated = tmp_path / 'other' / 'renamed.xlsx'; relocated.parent.mkdir(); shutil.copy(path, relocated)
    for source in (path, relocated):
        with pytest.raises(ValueError, match='authoritative Period conflicts'):
            read_concur_workbook(source, '2026-08', source_snapshot_period='2026-08')


@pytest.mark.parametrize('missing', ['credit amt', 'debit amt', 'acct no', 'as-of date'])
def test_wf_missing_mandatory(tmp_path, monkeypatch, missing):
    headers = [key for key in wf.HEADER_MAP if key != missing]
    path = make_wf(tmp_path, headers)
    monkeypatch.setattr(wf, 'PROCESSED_FOLDER', tmp_path / 'output')
    with pytest.raises(ValueError, match='mandatory headers'):
        wf.sanitize_workbook(path, 1)


def make_wf(tmp_path, headers):
    path = tmp_path / 'August 2026 Resource Pro Cash.xlsx'
    book = openpyxl.Workbook(); book.active.title = 'AIC WF'; book.active.append(headers)
    values = {'as-of date': datetime(2026,8,2), 'acct no': '1234567890', 'acct name': 'AIC', 'tran desc': 'Vendor', 'debit amt': 100}
    book.active.append([values.get(wf.normalize_text(key)) for key in headers])
    book.save(path); book.close()
    return path


def test_wf_duplicate_and_valid_reordered(tmp_path, monkeypatch):
    monkeypatch.setattr(wf, 'PROCESSED_FOLDER', tmp_path / 'output')
    path = make_wf(tmp_path, list(wf.HEADER_MAP) + ['Credit Amt'])
    with pytest.raises(ValueError, match='duplicate'):
        wf.sanitize_workbook(path, 1)
    path = make_wf(tmp_path, ['  ' + key.upper().replace(' ', '  ') + '  ' for key in reversed(wf.HEADER_MAP)])
    transactions, _, _ = wf.sanitize_workbook(path, 1)
    assert len(transactions) == 1


def snapshot(tmp_path, rows):
    inputs = {}
    paths = {}
    for role, records in rows.items():
        source = tmp_path / f'{role}.xlsx'; source.write_bytes(b'current source')
        canonical = tmp_path / f'{role}.csv'
        with canonical.open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0])); writer.writeheader(); writer.writerows(records)
        paths[role] = canonical
        inputs[role] = dict(source_path=source.name, source_sha256=sha256(source), canonical_path=canonical.name, canonical_sha256=sha256(canonical))
    manifest = tmp_path / 'snapshot.json'
    manifest.write_text(json.dumps(dict(run_id='fresh', accounting_period='2099-01', inputs=inputs)))
    return paths, manifest


def test_explicit_ims_wf_control_and_stale_source(tmp_path):
    from test_reconcile_current_month_ims_to_wf import make_wf as wf_row, make_ims
    paths, manifest = snapshot(tmp_path, {'wf': [dict(wf_row('wf1', '100'), legacy_category='IMS', wf_control_amount='100')], 'ims': [dict(make_ims('ims1', '-100'), source_signed_amount='-100')]})
    result = reconcile_current_month_ims_to_wf(ims_canonical=paths['ims'], wf_canonical=paths['wf'], snapshot_manifest=manifest)
    assert result['overall_status'] == 'PASS'
    import subprocess
    import sys
    output = tmp_path/'control-output'
    run = subprocess.run([sys.executable, '-m', 'src.ascot.reconcile_current_month_ims_to_wf',
                          '--ims-canonical', str(paths['ims']), '--wf-canonical', str(paths['wf']),
                          '--snapshot-manifest', str(manifest), '--output-dir', str(output)],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    reports = [json.loads(path.read_text()) for path in output.glob('*.json')]
    assert any(report.get('snapshot', {}).get('run_id') == 'fresh' for report in reports)
    (tmp_path / 'ims.xlsx').write_bytes(b'updated raw source')
    with pytest.raises(ValueError, match='stale source'):
        reconcile_current_month_ims_to_wf(ims_canonical=paths['ims'], wf_canonical=paths['wf'], snapshot_manifest=manifest)


def test_previous_day_explicit_paths_and_relocation(tmp_path, monkeypatch):
    row = dict(accounting_period='2099-01', transaction_id='1', as_of_date='2099-01-02', account_number=pd.AIC_DISBURSEMENT_ACCOUNT, debit_amount='100', credit_amount='', transaction_description='Vendor', section='main')
    paths, manifest = snapshot(tmp_path, {'previous_day': [row], 'wf': [row]})
    # Relocation is allowed when the manifest and all bound artifacts move together.
    moved = tmp_path / 'relocated'; moved.mkdir()
    for path in [*paths.values(), manifest, tmp_path/'previous_day.xlsx', tmp_path/'wf.xlsx']:
        shutil.copy(path, moved/path.name)
    pd.main(['--previous-day-canonical', str(moved/paths['previous_day'].name), '--wf-canonical', str(moved/paths['wf'].name), '--snapshot-manifest', str(moved/manifest.name), '--output-dir', str(tmp_path/'out')])
    assert list((tmp_path/'out').rglob('*.json'))


@pytest.mark.parametrize('corruption', ['canonical', 'period', 'run'])
def test_snapshot_rejects_mixed_artifacts(tmp_path, corruption):
    paths, manifest = snapshot(tmp_path, {'wf': [dict(accounting_period='2099-01')]})
    if corruption == 'canonical':
        paths['wf'].write_text('stale canonical')
    else:
        data = json.loads(manifest.read_text()); data['inputs']['wf']['accounting_period' if corruption == 'period' else 'run_id'] = 'other'; manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        validate_snapshot(paths, manifest)


def test_wf_historical_july_layout(tmp_path, monkeypatch):
    path = Path('temp_test/July 2026 Resource Pro Cash.xlsx')
    if not path.exists():
        pytest.skip('Local historical workbook is not versioned')
    monkeypatch.setattr(wf, 'PROCESSED_FOLDER', tmp_path)
    transactions, _, _ = wf.sanitize_workbook(path, 1)
    assert transactions


def test_legacy_execution_is_disabled():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, 'ims_verify.py'], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'python -m ascot.reconcile_aic' in result.stderr
    assert 'Traceback' not in result.stderr


from test_reconcile_aic import sources, arguments


def test_native_cli_requires_and_records_assertion(sources, capsys):
    from ascot import reconcile_aic as cli
    native(sources[1], 1)
    assert cli.main(arguments(sources)) == 1
    assert '--period YYYY-MM' in capsys.readouterr().err
    assert cli.main(arguments(sources) + ['--period', '2026-07']) == 1
    assert 'disagrees with target' in capsys.readouterr().err
    assert cli.main(arguments(sources) + ['--period', '2026-08']) == 0
    receipt = json.loads((sources[0].parent/'internal/run_receipt.json').read_text())
    assert receipt['accounting_period'] == receipt['concur_source_snapshot_period'] == '2026-08'


@pytest.mark.parametrize('metadata', ['2026-08', 202608, datetime(2026,8,1)])
def test_authoritative_native_metadata_agrees(tmp_path, metadata):
    path = tmp_path/'source.xlsx'; native(path, 1)
    book = openpyxl.load_workbook(path); book.active['I2'] = metadata; book.save(path); book.close()
    rows, _ = read_concur_workbook(path, '2026-08', source_snapshot_period='2026-08')
    assert len(rows) == 1


def test_conflicting_metadata_on_excluded_native_row(tmp_path):
    path = tmp_path/'source.xlsx'; native(path, 2)
    book = openpyxl.load_workbook(path); book.active['I3'] = '2026-07'; book.active['N3'] = 'OTHER'; book.save(path); book.close()
    with pytest.raises(ValueError, match='authoritative Period conflicts'):
        read_concur_workbook(path, '2026-08', source_snapshot_period='2026-08')


def test_snapshot_row_period_conflict(tmp_path):
    from src.ascot.control_snapshot import validate_periods
    with pytest.raises(ValueError, match='canonical rows conflict'):
        validate_periods({'wf': [{'accounting_period': '2026-07'}]}, '2026-08')
