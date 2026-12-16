import xml.etree.ElementTree as ET
from dxfqet.model import Drawing, Shape
from dxfqet.qet_exporter import export_element
from dxfqet.qet_validator import validate_element

def test_attribute_to_dynamic_text(tmp_path):
    d = Drawing(shapes=[Shape('text', [(0, 0)], text='K1', attribute_tag='LABEL'),
                        Shape('text', [(10, 0)], text='X123', attribute_tag='CUSTOM_TAG')])
    target = tmp_path / 'attributes.elmt'
    export_element(d, target)
    assert validate_element(target) == []
    fields = ET.parse(target).findall('description/dynamic_text')
    assert len(fields) == 2
    assert fields[0].get('text_from') == 'ElementInfo'
    assert fields[0].findtext('info_name') == 'label'
    assert fields[1].get('text_from') == 'UserText'
    assert fields[1].findtext('text') == 'X123'
