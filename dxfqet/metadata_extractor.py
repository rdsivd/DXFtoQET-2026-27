"""Conservative DXF metadata extraction; never invent manufacturer or article number."""
import re
from pathlib import Path

MANUFACTURER_KEYS = {'MANUFACTURER','MFR','MFG','BRAND','FABRICANT','FABRIKANT','HERSTELLER','MAKE','VENDOR'}
ARTICLE_KEYS = {'ARTICLE','ARTICLE_NO','ARTICLE_NUMBER','ARTICLE_NR','ARTIKEL','ARTIKELNR',
                'ARTIKELNUMMER','PART_NUMBER','PART_NO','PARTNUMBER','PARTNO','MPN',
                'CATALOG_NUMBER','CATALOG_NO','CATNO','ORDER_NO','ORDER_NUMBER',
                'REFERENCE','REF','MANUFACTURER_REF','MODEL_NUMBER'}

def normalize(text):
    return re.sub(r'[^A-Z0-9]+','_',str(text).upper()).strip('_')

def extract_metadata(doc, drawing, source):
    """Read explicit block attributes, DXF header/custom properties, and labeled text.

    Returns only fields supported by QET. Conflicts are logged, never guessed.
    """
    candidates = {'manufacturer': [], 'manufacturer_reference': []}
    def add(key, value, origin):
        norm = normalize(key)
        field = 'manufacturer' if norm in MANUFACTURER_KEYS else (
            'manufacturer_reference' if norm in ARTICLE_KEYS else None)
        value = str(value or '').strip()
        if field and value and value not in ('-', '?'):
            candidates[field].append((value, origin))

    def examine_entity(entity, origin):
        typ = entity.dxftype()
        if typ in ('ATTRIB', 'ATTDEF'):
            add(entity.dxf.get('tag',''), entity.dxf.get('text',''), origin)
        if typ == 'INSERT':
            for attr in entity.attribs:
                examine_entity(attr, f'{origin}/INSERT:{entity.dxf.name}')
        if typ in ('TEXT', 'MTEXT'):
            text = entity.dxf.get('text','') if typ == 'TEXT' else entity.plain_text()
            match = re.match(r'^\s*([^:=]{2,40})\s*[:=]\s*(.+?)\s*$', str(text))
            if match:
                add(match.group(1), match.group(2), origin)

    for entity in doc.modelspace():
        examine_entity(entity, 'MODELSPACE')
    # Block definitions can carry defaults, but only use them if no explicit
    # modelspace/INSERT value exists. Avoid arbitrary unused library blocks.
    referenced = {entity.dxf.name for entity in doc.modelspace() if entity.dxftype() == 'INSERT'}
    for block in doc.blocks:
        if block.name not in referenced: continue
        for entity in block:
            if entity.dxftype() == 'ATTDEF':
                add(entity.dxf.get('tag',''), entity.dxf.get('text',''), f'BLOCK:{block.name}')
    for name, value in getattr(doc, 'header', {}).items():
        if isinstance(value, (str,int,float)):
            add(str(name).lstrip('$'), value, 'HEADER')
    try:
        for key,value in doc.header.custom_vars:
            add(key,value,'CUSTOM_HEADER')
    except (AttributeError, TypeError, ValueError):
        pass

    output={}
    for field, matches in candidates.items():
        # Priority: INSERT attributes / modelspace labels, then defaults/header.
        matches.sort(key=lambda m: (m[1].startswith('BLOCK:'),m[1]=='HEADER'))
        if not matches: continue
        chosen=matches[0][0]
        differing={value for value,_ in matches if value.casefold()!=chosen.casefold()}
        if differing:
            drawing.warnings.append(f'Conflicting {field}: selected {chosen!r}; other values: {sorted(differing)!r}')
        output[field]=chosen
    return output
