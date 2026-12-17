"""Experimental frame-aware DXF -> QET project conversion (v0.53).

Uses the existing DXF -> ELMT reader/exporter unchanged. EPLFRAME (or other
configured frame blocks) becomes a native embedded QET titleblock template,
not a placed electrical element. One diagram is generated per frame INSERT.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from copy import deepcopy
import math
import xml.etree.ElementTree as ET

from .dxf_reader import load_dxf
from .qet_exporter import export_element


def _uid():
    return '{' + str(uuid4()) + '}'


def _frame_titleblock(name, attributes):
    """Native QET grid based on the CAD title strip, not element scale."""
    title = ET.Element('titleblocktemplate', {'name': name})
    ET.SubElement(title, 'information').text = 'AutoCAD title strip imported as QET grid'
    ET.SubElement(title, 'logos')
    attrs = [(str(k), str(v)) for k,v in attributes if str(k).strip()]
    # A4/A3-style compact title strip: five columns and four rows.
    # Cells are deliberately independent of the CAD-to-element scale.
    grid = ET.SubElement(title, 'grid', {
        'cols':'160px;r20%;r35%;r25%;160px;', 'rows':'30;30;30;30;'})
    values = [v for _,v in attrs if v.strip()]
    for i,(tag,value) in enumerate(attrs):
        row = i // 5
        col = i % 5
        if row >= 4:
            break
        field = ET.SubElement(grid,'field',{
            'name':f'cad_{i}', 'row':str(row),'col':str(col),
            'align':'left','valign':'center','fontsize':'9',
            'displaylabel':'false','hadjust':'true'})
        val=ET.SubElement(field,'value')
        ET.SubElement(val,'translation',{'lang':'en'}).text=value
        lab=ET.SubElement(field,'label')
        ET.SubElement(lab,'translation',{'lang':'en'}).text=tag
    return title


def _frame_extents(frame):
    """WCS extents of transformed frame geometry, including its basepoint.

    The block INSERT point alone is not the frame corner. The bounding box
    provides the left/top reference for a positive QET page coordinate system.
    """
    from ezdxf import bbox
    from ezdxf.math import Vec3
    try:
        box = bbox.extents(frame.virtual_entities(), fast=False)
        if box.has_data:
            return float(box.extmin.x), float(box.extmin.y), float(box.extmax.x), float(box.extmax.y)
    except Exception as exc:
        raise ValueError(f'Cannot determine frame bounds for {frame.dxf.name}: {exc}') from exc
    raise ValueError(f'Frame {frame.dxf.name} has no measurable geometry')


def _add_project_geometry(doc, frames, root, category, tmp, scale, styles, warnings, log):
    """Add non-INSERT modelspace objects as separate embedded QET elements.

    Uses the existing DXF reader/exporter unchanged. Every supported source
    entity is copied into its own temporary DXF; its WCS coordinates are
    preserved and translated relative to the folio's top-left origin.
    Unsupported objects are counted explicitly rather than silently dropped.
    """
    import ezdxf
    from ezdxf import bbox
    from ezdxf.addons import Importer
    from copy import deepcopy
    import json
    from collections import Counter
    supported = {'LINE','LWPOLYLINE','POLYLINE','ARC','CIRCLE','ELLIPSE',
                 'SPLINE','TEXT','MTEXT','HATCH','SOLID','TRACE','3DFACE'}
    report = Counter()
    frame_bounds = [_frame_extents(f) for f in frames]
    diagrams = root.findall('diagram')
    for entity in doc.modelspace():
        typ = entity.dxftype()
        if typ == 'INSERT':
            continue
        if typ not in supported:
            report['unsupported_' + typ] += 1
            continue
        try:
            bounds = bbox.extents([entity], fast=False)
            if not bounds.has_data:
                report['no_bounds_' + typ] += 1
                continue
            center_x = (bounds.extmin.x + bounds.extmax.x) / 2
            center_y = (bounds.extmin.y + bounds.extmax.y) / 2
            eligible = [i for i,(xmin,ymin,xmax,ymax) in enumerate(frame_bounds)
                        if xmin <= center_x <= xmax and ymin <= center_y <= ymax]
            if len(eligible) != 1:
                report['ambiguous_frame_' + typ] += 1
                continue
            index = eligible[0]
            xmin,ymin,xmax,ymax = frame_bounds[index]
            temporary = ezdxf.new('R2013')
            importer = Importer(doc, temporary)
            importer.import_entities([entity], temporary.modelspace())
            importer.finalize()
            # Geometry stays in CAD world coordinates. The QET element local
            # coordinates use the existing exporter, including its hotspot.
            path = Path(tmp) / f'project_geometry_{index}_{report["attempted"]:05d}.dxf'
            temporary.saveas(path)
            drawing = load_dxf(path)
            if not drawing.shapes:
                report['empty_' + typ] += 1
                continue
            filename = f'project_geometry_{index}_{report["attempted"]:05d}.elmt'
            elmt = Path(tmp) / filename
            export_element(drawing, elmt, scale=scale, name=typ, styles=styles)
            definition = ET.parse(elmt).getroot()
            ET.SubElement(category, 'element', {'name': filename}).append(definition)
            # World origin of the temporary DXF remains (0,0).
            # The definition's hotspot is used to position its local origin.
            # PROJECT_POSITION_V058: hotspot is the element's local anchor.
            # Subtract it to prevent double translation on the QET folio.
            x = -xmin * scale - float(definition.get('hotspot_x','0'))
            y = ymax * scale - float(definition.get('hotspot_y','0'))
            element = ET.SubElement(diagrams[index].find('elements'), 'element', {
                'type': f'embed://import/{filename}', 'uuid': _uid(),
                'x': f'{x:.3f}', 'y': f'{y:.3f}', 'orientation': '0',
                'z': '10', 'is_movable': '1', 'freezeLabel': 'false', 'prefix': ''})
            for child in ('terminals','inputs','elementInformations','dynamic_texts','texts_groups'):
                ET.SubElement(element, child)
            report['converted_' + typ] += 1
        except Exception as exc:
            report['failed_' + typ] += 1
            warnings.append(f'Project geometry {typ} handle {entity.dxf.get("handle", "?")}: {exc}')
        finally:
            report['attempted'] += 1
    if log:
        log('[PROJECT GEOMETRY] ' + ', '.join(f'{k}={v}' for k,v in sorted(report.items())))
    return dict(report)

def _attributes(insert, doc):
    attrs = [(str(a.dxf.get('tag','')), str(a.dxf.get('text',''))) for a in insert.attribs]
    seen = {tag.casefold() for tag, _ in attrs}
    if insert.dxf.name in doc.blocks:
        for a in doc.blocks[insert.dxf.name]:
            if a.dxftype() == 'ATTDEF':
                tag = str(a.dxf.get('tag',''))
                if tag.casefold() not in seen:
                    attrs.append((tag, str(a.dxf.get('text',''))))
                    seen.add(tag.casefold())
    return attrs


def convert_project(source, destination, template, *, scale=1.0, styles=None, log=None, frame_names=None):
    import ezdxf
    from ezdxf.addons import Importer
    source, destination = Path(source), Path(destination)
    doc = ezdxf.readfile(str(source))
    frameset = {n.casefold() for n in (frame_names or ['EPLFRAME'])}
    inserts = [e for e in doc.modelspace() if e.dxftype() == 'INSERT']
    frames = [e for e in inserts if e.dxf.name.casefold() in frameset]
    symbols = [e for e in inserts if e.dxf.name.casefold() not in frameset]
    if not frames:
        raise ValueError('No recognized frame INSERT. Configure frame block names before conversion.')
    root = ET.parse(template).getroot()
    root.set('title', source.stem)
    root.set('uuid', _uid())
    diagram_template = root.find('diagram')
    category = root.find('collection/category')
    if diagram_template is None or category is None:
        raise ValueError('Invalid QET project template')
    for old in root.findall('diagram'):
        root.remove(old)
    templates = root.find('titleblocktemplates')
    if templates is None:
        templates = ET.Element('titleblocktemplates')
        root.insert(0, templates)
    warnings = []
    unique = {}
    placed = 0
    with TemporaryDirectory() as tmp:
        for index, frame in enumerate(frames):
            title_name = f'CAD_FRAME_{index+1:03d}'
            attrs = _attributes(frame, doc)
            templates.append(_frame_titleblock(title_name, attrs))
            diagram = deepcopy(diagram_template)
            diagram.set('title', f'{source.stem} - {index+1}')
            diagram.set('uuid', _uid())
            diagram.set('order', str(index+1))
            diagram.set('titleblocktemplate', title_name)
            diagram.set('titleblocktemplateCollection', 'embedded')
            diagram.set('titleblocktemplateName', title_name)
            elements = diagram.find('elements')
            if elements is None:
                elements = ET.SubElement(diagram, 'elements')
            else:
                elements.clear()
            # PROJECT_PAGE_POSITION_V056: QET page origin is top-left (0,0).
            # Frame width is fixed; the titleblock uses that width independently.
            min_x, min_y, max_x, max_y = _frame_extents(frame)
            frame_x, frame_y = min_x, max_y
            colsize = float(diagram.get('colsize', '200'))
            rowsize = float(diagram.get('rowsize', '140'))
            if scale <= 0 or colsize <= 0 or rowsize <= 0:
                raise ValueError('Project scale and page cell dimensions must be positive')
            frame_width = (max_x - min_x) * scale
            frame_height = (max_y - min_y) * scale
            if frame_width <= 0 or frame_height <= 0:
                raise ValueError('Frame has invalid bounds')
            # The titleblock is a separate QET grid, not a placed element.
            # Its height is deducted from the total CAD frame height.
            title_grid = templates[-1].find('grid')
            row_tokens = (title_grid.get('rows', '') if title_grid is not None else '').split(';')
            title_height = sum(float(token) for token in row_tokens if token.strip())
            drawing_height = frame_height - title_height
            if drawing_height <= 0:
                raise ValueError('Titleblock height exceeds the fixed frame height')
            page_cols = max(1, math.ceil(frame_width / colsize))
            page_rows = max(1, math.ceil(drawing_height / rowsize))
            diagram.set('cols', str(page_cols))
            diagram.set('rows', str(page_rows))
            diagram.set('height', str(page_rows * rowsize))
            warnings.append(f'Frame {index+1}: {frame_width:.1f} x {frame_height:.1f} QET units; '
                            f'drawing {drawing_height:.1f}, titleblock {title_height:.1f}')
            # Frame-local coordinates, 1 CAD mm -> 2 QET drawing units when scale=2.
            # INSERT basepoints are already handled when defining ELMT geometry.
            for insert in symbols:
                name = insert.dxf.name
                if name not in doc.blocks:
                    warnings.append(f'Unresolved block: {name}')
                    continue
                # Multiple frames: choose the closest frame INSERT until
                # geometric frame bounds are available. Warn about ambiguity.
                nearest = min(range(len(frames)), key=lambda j:
                    (float(insert.dxf.insert.x)-float(frames[j].dxf.insert.x))**2 +
                    (float(insert.dxf.insert.y)-float(frames[j].dxf.insert.y))**2)
                if nearest != index:
                    continue
                key = (name, round(float(insert.dxf.get('xscale',1)),6),
                       round(float(insert.dxf.get('yscale',1)),6),
                       round(float(insert.dxf.get('rotation',0)),6))
                if key not in unique:
                    temporary = ezdxf.new('R2013')
                    importer = Importer(doc, temporary)
                    importer.import_blocks([name])
                    importer.finalize()
                    temporary.modelspace().add_blockref(name, (0,0), dxfattribs={
                        'xscale':key[1], 'yscale':key[2], 'rotation':key[3]})
                    path = Path(tmp) / f'block_{len(unique)+1}.dxf'
                    temporary.saveas(path)
                    drawing = load_dxf(path)
                    warnings.extend(f'{name}: {w}' for w in drawing.warnings)
                    if not drawing.shapes:
                        warnings.append(f'Block {name}: no supported geometry')
                        continue
                    elmt_name = f'block_{len(unique)+1:04d}.elmt'
                    elmt = Path(tmp) / elmt_name
                    export_element(drawing, elmt, scale=scale, name=name, styles=styles)
                    definition = ET.parse(elmt).getroot()
                    ET.SubElement(category, 'element', {'name':elmt_name}).append(definition)
                    # QET element placement is referenced to the element hotspot.
                    # The exported block geometry retains its own local origin.
                    unique[key] = (elmt_name,
                                   float(definition.get('hotspot_x', '0')),
                                   float(definition.get('hotspot_y', '0')))
                if key not in unique:
                    continue
                # No artificial margin. QET (0,0) is page top-left.
                # Compensate the local ELMT hotspot to align CAD block origin.
                element_name, hotspot_x, hotspot_y = unique[key]
                x = (float(insert.dxf.insert.x)-frame_x)*scale + hotspot_x
                y = (frame_y-float(insert.dxf.insert.y))*scale + hotspot_y
                if not (0 <= x <= float(diagram.get('cols')) * colsize and
                        0 <= y <= float(diagram.get('rows')) * rowsize):
                    warnings.append(f'INSERT {name} outside frame bounds: ({x:.1f}, {y:.1f})')
                element = ET.SubElement(elements, 'element', {
                    'type':f'embed://import/{element_name}', 'uuid':_uid(),
                    'x':f'{x:.3f}', 'y':f'{y:.3f}', 'orientation':'0',
                    'z':'10', 'is_movable':'1', 'freezeLabel':'false', 'prefix':''})
                for tag in ('terminals','inputs','elementInformations','dynamic_texts','texts_groups'):
                    ET.SubElement(element,tag)
                placed += 1
            root.append(diagram)
        # PROJECT_GEOMETRY_V057: standalone Modelspace entities.
        geometry_report = _add_project_geometry(doc, frames, root, category,
                                                 tmp, scale, styles, warnings, log)

    if not placed:
        warnings.append('No supported symbol INSERTs were placed')
    warnings.append('Titleblock is a native five-column QET grid; CAD cell geometry and attributes beyond 20 fields require mapping.')
    warnings.append('Standalone CAD lines, dimensions and texts are not yet assigned to folios.')
    warnings.append('QET 0.200 native layer serialization is not yet implemented.')
    if len(frames)>1:
        warnings.append('Multiple frames: symbols assigned to nearest frame INSERT; verify manually.')
    ET.indent(root, space='  ')
    destination.parent.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(destination,encoding='utf-8',xml_declaration=True)
    if log:
        log(f'[PROJECT] {len(frames)} folios; {len(unique)} unique elements; {placed} placed symbols')
        for warning in warnings:log('[WARNING] '+warning)
    return {'blocks':len(unique),'instances':placed,'folios':len(frames),
            'warnings':warnings,'output':str(destination)}
