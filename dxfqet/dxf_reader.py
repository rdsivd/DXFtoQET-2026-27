"""DXF importer with recursive INSERT resolution using ezdxf's virtual entities.

The virtual-entity API applies insert point, base point, rotation, scaling,
mirroring and row/column placements. Nested INSERTs are resolved recursively.
"""
import math
from pathlib import Path
from .model import Drawing, Shape

class Cancelled(Exception):
    pass

def _xy(v):
    return (float(v.x), float(v.y))

def _sample_arc(cx, cy, rx, ry, start, stop, n=48):
    # start/stop in radians; endpoints are included
    return [(cx + rx * math.cos(start + (stop-start)*i/n),
             cy + ry * math.sin(start + (stop-start)*i/n)) for i in range(n+1)]


def _resolved_text_anchor(entity):
    """Return the final, transformed WCS text alignment anchor.

    The entity may already be a virtual entity from a nested INSERT.
    ezdxf's get_placement() resolves the correct anchor for TEXT,
    ATTRIB and ATTDEF without reapplying the INSERT transformation.
    """
    dxf = entity.dxf
    try:
        alignment, insert, align = entity.get_placement()
        halign = int(dxf.get('halign', 0))
        valign = int(dxf.get('valign', 0))
        # For left/baseline, use insert. For centered/right/vertical
        # aligned text, the second point is the actual anchor.
        point = align if (halign or valign) and align is not None else insert
        if point is not None:
            return _xy(point)
    except (AttributeError, TypeError, ValueError):
        pass
    halign = int(dxf.get('halign', 0))
    valign = int(dxf.get('valign', 0))
    point = dxf.get('align_point', None) if (halign or valign) else None
    if point is None:
        point = dxf.insert
    return _xy(point)

def _flatten(entity, drawing, layer, curve_segments=64, depth=0):
    typ = entity.dxftype()
    a = entity.dxf
    if typ == 'HATCH':
        from .hatch_converter import hatch_shapes
        return hatch_shapes(entity, drawing, layer, depth)
    if typ == 'LINE':
        return Shape('polyline', [_xy(a.start), _xy(a.end)], layer=layer)
    if typ == 'POINT':
        p = _xy(a.location)
        return Shape('polyline', [p, (p[0]+0.01, p[1])], layer=layer)
    if typ == 'CIRCLE':
        p = _xy(a.center)
        r = float(a.radius)
        return Shape('polyline', _sample_arc(*p, r, r, 0, 2*math.pi, curve_segments), True, layer=layer)
    if typ == 'ARC':
        p = _xy(a.center)
        start, end = math.radians(a.start_angle), math.radians(a.end_angle)
        if end <= start: end += 2*math.pi
        return Shape('polyline', _sample_arc(*p, a.radius, a.radius, start, end, curve_segments), layer=layer)
    if typ == 'ELLIPSE':
        center = a.center
        major = a.major_axis
        ratio = float(a.ratio)
        minor = (-major.y*ratio, major.x*ratio)
        start, end = float(a.start_param), float(a.end_param)
        if end <= start: end += 2*math.pi
        pts = []
        for i in range(curve_segments+1):
            t = start + (end-start)*i/curve_segments
            pts.append((center.x+major.x*math.cos(t)+minor[0]*math.sin(t),
                        center.y+major.y*math.cos(t)+minor[1]*math.sin(t)))
        return Shape('polyline', pts, abs(end-start) >= 2*math.pi-1e-5, layer=layer)
    if typ == 'LWPOLYLINE':
        # ezdxf virtual_entities expands bulged segments into lines/arcs.
        try:
            parts = list(entity.virtual_entities())
            if parts and any(x.dxftype() == 'ARC' for x in parts):
                return [_flatten(x, drawing, layer, curve_segments, depth) for x in parts]
        except Exception as exc:
            drawing.warnings.append(f'LWPOLYLINE bulge: {exc}')
        return Shape('polyline', [(float(x),float(y)) for x,y,*_ in entity.get_points()],
                     bool(entity.closed), layer=layer)
    if typ == 'POLYLINE':
        if entity.is_polygon_mesh or entity.is_poly_face_mesh:
            drawing.warnings.append('3D POLYLINE mesh not supported')
            return None
        try:
            parts = list(entity.virtual_entities())
            if parts and any(x.dxftype() == 'ARC' for x in parts):
                return [_flatten(x, drawing, layer, curve_segments, depth) for x in parts]
        except Exception:
            pass
        return Shape('polyline', [_xy(v.dxf.location) for v in entity.vertices], bool(entity.is_closed), layer=layer)
    if typ in ('TEXT','ATTRIB','ATTDEF'):
