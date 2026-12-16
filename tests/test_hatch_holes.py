import math
from dxfqet.hatch_converter import _filled_shapes
from shapely.geometry import Polygon
from shapely.ops import unary_union

def fill_geometry(shapes):
    return unary_union([Polygon(s.points) for s in shapes if s.filled])

def test_rectangular_hole():
    outer=[(0,0),(10,0),(10,10),(0,10)]
    inner=[(3,3),(7,3),(7,7),(3,7)]
    shapes=_filled_shapes([inner,outer])
    geom=fill_geometry(shapes)
    assert math.isclose(geom.area,84,abs_tol=1e-5)
    assert not geom.contains(Polygon(inner).representative_point())
    assert sum(not s.filled for s in shapes)==2

def test_nested_island():
    rings=[[(0,0),(10,0),(10,10),(0,10)],[(2,2),(8,2),(8,8),(2,8)],[(4,4),(6,4),(6,6),(4,6)]]
    geom=fill_geometry(_filled_shapes(rings))
    assert math.isclose(geom.area,68,abs_tol=1e-5)

def test_two_separate_fills():
    rings=[[(0,0),(2,0),(2,2),(0,2)],[(4,0),(6,0),(6,2),(4,2)]]
    assert math.isclose(fill_geometry(_filled_shapes(rings)).area,8,abs_tol=1e-5)
