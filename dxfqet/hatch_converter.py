"""DXF HATCH conversion with real cutouts using polygon tessellation.

QET polygons have no holes: each filled region is split into hole-free triangles.
The original contours are emitted as unfilled outlines. Shapely is required.
"""
import math
from .model import Shape


def _filled_shapes(rings, layer='0', depth=0, tolerance=1e-7):
    """Even/odd fill for nested closed loops, including islands inside holes."""
    from shapely.geometry import Polygon, GeometryCollection
    from shapely.ops import triangulate

    loops = []
    for ring in rings:
        polygon = Polygon(ring)
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        if polygon.is_empty or polygon.area <= tolerance:
            continue
        if polygon.geom_type == 'Polygon':
            loops.append(polygon)
        elif polygon.geom_type == 'MultiPolygon':
            loops.extend(polygon.geoms)
    if not loops:
        return []
    # Symmetric difference applies the even-odd rule, regardless of ring order
    # or clockwise/counterclockwise orientation.
    filled = GeometryCollection()
    for polygon in loops:
        filled = filled.symmetric_difference(polygon)
    shapes = []
    def parts(geom):
        if geom.is_empty: return
        if geom.geom_type == 'Polygon':
            yield geom
        elif hasattr(geom, 'geoms'):
            for g in geom.geoms:
                yield from parts(g)
    # Triangles are clipped to the actual fill area. A clipping operation can
    # create polygons with >3 vertices, so triangulate those again if necessary.
    def tessellate(poly, level=0):
        if poly.area <= tolerance:
            return
        # HATCH_GEOMETRY_V018: emit a single filled polygon whenever the
        # region has no holes, rather than thousands of overlapping triangles.
        # Holes still require triangulation, as QET polygons have no cutouts.
        if not poly.interiors:
            pts = list(poly.exterior.coords)[:-1]
            if len(pts) >= 3:
                shapes.append(Shape('polyline', pts, True, layer=layer,
                                    depth=depth, filled=True))
            return
        if level > 12:
            raise ValueError('HATCH tessellation exceeded safe recursion depth')
        for triangle in triangulate(poly):
            clipped = triangle.intersection(poly)
            for piece in parts(clipped):
                if piece.area <= tolerance: continue
                if piece.equals(poly) and level > 0:
                    raise ValueError('HATCH tessellation did not converge')
                tessellate(piece, level + 1)
    for region in parts(filled):
        tessellate(region)
    # Keep original edges visible, including hole boundaries.
    for ring in rings:
        if len(ring) >= 3:
            shapes.append(Shape('polyline', list(ring), True, layer=layer, depth=depth, filled=False, hatch_outline=True))
    return shapes


def hatch_shapes(entity, drawing, layer, depth, tolerance=0.05):
    from ezdxf import path as ezpath
    boundaries = list(entity.paths)
    if not entity.dxf.get('solid_fill', 0):
        drawing.warnings.append(f'HATCH pattern on {layer}: converted to solid fill (pattern lost)')
    rings = []
    for index, boundary in enumerate(boundaries):
        try:
            elevation = entity.dxf.get('elevation', (0, 0, 0))
            elevation = float(getattr(elevation, 'z', 0.0))
            path = ezpath.from_hatch_boundary_path(boundary, ocs=entity.ocs(), elevation=elevation)
            vertices = list(path.flattening(distance=tolerance, segments=16))
            pts = [(float(p.x), float(p.y)) for p in vertices]
            if len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-6:
                pts.pop()
            if len(pts) < 3 or not all(math.isfinite(x) and math.isfinite(y) for x, y in pts):
                drawing.warnings.append(f'HATCH boundary {index} on {layer}: invalid geometry')
                continue
            rings.append(pts)
        except Exception as exc:
            drawing.warnings.append(f'HATCH boundary {index} on {layer}: {exc}')
    if not rings:
        return []
    # HATCH_NO_FILL_V019: retain boundaries only, including cutout contours.
    # HATCH fill is intentionally disabled for all block nesting levels.
    return [Shape('polyline', pts, True, layer=layer, depth=depth,
                  filled=False, hatch_outline=True) for pts in rings]
