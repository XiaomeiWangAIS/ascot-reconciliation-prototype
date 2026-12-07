"""Stable monthly command for the accepted AIC production workflow."""
import argparse
from pathlib import Path
import sys
import tempfile

import openpyxl

from .aic_source_workbooks import monthly_identity, read_ims_workbook, read_concur_workbook
from .sanitize_state_payments import sanitize_workbook as read_state
from .run_aic_workpaper import run_month


class InputError(ValueError):
    """A production input does not satisfy its existing source contract."""


def validate_inputs(resource_pro, concur, state_payments, output_dir, source_snapshot_period=None):
    """Read/validate sources using existing adapters before output assembly.

    Canonical IMS validation artifacts are isolated in a temporary directory.
    No source workbook is changed and no final output is created here.
    """
    paths = [('Resource Pro', resource_pro), ('Concur', concur),
             ('State Payments', state_payments)]
    for label, path in paths:
        if not path.is_file():
            raise InputError(f'{label} workbook not found: {path}')
        try:
            book = openpyxl.load_workbook(path, read_only=True, data_only=True)
            book.close()
        except Exception as exc:
            raise InputError(f'{label} file is not a readable Excel workbook: {path}') from exc
    if len({path.resolve() for _, path in paths}) != 3:
        raise InputError('Three distinct production workbooks are required')
    try:
        identity = monthly_identity(resource_pro)
    except ValueError as exc:
        raise InputError('Accounting period could not be determined; expected <Month> <Year> Resource Pro Cash.xlsx') from exc
    output = output_dir.resolve() / identity['output_filename']
    if output == resource_pro.resolve():
        raise InputError('Original Resource Pro workbook must not be overwritten')
    if output.exists():
        raise InputError(f'Output workbook already exists: {output}')
    with tempfile.TemporaryDirectory(prefix='aic-input-validation-') as temporary:
        try:
            _, _, _, qa = read_ims_workbook(resource_pro, Path(temporary))
            if qa.get('ambiguous_supplemental_block_count') or qa.get('source_continuation_inheritance_ambiguity_count'):
                raise ValueError('Canonical IMS linkage remains ambiguous')
        except Exception as exc:
            raise InputError(f'Resource Pro IMS structure is invalid: {exc}') from exc
    for label, reader, path in [('Concur', read_concur_workbook, concur),
                                ('State Payments', read_state, state_payments)]:
        try:
            reader(path, accounting_period=identity['accounting_period'], **({'source_snapshot_period': source_snapshot_period} if label == 'Concur' else {}))
        except Exception as exc:
            raise InputError(f'{label} workbook structure or data is invalid: {exc}') from exc
    return identity


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resource-pro', required=True, type=Path)
    parser.add_argument('--concur', required=True, type=Path)
    parser.add_argument('--state-payments', required=True, type=Path)
    parser.add_argument('--period', help='Concur source snapshot period assertion YYYY-MM; required for native Concur')
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args(argv)
    output_dir = args.output_dir or args.resource_pro.resolve().parent
    try:
        validate_inputs(args.resource_pro, args.concur, args.state_payments, output_dir, args.period)
        # Accepted display policy: Outstanding parents are deferred with blanks.
        result = run_month(args.resource_pro, args.concur, args.state_payments,
                           output_dir, outstanding_review=False, source_snapshot_period=args.period)
    except Exception as exc:
        print(f'AIC reconciliation failed: {exc}', file=sys.stderr)
        return 1
    print('AIC reconciliation completed\n')
    print(f"Period: {result['month']} {result['year']}")
    print(f"IMS parents: {result['ims_parents']}")
    print(f"Verified by Concur: {result['ownership']['CONCUR']}")
    print(f"Verified by State Payments: {result['ownership']['STATE_PAYMENTS']}")
    print(f"Marked unverified: {result['review']['flagged']}")
    print(f"\nOutput:\n{result['workbook']['output_path']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
