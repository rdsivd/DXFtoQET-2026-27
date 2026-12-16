"""Structural validation, not a substitute for opening in target QET version."""
import math
import xml.etree.ElementTree as ET

def validate_element(path):
    errors=[]
    try: root=ET.parse(path).getroot()
    except (ET.ParseError,OSError) as exc: return [str(exc)]
    if root.tag!='definition' or root.get('type')!='element': errors.append('Invalid root/type')
    for key in ('width','height','hotspot_x','hotspot_y'):
        try:
            v=float(root.attrib[key])
            if not math.isfinite(v): errors.append(f'Invalid {key}')
            if key in ('width','height') and (v<=0 or v%10!=0): errors.append(f'Invalid dimension {key}')
        except (KeyError,ValueError): errors.append(f'Missing or invalid {key}')
    if root.find('names/name') is None: errors.append('Missing element name')
    desc=root.find('description')
    if desc is None or len(desc)==0: errors.append('Missing geometry')
    else:
        # QET_VALIDATION_V029: v0.24+ generates rect primitives.
        allowed={'line','polygon','text','dynamic_text','rect','ellipse',
                 'circle','arc','terminal','input','output','conductors'}
        unexpected=sorted({e.tag for e in desc if e.tag not in allowed})
        if unexpected:
            errors.append('Unexpected geometry tags: '+', '.join(unexpected))
    return errors
