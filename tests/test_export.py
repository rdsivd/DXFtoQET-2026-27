import xml.etree.ElementTree as ET
from dxfqet.model import Drawing,Shape
from dxfqet.qet_exporter import export_element
from dxfqet.qet_validator import validate_element

def test_qet_export(tmp_path):
    d=Drawing([Shape('polyline',[(0,0),(10,10)]),Shape('text',[(3,4)],text='M1')])
    p=tmp_path/'test.elmt'
    export_element(d,p)
    assert validate_element(p)==[]
    root=ET.parse(p).getroot()
    assert root.find('description/line') is not None
    assert root.find('description/text') is not None
    assert int(root.get('width'))%10==0

def test_empty_geometry(tmp_path):
    import pytest
    with pytest.raises(ValueError): export_element(Drawing(),tmp_path/'empty.elmt')
