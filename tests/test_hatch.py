import pytest
pytest.importorskip('ezdxf')
import ezdxf
from dxfqet.dxf_reader import load_dxf
from dxfqet.qet_exporter import export_element
import xml.etree.ElementTree as ET

def test_solid_hatch(tmp_path):
    doc = ezdxf.new('R2013')
    hatch = doc.modelspace().add_hatch(color=7)
    hatch.paths.add_polyline_path([(0,0),(20,0),(20,10),(0,10)], is_closed=True)
    p=tmp_path/'solid.dxf'; doc.saveas(p)
    drawing=load_dxf(p)
    assert len(drawing.shapes)==1, drawing.warnings
    assert drawing.shapes[0].filled
    out=tmp_path/'solid.elmt'; export_element(drawing,out)
    poly=ET.parse(out).find('description/polygon')
    assert poly is not None
    assert 'filling:black' in poly.get('style')

def test_pattern_warning(tmp_path):
    doc=ezdxf.new('R2013')
    hatch=doc.modelspace().add_hatch(color=7)
    hatch.set_pattern_fill('ANSI31')
    hatch.paths.add_polyline_path([(0,0),(10,0),(10,10),(0,10)],is_closed=True)
    p=tmp_path/'pattern.dxf';doc.saveas(p)
    drawing=load_dxf(p)
    assert any('pattern' in w for w in drawing.warnings)
    assert drawing.shapes[0].filled
