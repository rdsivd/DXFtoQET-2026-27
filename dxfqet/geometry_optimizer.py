"""Merge contiguous LINE geometry conservatively, preserving drawing order."""
from dataclasses import replace
from math import hypot

def _near(a,b,tol):
    return hypot(a[0]-b[0],a[1]-b[1]) <= tol

def _simplify(points,tol):
    result=[]
    for p in points:
        if not result or not _near(p,result[-1],tol):result.append(p)
    if len(result)<3:return result
    changed=True
    while changed and len(result)>2:
        changed=False
        for i in range(1,len(result)-1):
            a,b,c=result[i-1:i+2]
            cross=(b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])
            length=hypot(c[0]-a[0],c[1]-a[1])
            if length>0 and abs(cross)/length<=tol:
                del result[i];changed=True;break
    return result

def optimize_shapes(shapes,tolerance=1e-5):
    """Only merge adjacent ordered line segments with matching style/layer/depth.
    Never join HATCH outlines, filled regions, text, or nonconsecutive entities.
    """
    output=[];i=0
    while i<len(shapes):
        shape=shapes[i]
        if not _eligible(shape):
            output.append(shape);i+=1;continue
        points=list(shape.points);j=i+1
        while j<len(shapes):
            other=shapes[j]
            if not _eligible(other) or (shape.layer,shape.depth)!=(other.layer,other.depth):break
            if not _near(points[-1],other.points[0],tolerance):break
            if _near(points[-1],other.points[1],tolerance):break
            points.append(other.points[1]);j+=1
            if len(points)>3 and _near(points[-1],points[0],tolerance):break
        if j==i+1:
            output.append(shape);i+=1;continue
        closed=len(points)>=4 and _near(points[-1],points[0],tolerance)
        if closed:points.pop()
        points=_simplify(points,tolerance)
        if closed and len(points)<3:
            output.extend(shapes[i:j]);i=j;continue
        output.append(replace(shape,points=points,closed=closed))
        i=j
    return output

def _eligible(s):
    return (s.kind=='polyline' and len(s.points)==2 and not s.closed
            and not s.filled and not getattr(s,'hatch_outline',False))

def rectangle_bounds(shape,tol=1e-5):
    if not shape.closed or len(shape.points)!=4 or shape.filled:return None
    pts=shape.points
    xs=[p[0] for p in pts];ys=[p[1] for p in pts]
    xmin,xmax=min(xs),max(xs);ymin,ymax=min(ys),max(ys)
    if xmax-xmin<=tol or ymax-ymin<=tol:return None
    corners={(0,0),(0,1),(1,0),(1,1)}
    found=set()
    for x,y in pts:
        if min(abs(x-xmin),abs(x-xmax))>tol or min(abs(y-ymin),abs(y-ymax))>tol:return None
        found.add((int(abs(x-xmax)<abs(x-xmin)),int(abs(y-ymax)<abs(y-ymin))))
    if found!=corners:return None
    return xmin,ymin,xmax,ymax
