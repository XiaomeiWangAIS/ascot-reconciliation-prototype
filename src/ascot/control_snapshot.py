"""Small hash-bound input contract for the two standalone bank controls."""
import hashlib
import json
from pathlib import Path


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_snapshot(inputs, manifest_path=None, period=None):
    """Verify a fresh producer receipt before consuming explicit canonical files.

    Manifest: {run_id, accounting_period, inputs: {role: {canonical_path,
    canonical_sha256, source_path, source_sha256}}}. Paths resolve relative to
    the manifest, so an intact snapshot can be relocated without renaming rules.
    """
    if manifest_path is None:
        raise ValueError('Explicit canonical inputs require --snapshot-manifest with current source and canonical hashes')
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text())
    if not manifest.get('run_id') or not manifest.get('accounting_period'):
        raise ValueError('Snapshot requires run_id and accounting_period')
    if period and period != manifest['accounting_period']:
        raise ValueError('Snapshot accounting period conflicts with requested period')
    for role, path in inputs.items():
        entry = manifest['inputs'][role]
        for kind in ('source', 'canonical'):
            bound = (manifest_path.parent / entry[f'{kind}_path']).resolve()
            if kind == 'canonical' and bound != Path(path).resolve():
                raise ValueError(f'{role}: canonical path conflicts with snapshot')
            if sha256(bound) != entry[f'{kind}_sha256']:
                raise ValueError(f'{role}: stale {kind} snapshot hash')
        if entry.get('run_id', manifest['run_id']) != manifest['run_id']:
            raise ValueError(f'{role}: mixed run snapshot')
        if entry.get('accounting_period', manifest['accounting_period']) != manifest['accounting_period']:
            raise ValueError(f'{role}: mixed period snapshot')
    manifest['manifest_path'] = str(manifest_path)
    return manifest


def validate_periods(rows_by_role, period):
    for role, rows in rows_by_role.items():
        if any(row.get('accounting_period') != period for row in rows):
            raise ValueError(f'{role}: canonical rows conflict with snapshot accounting period')
