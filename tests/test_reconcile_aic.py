"""User command checks; source matching remains in the frozen production modules."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
from zipfile import ZipFile

import openpyxl
import pytest

from ascot import reconcile_aic as cli
from ascot.sanitize_state_payments import HEADERS

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sources(tmp_path):
    base = tmp_path / 'August 2026 Resource Pro Cash.xlsx'
    book = openpyxl.Workbook(); book.active.title = 'AIC IMS'
    sheet = book.active
    sheet.append(['TransactionDate','CheckOrRef','Method','PaymentType','Description','Debit','Credit','Date Cleared','Account','Cost Center','Description',' Amount','Backup'])
    sheet.append([datetime(2026,7,31),'','Z','','Balance Forward','',-999])
    for amount, name in [(100,'Vendor Inc'),(200,'New York agency'),(300,'Unresolved')]:
        sheet.append([datetime(2026,8,1),'','O','Direct Debit',name,None,-amount,'2026/08/03',100,'FINU',name,amount])
    book.create_sheet('Original'); book.save(base); book.close()
    concur = tmp_path / 'Paid Invoices for SUN JNL August 2026.xlsx'
    book = openpyxl.Workbook(); sheet = book.active; sheet.title = 'Page1_1'
    sheet.append(['Account','Description','CCY','Amount','Total Amount','D/C','Paid Date','Trans Ref','Company','Bank Account Name','Bank Account Code','T3 Cost Center','Payment Type'])
    sheet.append([100,'Vendor Inc','USD',100,100,'D',datetime(2026,8,2),'invoice','AIC','AIC Disbursements (2693)','13012085','FINU','ACH'])
    book.save(concur); book.close()
    state = tmp_path / 'August State Payments.xlsx'
    book = openpyxl.Workbook(); sheet = book.active; sheet.title = 'Sheet1'; sheet.append(HEADERS)
    sheet.append(['NY','AIC',datetime(2026,8,2),'Purpose','CY','FINU',100,'ALL',200,None,200,'State Site',None,None,None])
    book.save(state); book.close()
    return base, concur, state


def arguments(sources):
    return [arg for flag,path in zip(('--resource-pro','--concur','--state-payments'),sources) for arg in (flag,str(path))]


@pytest.mark.parametrize('missing',range(3))
def test_all_three_arguments_required(sources,missing):
    args=arguments(sources); del args[missing*2:missing*2+2]
    with pytest.raises(SystemExit) as error: cli.main(args)
    assert error.value.code == 2


def test_missing_file(sources,capsys):
    args=arguments(sources); args[1]+='.missing'
    assert cli.main(args)==1
    assert 'Resource Pro workbook not found' in capsys.readouterr().err
    assert not list(sources[0].parent.glob('*_concur_state.xlsx'))


@pytest.mark.parametrize('index,label',[(0,'Resource Pro'),(1,'Concur'),(2,'State Payments')])
def test_malformed_structure(sources,index,label,capsys):
    book=openpyxl.Workbook(); book.active['A1']='Wrong header'; book.save(sources[index]); book.close()
    assert cli.main(arguments(sources))==1
    assert label in capsys.readouterr().err
    assert not list(sources[0].parent.glob('*_concur_state.xlsx'))
    assert not (sources[0].parent/'internal').exists()


def test_unreadable_excel(sources,capsys):
    sources[1].write_text('not an Excel ZIP')
    assert cli.main(arguments(sources))==1
    assert 'Concur file is not a readable Excel workbook' in capsys.readouterr().err


def test_unknown_period(sources,capsys):
    bad=sources[0].with_name('Resource Pro.xlsx'); sources[0].rename(bad)
    assert cli.main(arguments((bad,*sources[1:])))==1
    assert 'Accounting period could not be determined' in capsys.readouterr().err


def test_relative_paths_end_to_end_default_output(sources,monkeypatch,capsys):
    before=sources[0].read_bytes(); monkeypatch.chdir(sources[0].parent)
    assert cli.main(arguments(tuple(Path(p.name) for p in sources)))==0
    text=capsys.readouterr().out
    assert 'Period: August 2026' in text and 'Marked unverified: 1' in text
    assert 'Verified by Concur: 1' in text and 'Verified by State Payments: 1' in text
    output=sources[0].with_name('August 2026 Resource Pro Cash_concur_state.xlsx')
    assert sources[0].read_bytes()==before
    book=openpyxl.load_workbook(output,read_only=True)
    assert book.sheetnames==['AIC IMS','concur payments + August','state payments + August','Original']
    assert [book['AIC IMS'].cell(n,14).value for n in (3,4,5)]==[None,None,'unverified']
    book.close()
    routing=json.loads((output.parent/'internal/routing.json').read_text())
    assert routing['source_ownership_counts']=={'CONCUR':1,'STATE_PAYMENTS':1,'NONE':1}
    owned={r['ims_transaction_id'] for r in routing['records'] if r['source_owner']=='CONCUR'}
    assert not owned.intersection(routing['state_payment_input_ids'])
    snapshot=output.read_bytes()
    assert cli.main(arguments(sources))==1
    assert 'Output workbook already exists' in capsys.readouterr().err
    assert output.read_bytes()==snapshot


def test_output_directory_and_runner_failure_cleanup(sources,tmp_path,monkeypatch,capsys):
    out=tmp_path/'output'
    def failure(*args,**kwargs): raise ValueError('Ownership invariant violated')
    monkeypatch.setattr(cli,'run_month',failure)
    assert cli.main(arguments(sources)+['--output-dir',str(out)])==1
    assert 'Ownership invariant violated' in capsys.readouterr().err
    assert not list(out.glob('*.xlsx'))


def test_july_command_reproduces_accepted_workbook(tmp_path):
    raw=ROOT/'data/raw'; accepted=ROOT/'data/processed/integrated_aic_july/July 2026 Resource Pro Cash_concur_state.xlsx'
    sources=(raw/'July 2026 Resource Pro Cash.xlsx',raw/'ConcurSUNNewJuly.xlsx',raw/'statepayments_backup_forIMS_july2026.xlsx')
    if not all(p.exists() for p in (*sources,accepted)):
        pytest.skip('Local July production inputs and accepted workbook are not versioned')
    run=subprocess.run([sys.executable,'-m','ascot.reconcile_aic',*arguments(sources),'--period','2026-07','--output-dir',str(tmp_path)],cwd=ROOT,text=True,capture_output=True)
    assert run.returncode==0,run.stderr
    assert 'Verified by Concur: 114' in run.stdout and 'Marked unverified: 3' in run.stdout
    with ZipFile(accepted) as a,ZipFile(tmp_path/accepted.name) as b:
        assert set(a.namelist())==set(b.namelist())
        assert all(a.read(name)==b.read(name) for name in a.namelist())
    actual=json.loads((tmp_path/'internal/routing.json').read_text())
    previous=json.loads((accepted.parent/'internal/routing.json').read_text())
    assert actual==previous