# TEXT_CONVERSION_V030: alignment and rotation must be preserved.
        # Use align_point for non-left-justified AutoCAD text.
        halign = int(a.get('halign', 0))
        valign = int(a.get('valign', 0))
        point = _resolved_text_anchor(entity)  # BLOCK_TEXT_ANCHOR_V044
        return Shape('text', [point], text=str(a.text),
                     size=float(a.get('height', 1)), layer=layer,
                     rotation=float(a.get('rotation', 0)),
                     source_text_type=typ,
                     halign=halign, valign=valign,
                     attribute_tag=str(a.get('tag', '')).strip() if typ in ('ATTRIB','ATTDEF') else '')
    if typ == 'MTEXT':
        return Shape('text', [_xy(a.insert)], text=entity.plain_text(),
                     size=float(a.char_height), layer=layer,
                     rotation=float(a.get('rotation', 0)),
                     source_text_type='MTEXT',
                     halign=(int(a.get('attachment_point', 1))-1)%3,
                     valign=10+(int(a.get('attachment_point', 1))-1)//3)
    if typ in ('SPLINE','HELIX'):
        try:
            pts = [_xy(p) for p in entity.flattening(0.05)]
            return Shape('polyline', pts, layer=layer)
        except Exception as exc:
            drawing.warnings.append(f'{typ} cannot flatten: {exc}')
            return None
    if typ in ('SOLID','TRACE','3DFACE'):
        try:
            # ezdxf SOLID/TRACE/3DFACE vertices are entity.dxf.vtx0..vtx3.
            pts = [_xy(entity.dxf.get(f'vtx{i}')) for i in range(4)]
            if pts[-1] == pts[-2]: pts.pop()
            return Shape('polyline', pts, True, layer=layer)
        except Exception as exc:
            drawing.warnings.append(f'{typ}: {exc}')
            return None
    # V1.015: resolve annotation display geometry without altering legacy shapes.
    if typ in ('DIMENSION', 'LEADER', 'MLEADER', 'MULTILEADER'):
        try:
            parts = list(entity.virtual_entities())
        except Exception as exc:
            drawing.warnings.append(f'[v1.015] {typ} handle={a.get("handle", "?")}: no render geometry ({exc})')
            return None
        shapes = []
        for part in parts:
            child_type = part.dxftype()
            if child_type in ('DIMENSION', 'LEADER', 'MLEADER', 'MULTILEADER'):
                drawing.warnings.append(f'[v1.015] Nested {child_type} in {typ}: skipped to avoid recursion')
                continue
            try:
                result = _flatten(part, drawing, layer, curve_segments, depth + 1)
                if result:
                    shapes.extend(result if isinstance(result, list) else [result])
            except Exception as exc:
                drawing.warnings.append(f'[v1.015] {typ} component {child_type}: {exc}')
        if not shapes:
            drawing.warnings.append(f'[v1.015] {typ} handle={a.get("handle", "?")}: no convertible display geometry')
        return shapes or None
    if typ == 'IMAGE':
        drawing.warnings.append(f'External raster IMAGE reference on layer {layer}: not embedded in ELMT (check linked image file). Other geometry remains convertible.')
        return None
    drawing.warnings.append(f'Unsupported DXF entity: {typ} on layer {layer}')
    return None

def load_dxf(path, *, max_depth=32, curve_segments=64, cancel=None):
    import ezdxf
    # SECURITY_DXF_LIMIT_V0351
    if Path(path).stat().st_size > 100 * 1024 * 1024:
        raise ValueError('DXF rejected: file exceeds 100 MB')
    doc = ezdxf.readfile(str(path))
    drawing = Drawing()
    drawing.source_entities = len(doc.modelspace())
    def visit(entity, depth=0, inherited_layer=None, ancestry=()):
        if cancel and cancel(): raise Cancelled()
        typ = entity.dxftype()
        layer = entity.dxf.get('layer', '0')
        if layer == '0' and inherited_layer: layer = inherited_layer
        if typ == 'INSERT':
            name = entity.dxf.name
            if name in ancestry:
                drawing.warnings.append(f'Circular INSERT reference: {" > ".join((*ancestry,name))}')
                return
            if depth >= max_depth:
                drawing.warnings.append(f'Maximum block depth {max_depth} reached at {name}')
                return
            if name not in doc.blocks:
                drawing.warnings.append(f'Missing block definition: {name}')
                return
            try:
                # multi_insert() handles MINSERT grids. virtual_entities() applies transforms.
                inserts = list(entity.multi_insert()) if getattr(entity, 'mcount', 1) > 1 else [entity]
                for ins in inserts:
                    for child in ins.virtual_entities():
                        visit(child, depth+1, layer, (*ancestry,name))
                for attr in entity.attribs:
                    visit(attr, depth+1, layer, (*ancestry,name))
            except Exception as exc:
                drawing.warnings.append(f'Block {name}: transformation failed: {exc}')
            return
        drawing.resolved_entities += 1
        result = _flatten(entity, drawing, layer, curve_segments, depth)
        if result:
            for s in (result if isinstance(result,list) else [result]):
                if s and s.points:
                    s.depth = depth
                    drawing.shapes.append(s)
    # V1.015: GROUP is a relationship, not a drawable entity.
    # Its members have already been visited through modelspace.
    try:
        for group_name, group in doc.groups:
            drawing.warnings.append(f'[v1.015 GROUP] {group_name}: {len(group)} member(s), no duplicate drawing')
    except Exception as exc:
        drawing.warnings.append(f'[v1.015 GROUP] membership inspection failed: {exc}')
    # PAPERSPACE_FALLBACK_V021: prefer Modelspace. Only when it produces
    # no supported shapes, try each actual Paperspace layout in order.
    # VIEWPORT entities are display windows, not drawable CAD geometry.
    for entity in doc.modelspace():
        if entity.dxftype() != 'VIEWPORT':
            visit(entity)
    if not drawing.shapes:
        model_warnings = drawing.warnings[:]
        model_resolved = drawing.resolved_entities
        candidates = []
        for layout in doc.layouts:
            if layout.name.casefold() == 'model':
                continue
            visible = [entity for entity in layout if entity.dxftype() != 'VIEWPORT']
            if not visible:
                continue
            trial = Drawing()
            # Reuse visit() and all existing nested INSERT, HATCH and style
            # handling by temporarily routing the closure to a trial drawing.
            drawing = trial
            for entity in visible:
                visit(entity)
            if trial.shapes:
                candidates.append((layout.name, trial))
        if candidates:
            name, selected = candidates[0]
            drawing = selected
            drawing.source_entities = len(doc.modelspace())
            drawing.warnings.insert(0,
                f'Modelspace contains no convertible geometry; using Paperspace layout: {name}')
            if len(candidates) > 1:
                drawing.warnings.append(
                    'Multiple Paperspace layouts contain geometry: ' +
                    ', '.join(layout_name for layout_name, _ in candidates) +
                    '. Only the first layout was exported.')
        else:
            drawing = Drawing()
            drawing.source_entities = len(doc.modelspace())
            drawing.resolved_entities = model_resolved
            drawing.warnings = model_warnings
            if any(layout.name.casefold() != 'model' for layout in doc.layouts):
                drawing.warnings.append('No convertible geometry in Modelspace or Paperspace layouts')
    return drawing
