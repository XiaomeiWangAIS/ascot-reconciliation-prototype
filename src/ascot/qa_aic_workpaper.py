"""Internal preservation/evidence QA; never an accountant-facing worksheet."""
import hashlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl
from openpyxl.utils import column_index_from_string
import re

from .aic_xlsx_parts import N,sheet_parts


def _signature(node):
    return (node.tag,tuple(sorted(node.attrib.items())),node.text,
        tuple(_signature(child) for child in node))


def _digest_member(archive,name):
    with archive.open(name) as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def validate_workbook(original,output,concur_source,state_source,routing,assembly):
    """Raise on lost original content, wrong flags, or reconstructed evidence."""
    flagged=assembly['unverified']['flagged_parent_rows'];column=assembly['unverified']['column']
    original=Path(original);output=Path(output)
    with ZipFile(original) as before,ZipFile(output) as after:
        old_parts=sheet_parts(before);new_parts=sheet_parts(after)
        assert list(new_parts)==assembly['sheet_order'],'Unexpected final sheet order'
        assert set(old_parts)<=set(new_parts),'Original worksheet lost'
        unchanged=0
        for name in before.namelist():
            if name not in assembly['changed_original_parts']:
                assert _digest_member(before,name)==_digest_member(after,name),f'Original package member changed: {name}'
                unchanged+=1
        old=ET.fromstring(before.read(old_parts[assembly['ims_sheet']]['part']))
        new=ET.fromstring(after.read(new_parts[assembly['ims_sheet']]['part']))
        old_rows=list(old.find(N+'sheetData'));new_rows=list(new.find(N+'sheetData'))
        assert [r.attrib['r'] for r in old_rows]==[r.attrib['r'] for r in new_rows],'IMS row order changed'
        preserved=0
        for left,right in zip(old_rows,new_rows):
            assert {k:v for k,v in left.attrib.items() if k!='spans'}=={k:v for k,v in right.attrib.items() if k!='spans'},'IMS row formatting changed'
            cells={c.attrib['r']:c for c in right}
            for cell in left:
                index=column_index_from_string(re.match('[A-Z]+',cell.attrib['r']).group())
                if index==column:continue
                assert cell.attrib['r'] in cells and _signature(cell)==_signature(cells[cell.attrib['r']]),f'Original IMS cell changed: {cell.attrib["r"]}'
                preserved+=1
        styles_before=ET.fromstring(before.read('xl/styles.xml'));styles_after=ET.fromstring(after.read('xl/styles.xml'))
        for name in ('fonts','fills','borders','numFmts','cellStyleXfs','cellXfs'):
            left=styles_before.find(N+name);right=styles_after.find(N+name)
            if left is not None:
                assert right is not None and [_signature(n) for n in left]==[_signature(n) for n in list(right)[:len(left)]],f'Original style indices changed: {name}'
    wb=openpyxl.load_workbook(output,read_only=True,data_only=False)
    try:
        sheet=wb[assembly['ims_sheet']];header=assembly['unverified']['header_row']
        values=[cell.value for cell in next(sheet.iter_rows(min_row=header,max_row=header))]
        assert sum(str(v or '').strip().casefold()=='unverified' for v in values)==1
        assert values[column-1]=='unverified' and column==sheet.max_column,'Flag is not a single far-right column'
        actual=[number for number,(value,) in enumerate(sheet.iter_rows(min_row=header+1,min_col=column,max_col=column,values_only=True),header+1) if value is not None]
        assert actual==flagged,'Unverified flag row set differs from review decisions'
        assert all(sheet.cell(number,column).value=='unverified' for number in actual)
    finally:wb.close()
    cached=openpyxl.load_workbook(output,read_only=True,data_only=True)
    try:
        for source,label,qa in ((concur_source,assembly['identity']['concur_sheet'],assembly['concur_backup']),
                              (state_source,assembly['identity']['state_sheet'],assembly['state_backup'])):
            source_book=openpyxl.load_workbook(source,read_only=True,data_only=True)
            try:
                source_sheet=source_book[qa['source_sheet']];backup=cached[label]
                wanted=[qa['source_header_row']]+qa['source_rows'];lookup={n:i+1 for i,n in enumerate(wanted)}
                assert backup.max_row==len(wanted) and backup.max_column==qa['column_count'],'Backup row/column count changed'
                original_rows={}
                for number,row in enumerate(source_sheet.iter_rows(max_row=max(wanted),max_col=qa['column_count'],values_only=True),1):
                    if number in lookup:original_rows[number]=row
                for number,destination in lookup.items():
                    copied=next(backup.iter_rows(min_row=destination,max_row=destination,max_col=qa['column_count'],values_only=True))
                    assert copied==original_rows[number],f'Backup values/columns differ: {label}, source row {number}'
            finally:source_book.close()
    finally:cached.close()
    return dict(workbook_opens=True,all_original_sheets_retained=True,original_row_order_preserved=True,
        original_ims_cells_preserved=preserved,untouched_package_members_verified=unchanged,
        original_formulas_caches_and_style_indices_preserved=True,exactly_one_far_right_unverified=True,
        flags_match_review_decisions=True,all_accepted_original_source_columns_values_and_order_preserved=True,
        concur_backup_rows=assembly['concur_backup']['backup_rows'],state_backup_rows=assembly['state_backup']['backup_rows'])
