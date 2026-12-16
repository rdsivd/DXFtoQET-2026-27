"""Second pass over exported QET XML: group connected line chains regardless of order."""
import math
import xml.etree.ElementTree as ET
from collections import defaultdict


def optimize_qet(path, tolerance=1e-4):
    tree=ET.parse(path)
    root=tree.getroot()
    desc=root.find('description')
    if desc is None:return 0
    lines=[]
    for idx,e in enumerate(list(desc)):
        if e.tag!='line':continue
        try:
            a=(float(e.get('x1')),float(e.get('y1')))
            b=(float(e.get('x2')),float(e.get('y2')))
        except (TypeError,ValueError):continue
        if math.dist(a,b)<=tolerance:continue
        lines.append((idx,e,a,b))
    def key(p):return (round(p[0]/tolerance),round(p[1]/tolerance))
    # Preserve style, z, layer-related custom attributes; don't cross other
    # elements in the XML order because doing so can change visual stacking.
    groups=defaultdict(list)
    for index,e,a,b in lines:
        attrs=tuple(sorted((k,v) for k,v in e.attrib.items() if k not in ('x1','x2','y1','y2')))
        groups[attrs].append((index,e,a,b))
    replacements=[]
    for attrs,segments in groups.items():
        adjacency=defaultdict(list)
        for i,(_,_,a,b) in enumerate(segments):
            adjacency[key(a)].append((i,0))
            adjacency[key(b)].append((i,1))
        used=set()
        for i,(index,e,a,b) in enumerate(segments):
            if i in used:continue
            chain=[a,b];chosen=[i];used.add(i)
            for at_start in (False,True):
                while True:
                    endpoint=chain[0] if at_start else chain[-1]
                    matches=[(j,end) for j,end in adjacency[key(endpoint)] if j not in used]
                    # Branching/ambiguous junction: stop rather than guessing.
                    if len(matches)!=1:break
                    j,end=matches[0]
                    _,_,p,q=segments[j]
                    other=q if end==0 else p
                    if at_start:chain.insert(0,other)
                    else:chain.append(other)
                    used.add(j);chosen.append(j)
            if len(chosen)<2:continue
            closed=math.dist(chain[0],chain[-1])<=tolerance
            if closed:chain.pop()
            if len(chain)<3:continue
            node=ET.Element('polygon',dict(attrs))
            node.set('closed','true' if closed else 'false')
            for n,(x,y) in enumerate(chain,1):
                node.set(f'x{n}',f'{x:.4f}'.rstrip('0').rstrip('.') or '0')
                node.set(f'y{n}',f'{y:.4f}'.rstrip('0').rstrip('.') or '0')
            replacements.append((min(segments[j][0] for j in chosen),node,[segments[j][1] for j in chosen]))
    if not replacements:return 0
    original=list(desc)
    removal={id(e) for _,_,nodes in replacements for e in nodes}
    insert={idx:node for idx,node,_ in replacements}
    for e in original:desc.remove(e)
    for i,e in enumerate(original):
        if i in insert:desc.append(insert[i])
        if id(e) not in removal:desc.append(e)
    ET.indent(root,space='  ')
    tree.write(path,encoding='utf-8',xml_declaration=True)
    return sum(len(nodes)-1 for _,_,nodes in replacements)
