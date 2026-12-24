"""Read-only DXF inventory and QET page plan. Requires ezdxf.
No geometry export or titleblock modification is performed here.
"""
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json

SCHEMA = 'dxfqet.project-analysis/1'

def vec(value):
    if value is None:
        return None
    return [float(value.x), float(value.y), float(getattr(value, 'z', 0))]

def attributes(insert):
    return [{'handle': a.dxf.handle, 'tag': a.dxf.tag,
             'value': a.dxf.text, 'position': vec(a.dxf.get('insert')),
             'height': a.dxf.get('height'), 'rotation': a.dxf.get('rotation', 0),
             'layer': a.dxf.layer} for a in insert.attribs]

def insertion(entity, space):
    d = entity.dxf
    return {'handle': d.handle, 'owner_space': space, 'block': d.name,
            'insert': vec(d.insert), 'rotation': float(d.get('rotation', 0)),
            'scale': [float(d.get('xscale', 1)), float(d.get('yscale', 1)), float(d.get('zscale', 1))],
            'extrusion': vec(d.get('extrusion')), 'layer': d.layer,
            'row_count': int(d.get('row_count', 1)), 'column_count': int(d.get('column_count', 1)),
            'row_spacing': float(d.get('row_spacing', 0)), 'column_spacing': float(d.get('column_spacing', 0)),
            'attributes': attributes(entity)}

def analyze(path):
    import ezdxf
    from ezdxf import bbox
    path = Path(path).resolve()
    doc = ezdxf.readfile(str(path))
    raw = path.read_bytes()
    result = {'schema': SCHEMA, 'source': str(path), 'sha256': hashlib.sha256(raw).hexdigest(),
              'dxf_version': doc.dxfversion, 'units_code': doc.header.get('$INSUNITS', 0),
              'blocks': {}, 'layouts': {}, 'insertions': [], 'warnings': []}
    for block in doc.blocks:
        if block.name.startswith('*'):
            continue
        result['blocks'][block.name] = {
            'base_point': vec(block.base_point),
            'flags': int(block.block.dxf.get('flags', 0)),
            'entity_types': dict(Counter(e.dxftype() for e in block)),
            'entities': [{'handle': e.dxf.handle, 'type': e.dxftype(), 'layer': e.dxf.layer,
                          **({'block': e.dxf.name, 'insert': vec(e.dxf.insert)} if e.dxftype() == 'INSERT' else {})}
                         for e in block],
            'attribute_definitions': [{'tag': e.dxf.tag, 'default': e.dxf.get('text', ''),
                                       'position': vec(e.dxf.insert), 'flags': e.dxf.get('flags', 0)}
                                      for e in block if e.dxftype() == 'ATTDEF']}
    for layout in doc.layouts:
        entities = list(layout)
        name = layout.name
        inserts = [insertion(e, name) for e in entities if e.dxftype() == 'INSERT']
        result['insertions'].extend(inserts)
        bounds = None
        try:
            box = bbox.extents(entities, fast=False)
            if box.has_data:
                bounds = {'min': vec(box.extmin), 'max': vec(box.extmax)}
        except Exception as exc:
            result['warnings'].append(f'{name}: bounds unavailable: {exc}')
        result['layouts'][name] = {'entity_count': len(entities),
            'entity_types': dict(Counter(e.dxftype() for e in entities)),
            'entity_handles': [e.dxf.handle for e in entities],
            'bounds': bounds, 'insert_handles': [i['handle'] for i in inserts]}
    for ins in result['insertions']:
        if ins['block'] not in result['blocks']:
            result['warnings'].append(f"Unresolved block definition: {ins['block']} ({ins['handle']})")
    return result

def plan_pages(analyses, selected_titleblock=None, page_width=None, page_height=None):
    """Plan populated layouts; identify EPLFRAME without destroying source data."""
    pages = []
    for analysis in analyses:
        layouts = analysis['layouts']
        papers = [n for n, d in layouts.items()
                  if n.casefold() != 'model' and d.get('entity_count', 0) > 0]
        model = next((n for n in layouts if n.casefold() == 'model'), None)
        candidates = papers if papers else ([model] if model and layouts[model].get('entity_count', 0) else [])
        for layout in candidates:
            data = layouts[layout]
            frames = [i for i in analysis.get('insertions', [])
                      if i.get('owner_space') == layout and i.get('block', '').casefold() == 'eplframe']
            excluded = [i['handle'] for i in frames]
            values = [{ 'insert_handle': i['handle'], 'block': i['block'],
                        'attributes': {a['tag']: a['value'] for a in i.get('attributes', [])}}
                      for i in frames]
            handles = [h for h in data['entity_handles'] if h not in excluded]
            pages.append({'index': len(pages) + 1, 'source': analysis['source'],
                          'source_sha256': analysis['sha256'], 'layout': layout,
                          'entity_handles': data['entity_handles'],
                          'drawing_entity_handles': handles,
                          'bounds': data['bounds'], 'drawing_bounds': None,
                          'selected_qet_titleblock': selected_titleblock,
                          'page_width': page_width, 'page_height': page_height,
                          'scale': None, 'offset': None,
                          'status': 'requires_geometry_mapping',
                          'excluded_titleblock_handles': excluded,
                          'source_titleblock_values': values,
                          'page_value_pairs': {},
                          'notes': ['EPLFRAME INSERT excluded from drawing handles; original analysis retained.',
                                    'Drawing bounds, scale and page-value mapping are not yet validated.']})
    return {'schema': 'dxfqet.page-plan/1', 'pages': pages}

def write_sidecars(sources, directory, titleblock=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    analyses = [analyze(source) for source in sources]
    manifest = {'schema': SCHEMA, 'generated_utc': datetime.now(timezone.utc).isoformat(),
                'sources': [], 'page_plan': plan_pages(analyses, titleblock)}
    for i, item in enumerate(analyses, 1):
        name = f'source_{i:04d}_{item["sha256"][:12]}.json'
        (directory/name).write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding='utf-8')
        manifest['sources'].append({'file': name, 'source': item['source'], 'sha256': item['sha256']})
    (directory/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest
