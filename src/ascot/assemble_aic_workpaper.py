"""Preserve the Resource Pro package; add only flags and two evidence tabs.

Safe rerun behavior: replace reserved current-month backup tabs and reuse one
far-right `unverified` column. Refuse duplicate/misplaced flag headers, source
reuse, pending review policy, original-input overwrite and implicit output
replacement. Existing outputs require explicit overwrite_output=True.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import io
from pathlib import Path
import re
import shutil
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl
from openpyxl.utils import get_column_letter,column_index_from_string,range_boundaries
from openpyxl.utils.datetime import CALENDAR_MAC_1904

from .aic_source_workbooks import monthly_identity
from .aic_xlsx_parts import N,MAIN,OFFICE_REL,PACKAGE_REL,CONTENT,fragment,sheet_parts,replace_element,append_root_child,merge_styles,remap_sheet_styles,copy_backup_sheet,target_part
from .route_ims_evidence import ReviewPolicyRequired,_unique_refs


def _hash(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def _header_values(archive,sheet_xml,header_row):
    strings=[]
    if 'xl/sharedStrings.xml' in archive.namelist():
        root=ET.fromstring(archive.read('xl/sharedStrings.xml'))
        strings=[''.join(n.text or '' for n in item.iter(N+'t')) for item in root]
    root=ET.fromstring(sheet_xml);headers={}
    row=root.find(N+'sheetData').find(f"{N}row[@r='{header_row}']")
    if row is None:raise ValueError('Missing IMS table header row')
    for cell in row:
        reference=cell.attrib['r'];column=column_index_from_string(re.match('[A-Z]+',reference).group())
        token=cell.find(N+'v');inline=cell.find(N+'is')
        if cell.attrib.get('t')=='s':value=strings[int(token.text)]
        elif inline is not None:value=''.join(n.text or '' for n in inline.iter(N+'t'))
        else:value=token.text if token is not None else None
        headers[column]=value
    return headers,root


def _flag_sheet(archive,data,records,header_row,last_data_row):
    headers,root=_header_values(archive,data,header_row)
    existing=[c for c,v in headers.items() if str(v or '').strip().casefold()=='unverified']
    if len(existing)>1:raise ValueError('Multiple unverified columns in base IMS sheet')
    populated_header=max(c for c,v in headers.items() if v is not None and str(v).strip())
    populated_columns=[column_index_from_string(re.match('[A-Z]+',c.attrib['r']).group())
        for c in root.iter(N+'c') if c.find(N+'v') is not None or c.find(N+'is') is not None or c.find(N+'f') is not None]
    if existing:
        column=existing[0]
        if column!=populated_header or any(c>column for c in populated_columns):
            raise ValueError('Existing unverified column is not the far-right IMS table column')
    else:column=max([populated_header]+populated_columns)+1
    letter=get_column_letter(column)
    flags={int(r['ims_source']['source_row']):r['needs_human_review'] for r in records}
    if len(flags)!=len(records):raise ValueError('Multiple IMS parents reference the same physical row')
    found=set();row_numbers=[]
    for row in root.find(N+'sheetData'):
        number=int(row.attrib['r']);row_numbers.append(number)
        if number in flags:found.add(number)
    if found!=set(flags):raise ValueError('Canonical parent row not found in original IMS worksheet')
    header_style=None
    styles_by_row={}
    for original_row in root.find(N+'sheetData'):
        number=int(original_row.attrib['r'])
        for cell in original_row:
            if cell.attrib['r']==f'{get_column_letter(column-1)}{number}':styles_by_row[number]=cell.attrib.get('s')
    header_node=root.find(N+'sheetData').find(f"{N}row[@r='{header_row}']")
    for cell in header_node:
        if cell.attrib['r']==f'{get_column_letter(column-1)}{header_row}':header_style=cell.attrib.get('s')
    def update(match):
        original=match.group();number=int(re.search(rb'\br="(\d+)"',original).group(1))
        # Reuse and clear only the reserved output column; every original cell
        # outside that column is left as its original exact XML fragment.
        cell_pattern=rb'<(?:\w+:)?c\b[^>]*\br="'+letter.encode()+str(number).encode()+rb'"[^>]*(?:/>|>.*?</(?:\w+:)?c>)'
        original=re.sub(cell_pattern,b'',original,flags=re.S)
        if number!=header_row and number>last_data_row:return original
        text='unverified' if number==header_row or flags.get(number) is True else None
        attrs={'r':f'{letter}{number}'}
        style=styles_by_row.get(number,header_style)
        if style is not None:attrs['s']=style
        cell=ET.Element(N+'c',attrs)
        if text is not None:
            cell.set('t','inlineStr');ET.SubElement(ET.SubElement(cell,N+'is'),N+'t').text=text
        closing=re.search(rb'</(?:\w+:)?row\s*>$',original)
        if closing:
            original=original[:closing.start()]+fragment(cell)+original[closing.start():]
        else:
            original=original[:-2]+b'>'+fragment(cell)+b'</row>'
        original=re.sub(rb'\bspans="\d+:\d+"',f'spans="1:{column}"'.encode(),original,count=1)
        return original
    pattern=rb'<(?:\w+:)?row\b[^>]*(?:/>|>.*?</(?:\w+:)?row\s*>)'
    data=re.sub(pattern,update,data,flags=re.S)
    dimension=root.find(N+'dimension')
    old_bound=range_boundaries(dimension.attrib['ref']) if dimension is not None else (1,1,column,max(row_numbers))
    dim=ET.Element(N+'dimension',{'ref':f'{get_column_letter(old_bound[0])}{old_bound[1]}:{letter}{old_bound[3]}'})
    data=replace_element(data,'dimension',fragment(dim),before='sheetViews')
    # Add a usable filter without deleting/rebuilding original columns/rows.
    old_filter=root.find(N+'autoFilter')
    filter_node=deepcopy(old_filter) if old_filter is not None else ET.Element(N+'autoFilter')
    filter_node.set('ref',f'A{header_row}:{letter}{last_data_row}')
    if old_filter is not None:data=replace_element(data,'autoFilter',fragment(filter_node))
    else:
        later=('sortState','dataConsolidate','customSheetViews','mergeCells','phoneticPr','conditionalFormatting',
            'dataValidations','hyperlinks','printOptions','pageMargins','pageSetup','headerFooter','rowBreaks',
            'colBreaks','customProperties','cellWatches','ignoredErrors','smartTags','drawing','legacyDrawing',
            'legacyDrawingHF','picture','oleObjects','controls','webPublishItems','tableParts','extLst')
        starts=[m.start() for name in later if (m:=re.search(rb'<(?:\w+:)?'+name.encode()+rb'\b',data))]
        if starts:
            pos=min(starts);data=data[:pos]+fragment(filter_node)+data[pos:]
        else:data=append_root_child(data,filter_node)
    cols=deepcopy(root.find(N+'cols')) if root.find(N+'cols') is not None else ET.Element(N+'cols')
    if not existing:
        revised=[];covered=False
        for col in cols:
            low,high=int(col.attrib['min']),int(col.attrib['max'])
            if not low<=column<=high:revised.append(col);continue
            covered=True
            if low<column:
                left=deepcopy(col);left.set('max',str(column-1));revised.append(left)
            center=deepcopy(col);center.set('min',str(column));center.set('max',str(column));center.set('width','15');center.set('customWidth','1');revised.append(center)
            if column<high:
                right=deepcopy(col);right.set('min',str(column+1));revised.append(right)
        if not covered:revised.append(ET.Element(N+'col',{'min':str(column),'max':str(column),'width':'15','customWidth':'1'}))
        cols[:]=sorted(revised,key=lambda c:int(c.attrib['min']))
        data=replace_element(data,'cols',fragment(cols),before='sheetData')
    return data,dict(column=column,column_letter=letter,header_row=header_row,last_data_row=last_data_row,
        flagged_parent_rows=sorted(row for row,review in flags.items() if review),
        reused_existing_column=bool(existing))


def _workbook_sheet_order(data,parts,names,new_nodes):
    old_names=list(parts)
    node=ET.fromstring(data).find(N+'sheets')
    original={s.attrib['name']:s for s in node}
    ordered=ET.Element(N+'sheets')
    for name in names:ordered.append(deepcopy(new_nodes.get(name,original.get(name))))
    data=replace_element(data,'sheets',fragment(ordered))
    # Names scoped by localSheetId use tab INDEX, unlike immutable sheetId.
    def scoped(match):
        raw=match.group()
        return re.sub(rb'\blocalSheetId="(\d+)"',lambda m:
            f'localSheetId="{names.index(old_names[int(m.group(1))])}"'.encode(),raw)
    data=re.sub(rb'<(?:\w+:)?definedName\b[^>]*>',scoped,data)
    views=re.search(rb'<(?:\w+:)?workbookView\b[^>]*>',data)
    if views:
        raw=views.group()
        for attr in (b'activeTab',b'firstSheet'):
            raw=re.sub(rb'\b'+attr+rb'="(\d+)"',lambda m:
                attr+b'="'+str(names.index(old_names[int(m.group(1))])).encode()+b'"',raw)
        data=data[:views.start()]+raw+data[views.end():]
    return data


def _app_sheet_names(data,names):
    root=ET.fromstring(data);ep='{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}'
    vt='{http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes}'
    heading=root.find(ep+'HeadingPairs');titles=root.find(ep+'TitlesOfParts')
    if heading is None or titles is None:return data
    variants=list(heading.find(vt+'vector'));old_count=None
    for index,variant in enumerate(variants[:-1]):
        text=variant.find(vt+'lpstr')
        if text is not None and text.text=='Worksheets':
            count=variants[index+1].find(vt+'i4');old_count=int(count.text);count.text=str(len(names));break
    if old_count is None:return data
    vector=titles.find(vt+'vector');rest=list(vector)[old_count:]
    vector[:]=[ET.Element(vt+'lpstr') for _ in names]+rest
    for n,name in zip(vector,names):n.text=name
    vector.set('size',str(len(vector)))
    return fragment(root)


def assemble_aic_workpaper(resource_pro,concur_source,state_source,routing,output_dir,*,
        ims_sheet='AIC IMS',header_row=1,last_data_row=None,concur_header_row=1,
        concur_source_sheet=None,overwrite_output=False):
    identity=monthly_identity(resource_pro)
    source=Path(resource_pro).resolve();output=Path(output_dir).resolve()/identity['output_filename']
    if output==source:raise ValueError('Original Resource Pro workbook must not be overwritten')
    if output.exists() and not overwrite_output:raise FileExistsError(output)
    records=routing['records']
    if any(r['needs_human_review'] is None for r in records):
        raise ReviewPolicyRequired('Outstanding review display policy must be explicit before workbook publication')
    if any(not isinstance(r['needs_human_review'],bool) for r in records):raise ValueError('Review decisions must be explicit booleans')
    if len({r['ims_transaction_id'] for r in records})!=len(records):raise ValueError('Duplicate IMS parent ownership records')
    for r in records:
        concur_supported=r['concur_attempt']['support_status']=='SUPPORTED'
        state_supported=(r.get('state_payments_result') or {}).get('support_status')=='SUPPORTED_BY_STATE_PAYMENTS'
        if concur_supported and state_supported:raise ValueError('Double source ownership')
        expected='CONCUR' if concur_supported else 'STATE_PAYMENTS' if state_supported else None
        if r['source_owner']!=expected:raise ValueError('Inconsistent source owner')
        if r['ims_source']['source_sheet']!=ims_sheet:raise ValueError('IMS row provenance points to another worksheet')
    concur_refs=_unique_refs(records,'CONCUR');state_refs=_unique_refs(records,'STATE_PAYMENTS')
    if concur_refs!=routing['concur_evidence_refs'] or state_refs!=routing['state_payment_evidence_refs']:
        raise ValueError('Accepted evidence references disagree with ownership records')
    snapshots={str(Path(p).resolve()):_hash(p) for p in (resource_pro,concur_source,state_source)}
    for refs,path in ((concur_refs,concur_source),(state_refs,state_source)):
        for ref in refs:
            if Path(ref['source_file']).resolve()!=Path(path).resolve():raise ValueError('Evidence belongs to another source workbook')
            if ref.get('source_sha256') and ref['source_sha256']!=snapshots[str(Path(path).resolve())]:raise ValueError('Evidence workbook changed since verification')
    for label,path in (('resource_pro',resource_pro),('concur',concur_source),('state',state_source)):
        expected=routing.get('input_sha256',{}).get(label)
        if expected and expected!=snapshots[str(Path(path).resolve())]:raise ValueError('Production source snapshot changed')
    output.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(source) as base:
        parts=sheet_parts(base)
        if ims_sheet not in parts:raise ValueError('Missing IMS worksheet')
        names=list(parts);backup_names=[identity['concur_sheet'],identity['state_sheet']]
        # Reserved current-month tabs are replaced, never duplicated. Other
        # original tabs (including other months) retain their relative order.
        case_names={name.casefold():name for name in names}
        for wanted in backup_names:
            actual=case_names.get(wanted.casefold())
            if actual and actual!=wanted:raise ValueError('Reserved backup sheet has a conflicting case variant')
        order=[name for name in names if name not in backup_names]
        position=order.index(ims_sheet)+1;order[position:position]=backup_names
        patches={};new_members={};book_xml=base.read('xl/workbook.xml')
        ims_part=parts[ims_sheet]['part']
        last_data_row=last_data_row or max(int(r['ims_source']['source_row']) for r in records)
        patches[ims_part],flag_qa=_flag_sheet(base,base.read(ims_part),records,header_row,last_data_row)
        # AIC's inspected sheet is a normal range. Fail rather than damage an
        # unsupported structured table while silently adding an orphan column.
        if ET.fromstring(base.read(ims_part)).find(N+'tableParts') is not None:
            raise ValueError('Structured IMS tables require explicit range-preserving support')
        mini=openpyxl.Workbook();mini.remove(mini.active)
        properties=ET.fromstring(book_xml).find(N+'workbookPr')
        if properties is not None and properties.attrib.get('date1904') in ('1','true'):mini.epoch=CALENDAR_MAC_1904
        if concur_source_sheet is None:
            if concur_refs:concur_source_sheet=concur_refs[0]['source_sheet']
            else:
                with ZipFile(concur_source) as z:
                    layouts=sheet_parts(z);concur_source_sheet='Page1_1' if 'Page1_1' in layouts else 'Sheet1'
        for refs,sheet in ((concur_refs,concur_source_sheet),(state_refs,'Sheet1')):
            if any(r['source_sheet']!=sheet for r in refs):raise ValueError('Multiple evidence worksheet layouts in one backup')
        backup_qa=[copy_backup_sheet(mini,backup_names[0],concur_source,concur_refs,source_sheet=concur_source_sheet,header_row=concur_header_row),
            copy_backup_sheet(mini,backup_names[1],state_source,state_refs,source_sheet='Sheet1')]
        raw_numeric={title:qa.pop('_raw_numeric_cells') for title,qa in zip(backup_names,backup_qa)}
        stream=io.BytesIO();mini.save(stream);mini.close()
        with ZipFile(stream) as added:
            patches['xl/styles.xml'],style_map=merge_styles(base.read('xl/styles.xml'),added.read('xl/styles.xml'))
            added_parts=sheet_parts(added);rel_data=base.read('xl/_rels/workbook.xml.rels');content=base.read('[Content_Types].xml')
            existing_rids={r.attrib['Id'] for r in ET.fromstring(rel_data)}
            next_rid=max([0]+[int(m.group(1)) for rid in existing_rids if (m:=re.fullmatch(r'rId(\d+)',rid))])+1
            next_sid=max(int(p['sheet_id']) for p in parts.values())+1
            next_part=max([0]+[int(m.group(1)) for name in base.namelist() if (m:=re.fullmatch(r'xl/worksheets/sheet(\d+)\.xml',name))])+1
            new_nodes={}
            for title in backup_names:
                xml=remap_sheet_styles(added.read(added_parts[title]['part']),style_map,raw_numeric[title])
                if title in parts:
                    patches[parts[title]['part']]=xml
                else:
                    target=f'xl/worksheets/sheet{next_part}.xml';next_part+=1
                    rid=f'rId{next_rid}';next_rid+=1
                    new_members[target]=xml
                    new_nodes[title]=ET.Element(N+'sheet',{'name':title,'sheetId':str(next_sid),'{'+OFFICE_REL+'}id':rid});next_sid+=1
                    rel_data=append_root_child(rel_data,ET.Element('{'+PACKAGE_REL+'}Relationship',{'Id':rid,
                        'Type':OFFICE_REL+'/worksheet','Target':target[3:]}))
                    content=append_root_child(content,ET.Element('{'+CONTENT+'}Override',{'PartName':'/'+target,
                        'ContentType':'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'}))
            patches['xl/_rels/workbook.xml.rels']=rel_data;patches['[Content_Types].xml']=content
            patches['xl/workbook.xml']=_workbook_sheet_order(book_xml,parts,order,new_nodes)
            if 'docProps/app.xml' in base.namelist():patches['docProps/app.xml']=_app_sheet_names(base.read('docProps/app.xml'),order)
        qa=dict(output_path=str(output),identity=identity,ims_sheet=ims_sheet,sheet_order=order,
            unverified=flag_qa,concur_backup=backup_qa[0],state_backup=backup_qa[1],
            changed_original_parts=sorted(patches),new_parts=sorted(new_members),input_sha256=snapshots,
            backup_values='Original source cached values, all columns; formula caches frozen to avoid relocated references',
            rerun_behavior='Replace reserved month backups; reuse far-right unverified column; existing output needs explicit overwrite')
        with tempfile.NamedTemporaryFile(dir=output.parent,suffix='.xlsx',delete=False) as temporary:temp=Path(temporary.name)
        try:
            with ZipFile(temp,'w') as destination:
                for info in base.infolist():
                    if info.filename in patches:destination.writestr(info,patches[info.filename])
                    else:
                        with base.open(info) as original,destination.open(info,'w') as target:
                            shutil.copyfileobj(original,target,1024*1024)
                for name,data in new_members.items():destination.writestr(name,data)
            if any(_hash(path)!=sha for path,sha in snapshots.items()):raise ValueError('Source changed during workbook assembly')
            from .qa_aic_workpaper import validate_workbook
            qa['preservation_qa']=validate_workbook(source,temp,concur_source,state_source,routing,qa)
            temp.replace(output)
        finally:
            if temp.exists():temp.unlink()
    return qa
