"""QET element XML exporter; intentionally conservative: lines, polygons, text.
No automatic electrical terminals are invented from CAD geometry.
"""
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from .qet_styles import QETStyles
from .geometry_optimizer import optimize_shapes, rectangle_bounds
from .post_optimizer import optimize_qet


def _fmt(n):
    return f'{float(n):.4f}'.rstrip('0').rstrip('.') or '0'

def export_element(drawing, destination, *, scale=1.0, name=None, margin=10, styles=None):
    styles = styles or QETStyles()
    if not math.isfinite(scale) or scale <= 0: raise ValueError('Scale must be positive and finite')
    bounds = drawing.bounds()
    if bounds is None: raise ValueError('No supported geometry to export')
    x0,y0,x1,y1 = bounds
    # ACAD_ORIGIN_V047: retain WCS origin. QET Y increases downward.
    left, right = x0*scale, x1*scale
    top, bottom = -y1*scale, -y0*scale
    # Hotspot is the CAD (0,0) point inside the QET canvas, not its center.
    # The margin and canvas size are independent of the exported coordinates.
    hotspot_x = math.ceil(max(0.0, -left) + margin)
    hotspot_y = math.ceil(max(0.0, -top) + margin)
    width = max(20, math.ceil((hotspot_x + max(0.0, right) + margin)/10)*10)
    height = max(20, math.ceil((hotspot_y + max(0.0, bottom) + margin)/10)*10)
    root = ET.Element('definition', {'type':'element','width':str(width),'height':str(height),
        'hotspot_x':str(hotspot_x),'hotspot_y':str(hotspot_y),'orientation':'dnnn',
        'version':'0.100.0'})
    names = ET.SubElement(root,'names')
    ET.SubElement(names,'name',{'lang':'en'}).text = name or Path(destination).stem
    ET.SubElement(root,'informations').text = 'Converted from DXF; verify before electrical use.'
    desc = ET.SubElement(root,'description')
    # QET drawing coordinates are relative to the hotspot; Y axis points down.
    def xy(p):
        # CAD (0,0) -> QET local (0,0), with Y-axis inversion only.
        return (p[0]*scale, -p[1]*scale)
    # GEOMETRY_OPTIMIZATION_V024
    for shape in optimize_shapes(drawing.shapes):
        style = styles.style(shape.depth)
        if getattr(shape, 'hatch_outline', False):
            # HATCH boundaries always use a thin visible line, regardless of
            # the configured block-level line weight. Preserve line color.
            import re
            style = re.sub(r'line-weight:[^;]*', 'line-weight:thin', style)
        if shape.filled:
            color = styles.colors[min(shape.depth, len(styles.colors)-1)]
            style = style.replace('filling:none', f'filling:{color}').replace('line-weight:thin', 'line-weight:none').replace('line-weight:normal', 'line-weight:none').replace('line-weight:ultra', 'line-weight:none').replace('line-weight:big', 'line-weight:none')
        # TEXT_CONVERSION_V030: preserve literal CAD text, including ATTRIB.
        # Do not rebind a literal to ElementInfo, which can render empty.
        # QET_LOCAL_ALIGNMENT_V049: alignment stays local when text is rotated.
        # QET_HALIGNMENT_V050: native dynamic_text XML uses Halignment.
        if shape.kind == 'text':
            x,y = xy(shape.points[0])
            size = max(0.5, min(200.0, float(shape.size)*scale))
            # TEXT_ROTATION_V039: AutoCAD 0=east, 90=north;
            # requested QET text convention 0=north, 90=east.
                        # TEXT_TYPES_V042: preserve pre-v0.40 ATTRIB orientation;
            # MTEXT in the supplied drawing is 180 degrees opposite to v0.41.
            cad_angle = float(getattr(shape, 'rotation', 0))
            source_type = getattr(shape, 'source_text_type', '')
            rotation = ((270.0 - cad_angle) if source_type == 'MTEXT' else (-cad_angle)) % 360.0  # ATTRIB rotation restored to v0.38
            ha = int(getattr(shape,'halign',0))
            va = int(getattr(shape,'valign',0))
            horizontal = 'AlignHCenter' if ha in (1,4) else ('AlignRight' if ha==2 else 'AlignLeft')
            vertical = ('AlignTop' if va == 10 else ('AlignVCenter' if va == 11 else 'AlignBottom')) if va >= 10 else ('AlignTop' if va == 3 else ('AlignVCenter' if va == 2 else 'AlignBottom'))
            # TEXT_ALIGNMENT_V036: MTEXT attachment 1-3 is TOP, 4-6 MIDDLE, 7-9 BOTTOM.
            attrs = {'x':_fmt(x),'y':_fmt(y),'z':'10','rotation':_fmt(rotation),
                     'text_width':'-1','Halignment':horizontal,
                     'Valignment':vertical,'frame':'false',
                     'keep_visual_rotation':'false', 'rotation_point_center':'false','text_from':'UserText',
                     'font':f'Arial,{size:.2f},-1,5,50,0,0,0,0,0'}
            node=ET.SubElement(desc,'dynamic_text',attrs)
            ET.SubElement(node,'text').text=shape.text
            continue
        pts = [xy(p) for p in shape.points]
        if len(pts) < 2: continue
        if shape.closed and len(pts)>2 and pts[-1] == pts[0]: pts.pop()
        if len(pts) == 2:
            ET.SubElement(desc,'line', {'x1':_fmt(pts[0][0]),'y1':_fmt(pts[0][1]),
                'x2':_fmt(pts[1][0]),'y2':_fmt(pts[1][1]),'antialias':'true', 'style':style})
        else:
            attrs = {'closed':str(shape.closed).lower(),'antialias':'true','style':style}
            for i,(x,y) in enumerate(pts,1):
                attrs[f'x{i}'] = _fmt(x)
                attrs[f'y{i}'] = _fmt(y)
            ET.SubElement(desc,'polygon',attrs)
    ET.indent(root,space='  ')
    path = Path(destination)
    path.parent.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    # POST_OPTIMIZATION_V025: optimize the completed QET XML
    optimize_qet(path)
    return path
