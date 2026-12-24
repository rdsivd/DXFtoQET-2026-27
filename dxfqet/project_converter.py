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

    """Create editable native QET 0.200 Line shapes for standalone CAD geometry.

    Original frame INSERT geometry is excluded. Curves are tessellated.

    """

    from collections import Counter

    from ezdxf import bbox

    report = Counter()

    diagrams = root.findall('diagram')

    bounds = [_frame_extents(frame) for frame in frames]

    margin = 20.0

    for entity in doc.modelspace():

        kind = entity.dxftype()

        if kind == 'INSERT':

            continue

        if kind not in ('LINE', 'LWPOLYLINE', 'POLYLINE', 'CIRCLE', 'ARC',

                        'ELLIPSE', 'SPLINE', 'SOLID', 'TRACE', '3DFACE'):

            report['not_converted_' + kind] += 1

            continue

        try:

            box = bbox.extents([entity], fast=False)

            if not box.has_data:

                report['no_bounds_' + kind] += 1

                continue

            eligible = [i for i, (x0, y0, x1, y1) in enumerate(bounds)

                        if box.extmin.x >= x0-margin and box.extmin.y >= y0-margin

                        and box.extmax.x <= x1+margin and box.extmax.y <= y1+margin]

            if len(eligible) != 1:

                report['outside_or_ambiguous_' + kind] += 1

                continue

            index = eligible[0]

            x0, y0, x1, y1 = bounds[index]

            def line_segments(obj):

                typ = obj.dxftype()

                if typ == 'LINE':

                    a, b = obj.dxf.start, obj.dxf.end

                    return [((a.x, a.y), (b.x, b.y))]

                if typ == 'LWPOLYLINE':

                    parts = []

                    for sub in obj.virtual_entities():

                        parts.extend(line_segments(sub))

                    return parts

                if typ == 'POLYLINE':

                    if not obj.is_2d_polyline:

                        raise ValueError('3D POLYLINE not supported')

                    pts = [(v.dxf.location.x, v.dxf.location.y) for v in obj.vertices]

                    if obj.is_closed and pts:

                        pts.append(pts[0])

                    return list(zip(pts, pts[1:]))

                if typ in ('CIRCLE', 'ARC'):

                    c = obj.dxf.center

                    radius = abs(float(obj.dxf.radius))

                    start = 0.0 if typ == 'CIRCLE' else float(obj.dxf.start_angle)

                    sweep = 360.0 if typ == 'CIRCLE' else (float(obj.dxf.end_angle)-start) % 360.0

                    n = max(16, int(math.ceil(sweep/3.0)))

                    pts = [(c.x + radius*math.cos(math.radians(start+sweep*j/n)),

                            c.y + radius*math.sin(math.radians(start+sweep*j/n))) for j in range(n+1)]

                    return list(zip(pts, pts[1:]))

                if typ in ('ELLIPSE', 'SPLINE'):

                    pts = [(v.x, v.y) for v in obj.flattening(0.25)]

                    return list(zip(pts, pts[1:]))

                if typ in ('SOLID', 'TRACE', '3DFACE'):

                    pts = [(obj.dxf.get('vtx'+str(j)).x, obj.dxf.get('vtx'+str(j)).y) for j in range(4)]

                    return list(zip(pts, pts[1:]+pts[:1]))

                raise ValueError('Unsupported type ' + typ)

            pairs = line_segments(entity)

            shapes = diagrams[index].find('shapes')

            if shapes is None:

                shapes = ET.SubElement(diagrams[index], 'shapes')

            ox = float((styles or {}).get('project_offset_x', 0)) if isinstance(styles, dict) else 0.0

            oy = float((styles or {}).get('project_offset_y', 0)) if isinstance(styles, dict) else 0.0

            for a, b in pairs:

                shape = ET.SubElement(shapes, 'shape', {

                    'type':'Line', 'uuid':_uid(), 'closed':'0', 'is_movable':'1',

                    'layer':'50', 'z':'0',

                    'x1':f'{30.0+(a[0]-x0)*scale+ox:.3f}',

                    'y1':f'{30.0+(y1-a[1])*scale+oy:.3f}',

                    'x2':f'{30.0+(b[0]-x0)*scale+ox:.3f}',

                    'y2':f'{30.0+(y1-b[1])*scale+oy:.3f}'})

                ET.SubElement(shape, 'pen', {'color':'#000000', 'style':'SolidLine', 'widthF':'1'})

                ET.SubElement(shape, 'brush', {'color':'#000000', 'style':'NoBrush'})

                report['native_line_segments'] += 1

            report['converted_' + kind] += 1

        except Exception as exc:

            report['error_' + kind] += 1

            warnings.append(f'Native geometry {kind} handle={entity.dxf.handle}: {exc}')

    if log:

        log('[PROJECT GEOMETRY v1.025.0] ' + str(dict(report)))

    if any(k.startswith(('not_converted_', 'error_', 'outside_or_ambiguous_')) for k in report):

        warnings.append('Some DXF entities are not represented as native shapes; see geometry report.')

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







