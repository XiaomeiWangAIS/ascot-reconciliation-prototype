"""Conservative July-observed Description -> jurisdiction mapping.

No amount or State Payments Filing participates in extraction. This is a bounded
observed alias set, not a generic all-state/geographic/fuzzy scanner.
"""
import re

STATE_IDENTIFIED = 'STATE_IDENTIFIED'
STATE_NOT_IDENTIFIED = 'STATE_NOT_IDENTIFIED'
STATE_AMBIGUOUS = 'STATE_AMBIGUOUS'

OBSERVED_NAMES = {
    'New York':'NY', 'Kentucky':'KY', 'District of Columbia':'DC',
    'West Virginia':'WV', 'Utah':'UT', 'Louisiana':'LA', 'Illinois':'IL',
    'Arizona':'AZ', 'Michigan':'MI', 'Nevada':'NV', 'Colorado':'CO',
    'Maine':'ME', 'Massachusetts':'MA',
}
AGENCY_PREFIXES = {'MS Department of Revenue':'MS',
    'MN Dept of Labor & Industry-Financial Services':'MN'}
CITY_ALIASES = {'City of Chicago':('IL','City of Chicago'),
    'Joliet Fire Department':('IL','Joliet')}
GENERIC_AMBIGUOUS = {'state comptroller', 'division of workers compensation'}
VERSION = 'JULY_OBSERVED_1.0'


def _text(value):
    return ' '.join(str(value or '').strip().casefold().replace('’', "'").split())


def extract_state(description):
    """Return identity and exact triggers; never infer from a match/amount."""
    raw = str(description or '')
    hits = []
    for name, code in OBSERVED_NAMES.items():
        for match in re.finditer(r'\b'+re.escape(name)+r'\b', raw, re.I):
            hits.append(dict(state_code=code,trigger_text=match.group(),basis='OBSERVED_FULL_STATE_NAME'))
    normalized = _text(raw)
    for agency,code in AGENCY_PREFIXES.items():
        # Exact observed agency context, rather than arbitrary two-letter tokens.
        if normalized == _text(agency):
            match=re.search(r'\b'+code+r'\b',raw,re.I)
            hits.append(dict(state_code=code,trigger_text=match.group(),basis='OBSERVED_AGENCY_ABBREVIATION'))
    for agency,(code,trigger) in CITY_ALIASES.items():
        if normalized == _text(agency):
            match=re.search(r'\s+'.join(re.escape(word) for word in trigger.split()),raw,re.I)
            hits.append(dict(state_code=code,trigger_text=match.group(),basis='OBSERVED_CITY_ALIAS'))
    codes=sorted({h['state_code'] for h in hits})
    generic = normalized.replace("'", '') in GENERIC_AMBIGUOUS
    status = STATE_IDENTIFIED if len(codes)==1 else STATE_AMBIGUOUS if len(codes)>1 or generic else STATE_NOT_IDENTIFIED
    return dict(state_extraction_status=status,extracted_state=codes[0] if len(codes)==1 else None,
        state_mapping_basis=hits, candidate_states=codes, mapping_version=VERSION,
        mapping_note='Generic agency does not name a jurisdiction' if generic and not codes else None)
