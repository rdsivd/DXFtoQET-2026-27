"""Integration tests run when ezdxf is installed; generated DXFs exercise real INSERT handling."""
import pytest
pytest.importorskip('ezdxf')
import ezdxf
from dxfqet.dxf_reader import load_dxf

@pytest.mark.parametrize('depth',[1,2,5])
def test_nested_levels(tmp_path,depth):
    doc=ezdxf.new('R2013')
    base=doc.blocks.new(name='B0');base.add_line((0,0),(10,0))
    for i in range(1,depth+1):
        block=doc.blocks.new(name=f'B{i}')
        block.add_blockref(f'B{i-1}',(5,2),dxfattribs={'rotation':15,'xscale':1.5})
    doc.modelspace().add_blockref(f'B{depth}',(100,50))
    path=tmp_path/'nested.dxf';doc.saveas(path)
    result=load_dxf(path)
    assert len(result.shapes)==1
    assert result.shapes[0].points[0]!=result.shapes[0].points[1]
    assert not result.warnings

@pytest.mark.parametrize('sx,sy,rotation',[(1,1,0),(-1,1,90),(2,0.5,45)])
def test_mirror_scale_rotate(tmp_path,sx,sy,rotation):
    doc=ezdxf.new('R2013')
    b=doc.blocks.new('A');b.add_line((0,0),(10,0))
    doc.modelspace().add_blockref('A',(20,30),dxfattribs={'xscale':sx,'yscale':sy,'rotation':rotation})
    path=tmp_path/'transform.dxf';doc.saveas(path)
    result=load_dxf(path)
    assert len(result.shapes)==1
    assert not result.warnings

def test_minsert(tmp_path):
    doc=ezdxf.new('R2013')
    b=doc.blocks.new('GRID');b.add_line((0,0),(1,1))
    doc.modelspace().add_blockref('GRID',(0,0),dxfattribs={
        'row_count':2,'column_count':3,'row_spacing':5,'column_spacing':5})
    path=tmp_path/'grid.dxf';doc.saveas(path)
    assert len(load_dxf(path).shapes)==6