def _nested_inserts(insert, doc, warnings, ancestry=(), depth=0):

    """Yield transformed INSERT instances, including nested references.



    ezdxf virtual_entities applies parent insertion transforms (including

    basepoint, rotation and nonuniform scale) to child INSERTs.

    """

    name = str(insert.dxf.name)

    if name.casefold() in ancestry:

        warnings.append(f'Circular block reference skipped: {name}')

        return

    if depth >= 24:

        warnings.append(f'Nested block depth limit (24): {name}')

        return

    if name not in doc.blocks:

        warnings.append(f'Unresolved nested block: {name}')

        return

    yield insert

    chain = ancestry + (name.casefold(),)

    try:

        children = insert.virtual_entities()

        for child in children:

            if child.dxftype() == 'INSERT':

                yield from _nested_inserts(child, doc, warnings, chain, depth + 1)

    except Exception as exc:

        warnings.append(f'Nested INSERT expansion failed for {name}: {exc}')





def _instance_information(element, insert, doc):

    """Keep attributes on each QET instance, never on shared ELMT geometry."""

    info = element.find('elementInformations')

    if info is None:

        info = ET.SubElement(element, 'elementInformations')

    for tag, value in _attributes(insert, doc):

        if tag:

            ET.SubElement(info, 'elementInformation', {'name': tag}).text = value





def _diagnostic_element(name):

    """Native QET embedded ELMT for one block insertion (circle, cross, name)."""

    from xml.etree import ElementTree as ET

    e=ET.Element('definition', {'width':'300','height':'40','hotspot_x':'0','hotspot_y':'20',

         'type':'element','orientation':'dyyy','version':'0.8'})

    names=ET.SubElement(e,'names')

    ET.SubElement(names,'name',{'lang':'en'}).text=name

    ET.SubElement(e,'terminals')

    shapes=ET.SubElement(e,'description')

    ET.SubElement(shapes,'ellipse',{'x':'-6','y':'-6','width':'12','height':'12',

        'style':'line-style:normal;line-weight:normal;filling:none;color:black'})

    for x1,y1,x2,y2 in [(-6,0,6,0),(0,-6,0,6)]:

        ET.SubElement(shapes,'line',{'x1':str(x1),'y1':str(y1),'x2':str(x2),'y2':str(y2),

            'end1':'none','end2':'none','length1':'1.5','length2':'1.5',

            'style':'line-style:normal;line-weight:normal;color:black'})

    ET.SubElement(shapes,'text',{'x':'10','y':'4','size':'6','rotation':'0',

        'text':name[:120]})

    return e



def _project_visible_text(doc, frames, root, category, scale, styles, warnings, log, allowed_handles=None):

    """v1.026.4: visible CAD text and attribute flag handling."""

    import ezdxf

    from collections import Counter

    counts = Counter()

    margin = 20.0

    bounds = [_frame_extents(f) for f in frames]

    diagrams = root.findall('diagram')

    offsets = styles if isinstance(styles, dict) else {}

    ox = float(offsets.get('project_offset_x', 0))

    oy = float(offsets.get('project_offset_y', 0))

    def add_text(entity, kind):

        try:

            if (kind in ('ATTRIB', 'ATTDEF') and bool(int(entity.dxf.get('flags', 0)) & 1)) or (kind not in ('ATTRIB', 'ATTDEF') and int(entity.dxf.get('invisible', 0))):

                counts['hidden_' + kind] += 1

                return

            value = (entity.plain_text() if kind == 'MTEXT' else str(entity.dxf.get('text', '')))

            if not value.strip():

                counts['empty_' + kind] += 1

                return

            point = entity.dxf.insert

            eligible = [i for i,(a,b,c,d) in enumerate(bounds)

                        if a-margin <= point.x <= c+margin and b-margin <= point.y <= d+margin]

            if len(eligible) != 1:

                counts['outside_' + kind] += 1

                return

            i = eligible[0]

            x0,y0,x1,y1 = bounds[i]

            px = 30.0 + (point.x-x0)*scale + ox

            py = 30.0 + (y1-point.y)*scale + oy

            height = max(1.0, abs(float(entity.dxf.get('char_height', 2.5) if kind == 'MTEXT' else entity.dxf.get('height', 2.5))) * scale)

            rotation = float(entity.dxf.get('rotation', 0))

            name = 'cad_text_%05d.elmt' % (sum(v for k,v in counts.items() if k.startswith('added_')) + 1)

            definition = ET.Element('definition', {'type':'element','width':'10','height':'10',

                'hotspot_x':'0','hotspot_y':'0','orientation':'dyyy','version':'0.100.0'})

            names = ET.SubElement(definition,'names')

            ET.SubElement(names,'name',{'lang':'en'}).text = name

            ET.SubElement(definition,'informations').text = 'CAD ' + kind + ' visible text'

            # Dynamic texts belong to the placed QET element, not its definition.

            description = ET.SubElement(definition, 'description')
            # v1.026.5: render CAD strings as native ELMT text primitives.
            # Dynamic text alone was present in XML but invisible in QET.
            for j, line in enumerate(value.replace('\\P', '\n').splitlines() or [value]):
                ET.SubElement(description, 'text', {
                    'x':'0', 'y':f'{(j+1)*height*1.3:.3f}',
                    'size':str(max(1, int(round(height)))),
                    'rotation':str(-rotation), 'text':line})

            ET.SubElement(category,'element',{'name':name}).append(definition)

            el = ET.SubElement(diagrams[i].find('elements'),'element', {'type':'embed://import/'+name,

                'uuid':_uid(),'x':f'{px:.3f}','y':f'{py:.3f}','orientation':'0',

                'z':'20','is_movable':'1','freezeLabel':'false','prefix':''})

            for tag in ('terminals','inputs','elementInformations','dynamic_texts','texts_groups'):

                ET.SubElement(el,tag)

            dynamic_texts = el.find('dynamic_texts')

            for j, line in enumerate(value.replace('\\P', '\n').splitlines() or [value]):

                dt = ET.SubElement(dynamic_texts, 'dynamic_text', {

                    'uuid': _uid(), 'x': '0', 'y': f'{j*height*1.3:.3f}',

                    'z': '20', 'rotation': str(-rotation), 'text_width': '-1',

                    'Halignment': 'AlignLeft', 'Valignment': 'AlignTop',

                    'frame': 'false', 'keep_visual_rotation': 'false',

                    'text_from': 'UserText',

                    'font': f'Liberation Sans,{max(1,int(round(height)))},-1,5,50,0,0,0,0,0,Regular'})

                ET.SubElement(dt, 'text').text = line

            counts['added_' + kind] += 1

        except Exception as exc:

            counts['error_' + kind] += 1

            warnings.append('CAD text conversion: '+str(exc))

    # Preserve frame and outside-frame filtering already applied to geometry.

    frame_handles = {f.dxf.handle for f in frames}

    def walk_insert(insert, depth=0, ancestors=()):

        if depth >= 24:

            counts['nested_depth_limit'] += 1

            return

        name = str(insert.dxf.name)

        if name.casefold() in ancestors:

            counts['nested_cycle'] += 1

            return

        # Explicit ATTRIBs are per insertion; ATTDEF is only a fallback.

        attributes = list(getattr(insert, 'attribs', ()))

        tags = {str(a.dxf.get('tag', '')).casefold() for a in attributes}

        for att in attributes:

            add_text(att, 'ATTRIB')

        try:

            virtuals = list(insert.virtual_entities())

        except Exception as exc:

            counts['virtual_entity_errors'] += 1

            warnings.append('CAD block text expansion ' + name + ': ' + str(exc))

            return

        for item in virtuals:

            kind = item.dxftype()

            if kind in ('TEXT', 'MTEXT'):

                add_text(item, kind)

            elif kind == 'ATTDEF':

                tag = str(item.dxf.get('tag', '')).casefold()

                if tag not in tags and not int(item.dxf.get('flags', 0)) & 1:

                    add_text(item, 'ATTDEF')

            elif kind == 'INSERT':

                walk_insert(item, depth + 1, ancestors + (name.casefold(),))

    for entity in doc.modelspace():

        kind = entity.dxftype()

        if kind in ('TEXT', 'MTEXT'):

            add_text(entity, kind)

        elif kind == 'INSERT':

            handle = entity.dxf.handle

            if handle in frame_handles or (allowed_handles is not None and handle not in allowed_handles):

                counts['skipped_insert'] += 1

                continue

            walk_insert(entity)

    if log:

        log('[PROJECT TEXT v1.026.4] ' + str(dict(counts)))

    return dict(counts)



def convert_project(source, destination, template, *, scale=1.0, styles=None, log=None, frame_names=None, columns=None, rows=None, diagnostic=False, titleblock_path=None, colsize=None, rowsize=None, show_col_headers=True, show_row_headers=True, keep_grid=True):

    import ezdxf

    from ezdxf.addons import Importer

    source, destination = Path(source), Path(destination)

    doc = ezdxf.readfile(str(source))

    # v1.008: create and reopen the complete ELMT reference before folio processing.

    # This reference is kept beside the QET output for visual regression testing.

    full_elmt = destination.with_name(destination.stem + '_full.elmt')

    # v1.024.0: project-only block boundary filtering, in CAD units.

    from ezdxf import bbox as _bbox

    _frameset = {n.casefold() for n in (frame_names or ['EPLFRAME'])}

    _model = doc.modelspace()

    _frames = [e for e in _model if e.dxftype() == 'INSERT' and e.dxf.name.casefold() in _frameset]

    if not _frames:

        raise ValueError('No recognized frame INSERT for project filtering')

    _regions = [_frame_extents(e) for e in _frames]

    _keep_handles = set()

    _excluded = []

    for _entity in list(_model):

        if _entity.dxftype() != 'INSERT':

            continue

        if _entity.dxf.name.casefold() in _frameset:

            _keep_handles.add(_entity.dxf.handle)

            continue

        try:

            _box = _bbox.extents([_entity], fast=False)

            if not _box.has_data:

                raise ValueError('empty bounding box')

            _x0, _y0 = _box.extmin.x, _box.extmin.y

            _x1, _y1 = _box.extmax.x, _box.extmax.y

            _valid = any(_x0 >= a-20 and _y0 >= b-20 and

                         _x1 <= c+20 and _y1 <= d+20

                         for a,b,c,d in _regions)

        except Exception as _exc:

            # Fail closed: never allow unverified geometry to skew positioning.

            _valid = False

            _excluded.append((_entity, 'bbox unavailable: ' + str(_exc)))

        if _valid:

            _keep_handles.add(_entity.dxf.handle)

        elif not any(e is _entity for e, _ in _excluded):

            _excluded.append((_entity, 'outside frame +20 CAD units'))

    for _entity, _reason in _excluded:

        if log:

            log(f'[PROJECT BLOCK FILTER v1.024.0] SKIP block={_entity.dxf.name} '

                f'handle={_entity.dxf.handle} layer={_entity.dxf.layer} '

                f'insert=({_entity.dxf.insert.x:.3f},{_entity.dxf.insert.y:.3f}) reason={_reason}')

    if log:

        log(f'[PROJECT BLOCK FILTER v1.024.0] retained={len(_keep_handles)} '

            f'excluded={len(_excluded)} margin=20 CAD units')

    # A temporary DXF is passed to the existing ELMT reader. The standalone

    # DXF->ELMT code and the original source DXF are never modified.

    with TemporaryDirectory(prefix='qet_project_filter_') as _tmp:

        _filtered_doc = ezdxf.readfile(str(source))

        for _entity in list(_filtered_doc.modelspace()):

            if (_entity.dxftype() == 'INSERT' and

                    _entity.dxf.handle not in _keep_handles):

                _filtered_doc.modelspace().delete_entity(_entity)

        _filtered_path = Path(_tmp) / 'filtered_project.dxf'

        _filtered_doc.saveas(str(_filtered_path))

        full_drawing = load_dxf(_filtered_path)

    export_element(full_drawing, full_elmt, scale=scale,

                   name=source.stem, styles=styles)

    full_root = ET.parse(full_elmt).getroot()

    if full_root.tag != 'definition':

        raise ValueError('Full ELMT conversion did not produce a QET definition')

    if log:

        log(f'[ELMT FULL] {full_elmt.name}: {len(list(full_root))} XML sections')

    frameset = {n.casefold() for n in (frame_names or ['EPLFRAME'])}

    inserts = [e for e in doc.modelspace() if e.dxftype() == 'INSERT']

    frames = [e for e in inserts if e.dxf.name.casefold() in frameset]

    # Full ELMT coordinates are global; only one folio can safely use them.

    use_full_geometry = False  # v1.025.0: individual blocks and native folio shapes

    if not use_full_geometry and log:

        log('[ELMT FULL] Multi-folio/diagnostic: original geometry route retained')

    symbols = [e for e in inserts if e.dxf.name.casefold() not in frameset and e.dxf.handle in _keep_handles]

    # v1.007: keep top-level INSERTs intact. The shared DXF reader resolves

    # nested INSERT geometry recursively in one ELMT definition per parent.

    # Expanding children here and again in the reader loses parent context.

    nested_warnings = []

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

    selected_title = diagram_template.get('titleblocktemplate') or diagram_template.get('titleblocktemplateName')

    selected_collection = diagram_template.get('titleblocktemplateCollection', 'embedded')

    if titleblock_path:

        selected_path = Path(titleblock_path)

        if not selected_path.is_file() or selected_path.suffix.lower() != '.titleblock':

            raise ValueError(f'Selected QET titleblock not found: {selected_path}')

        selected_definition = ET.parse(selected_path).getroot()

        if selected_definition.tag != 'titleblocktemplate':

            raise ValueError('Selected file is not a QET titleblocktemplate')

        selected_title = selected_definition.get('name') or selected_path.stem

        selected_collection = 'embedded'



    templates = root.find('titleblocktemplates')

    if templates is None:

        templates = ET.Element('titleblocktemplates')

        root.insert(0, templates)

    if titleblock_path:

        for existing in list(templates):

            if existing.get('name') == selected_title:

                templates.remove(existing)

        templates.append(deepcopy(selected_definition))

    warnings = list(nested_warnings)

    unique = {}

    placed = 0

    if use_full_geometry:

        # Embed the actual, re-read ELMT definition in the project collection.

        # No second geometry exporter is used for the project drawing.

        full_name = 'project_full_geometry.elmt'

        ET.SubElement(category, 'element', {'name': full_name}).append(deepcopy(full_root))

    with TemporaryDirectory() as tmp:

        for index, frame in enumerate(frames):

            title_name = f'CAD_FRAME_{index+1:03d}'

            attrs = _attributes(frame, doc)

            if selected_title:

                title_name = selected_title

            else:

                templates.append(_frame_titleblock(title_name, attrs))

                warnings.append('No titleblock selected in QET project template; CAD fallback used')

            diagram = deepcopy(diagram_template)

            diagram.set('title', f'{source.stem} - {index+1}')

            diagram.set('uuid', _uid())

            diagram.set('order', str(index+1))

            diagram.set('titleblocktemplate', title_name)

            diagram.set('titleblocktemplateCollection', selected_collection if selected_title else 'embedded')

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

            colsize = float(colsize) if colsize is not None else float(diagram.get('colsize', '200'))

            rowsize = float(rowsize) if rowsize is not None else float(diagram.get('rowsize', '140'))

            if scale <= 0 or colsize <= 0 or rowsize <= 0:

                raise ValueError('Project scale and page cell dimensions must be positive')

            frame_width = (max_x - min_x) * scale

            frame_height = (max_y - min_y) * scale

            if frame_width <= 0 or frame_height <= 0:

                raise ValueError('Frame has invalid bounds')

            # The titleblock is a separate QET grid, not a placed element.

            # Its height is deducted from the total CAD frame height.

            title_definition = next((t for t in templates if t.get('name') == title_name), None)

            title_grid = title_definition.find('grid') if title_definition is not None else None

            row_tokens = (title_grid.get('rows', '') if title_grid is not None else '').split(';')

            title_height = sum(float(token) for token in row_tokens if token.strip())

            drawing_height = frame_height - title_height if not selected_title else frame_height

            if drawing_height <= 0:

                raise ValueError('Titleblock height exceeds the fixed frame height')

            page_cols = int(columns) if columns is not None else min(10,max(1,math.ceil(frame_width / colsize)))

            page_rows = int(rows) if rows is not None else max(1,math.ceil(drawing_height / rowsize))

            if not 1 <= page_cols <= 10 or not 1 <= page_rows <= 100:

                raise ValueError('Project Columns must be 1..10 and Rows 1..100')

            # Increase per-column width instead of adding more than ten columns.

            colsize = colsize if keep_grid else max(colsize,frame_width/page_cols)

            diagram.set('colsize',f'{colsize:.3f}')

            rowsize = rowsize if keep_grid else max(rowsize,drawing_height/page_rows)

            diagram.set('rowsize',f'{rowsize:.3f}')

            diagram.set('displaycols', 'true' if show_col_headers else 'false')

            diagram.set('displayrows', 'true' if show_row_headers else 'false')

            diagram.set('cols', str(page_cols))

            diagram.set('rows', str(page_rows))

            diagram.set('height', str(page_rows * rowsize))

            warnings.append(f'Frame {index+1}: {frame_width:.1f} x {frame_height:.1f} QET units; '

                            f'drawing {drawing_height:.1f}, titleblock {title_height:.1f}')

            if use_full_geometry:

                # QET element coordinates refer to the ELMT hotspot.

                # Offset is explicitly configurable for visual calibration.

                hx = float(full_root.get('hotspot_x', '0'))

                hy = float(full_root.get('hotspot_y', '0'))

                offset_x = float((styles or {}).get('project_offset_x', 0)) if isinstance(styles, dict) else 0.0

                offset_y = float((styles or {}).get('project_offset_y', 0)) if isinstance(styles, dict) else 0.0

                # v1.014: INSERT-only alignment. The original ELMT definition,

                # hotspot and all primitive coordinates remain untouched.

                # The original DXF/ELMT frame reference is local (0,0).

                # Experimental positioning test: DXF frame top-left to QET page origin.

                # Scale only the placement reference, never the ELMT geometry.

                # GRID ANCHORS v1.022.0: measured on QET sample: TL=(30,30),

                # BR=(cols*colsize+20, rows*rowsize+20).

                # Diagnostic only for BR: do not rescale ELMT geometry.

                anchor_tl_x, anchor_tl_y = 30.0, 30.0

                anchor_br_x = page_cols * colsize + 20.0

                anchor_br_y = page_rows * rowsize + 20.0

                reference_x, reference_y = -anchor_tl_x, -anchor_tl_y

                if log:

                    log(f'[GRID ANCHORS v1.022.0] cols={page_cols} colsize={colsize:.3f}; '

                        f'rows={page_rows} rowsize={rowsize:.3f}; '

                        f'TL=({anchor_tl_x:.3f},{anchor_tl_y:.3f}); '

                        f'BR=({anchor_br_x:.3f},{anchor_br_y:.3f}); '

                        f'span=({anchor_br_x-anchor_tl_x:.3f},{anchor_br_y-anchor_tl_y:.3f}); '

                        f'frame_size=({frame_width:.3f},{frame_height:.3f}); '

                        f'frame_minus_anchor_span=({frame_width-(anchor_br_x-anchor_tl_x):.3f},'

                        f'{frame_height-(anchor_br_y-anchor_tl_y):.3f}); ELMT unchanged')

                if log:

                    log(f'[POSITION TEST v1.021.0] frame=({min_x:.3f},{max_y:.3f}); reference=({reference_x:.3f},{reference_y:.3f}); factor=2; ELMT unchanged')

                page_origin_x, page_origin_y = 0.0, 0.0

                shift_x = page_origin_x + hx - reference_x

                shift_y = page_origin_y + hy - reference_y

                insert_x = shift_x + offset_x

                insert_y = shift_y + offset_y

                if log:

                    log(f'[INSERT v1.014] ELMT hotspot=({hx:.3f},{hy:.3f}); '

                        f'ELMT reference=({reference_x:.3f},{reference_y:.3f}); '

                        f'QET page origin=({page_origin_x:.3f},{page_origin_y:.3f}); '

                        f'calculated shift=({shift_x:.3f},{shift_y:.3f}); '

                        f'user offset=({offset_x:.3f},{offset_y:.3f}); '

                        f'INSERT=({insert_x:.3f},{insert_y:.3f})')

                background = ET.SubElement(elements, 'element', {

                    'type': f'embed://import/{full_name}', 'uuid': _uid(),

                    'x': f'{insert_x:.3f}', 'y': f'{insert_y:.3f}', 'orientation': '0',

                    'z': '0', 'is_movable': '1', 'freezeLabel': 'false', 'prefix': ''})

                for tag in ('terminals', 'inputs', 'elementInformations',

                            'dynamic_texts', 'texts_groups'):

                    ET.SubElement(background, tag)

                if log:

                    log('[ELMT FULL] Embedded complete ELMT geometry in folio 1')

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

                if use_full_geometry:

                    # The full ELMT already contains this INSERT's geometry.

                    # Preserve its attributes in the full element's information

                    # collection, without creating empty QET placeholders.

                    record_id = f'insert_{placed+1:04d}'

                    info = background.find('elementInformations')

                    ET.SubElement(info, 'elementInformation', {'name': record_id + '_block'}).text = name

                    ET.SubElement(info, 'elementInformation', {'name': record_id + '_x'}).text = str(insert.dxf.insert.x)

                    ET.SubElement(info, 'elementInformation', {'name': record_id + '_y'}).text = str(insert.dxf.insert.y)

                    for tag, value in _attributes(insert, doc):

                        if tag:

                            ET.SubElement(info, 'elementInformation', {'name': record_id + '_' + tag}).text = value

                    placed += 1

                    continue

                if diagnostic and key not in unique:

                    elmt_name = f'block_{len(unique)+1:04d}.elmt'

                    definition = _diagnostic_element(name)

                    ET.SubElement(category, 'element', {'name':elmt_name}).append(definition)

                    unique[key] = (elmt_name, 0.0, 0.0)

                if key not in unique:

                    temporary = ezdxf.new('R2013')

                    importer = Importer(doc, temporary)

                    importer.import_blocks([name])

                    importer.finalize()

                    # Preserve nested INSERTs for the same load_dxf/export_element

                    # pipeline used by the standalone ELMT converter.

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

                x = 30.0 + (float(insert.dxf.insert.x)-frame_x)*scale + hotspot_x + (float((styles or {}).get('project_offset_x', 0)) if isinstance(styles, dict) else 0.0)

                y = 30.0 + (frame_y-float(insert.dxf.insert.y))*scale + hotspot_y + (float((styles or {}).get('project_offset_y', 0)) if isinstance(styles, dict) else 0.0)

                if not (0 <= x <= float(diagram.get('cols')) * colsize and

                        0 <= y <= float(diagram.get('rows')) * rowsize):

                    warnings.append(f'INSERT {name} outside frame bounds: ({x:.1f}, {y:.1f})')

                element = ET.SubElement(elements, 'element', {

                    'type':f'embed://import/{element_name}', 'uuid':_uid(),

                    'x':f'{x:.3f}', 'y':f'{y:.3f}', 'orientation':'0',

                    'z':'10', 'is_movable':'1', 'freezeLabel':'false', 'prefix':''})

                for tag in ('terminals','inputs','elementInformations','dynamic_texts','texts_groups'):

                    ET.SubElement(element,tag)

                _instance_information(element, insert, doc)

                placed += 1

            root.append(diagram)

        # PROJECT_GEOMETRY_V057: standalone Modelspace entities.

        geometry_report = ({'source': 'full_elmt'} if use_full_geometry else

                           _add_project_geometry(doc, frames, root, category,

                                                 tmp, scale, styles, warnings, log))



    _project_visible_text(doc, frames, root, category, scale, styles, warnings, log, _keep_handles)



    if not placed:

        warnings.append('No supported symbol INSERTs were placed')

    if not selected_title:

        warnings.append('Selected QET titleblock was absent from the project template; CAD fallback was used.')

    if not use_full_geometry:

        warnings.append('HATCH is not yet emitted as a native QET shape.')

    warnings.append('QET 0.200 native layer serialization is not yet implemented.')

    if len(frames)>1:

        warnings.append('Multiple frames: symbols assigned to nearest frame INSERT; verify manually.')

    visible_count = len(root.findall('.//dynamic_text'))

    if log:

        log(f'[PROJECT TEXT VERIFY v1.026.3] dynamic_text={visible_count}')

    if visible_count == 0:

        warnings.append('No visible QET dynamic_text objects were generated; inspect PROJECT TEXT counters.')

    ET.indent(root, space='  ')

    destination.parent.mkdir(parents=True,exist_ok=True)

    ET.ElementTree(root).write(destination,encoding='utf-8',xml_declaration=True)

    if log:

        log(f'[PROJECT] {len(frames)} folios; {len(unique)} unique elements; {placed} placed symbols')

        for warning in warnings:log('[WARNING] '+warning)

    return {'blocks':len(unique),'instances':placed,'folios':len(frames),

            'warnings':warnings,'output':str(destination), 'full_elmt':str(full_elmt)}

