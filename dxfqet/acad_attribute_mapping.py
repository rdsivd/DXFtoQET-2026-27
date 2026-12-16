"""DXF ATTRIB/ATTDEF to native QET information and customInformations."""
import re
import xml.etree.ElementTree as ET

# Native QET standard keys. Other valid keys are registered as custom.
STANDARD_KEYS = {
    'label', 'formula', 'comment', 'function', 'auxiliary1', 'auxiliary2',
    'description', 'designation', 'manufacturer', 'manufacturer_reference',
    'machine_manufacturer_reference', 'supplier', 'quantity', 'unity',
    'plant', 'location', 'installation',
}


def qet_key(tag):
    """Normalize only invalid characters; no semantic renaming of CAD TAGs."""
    key = re.sub(r'[^a-z0-9_-]+', '_', str(tag).strip().lower()).strip('_')
    return key or 'acad_attribute'


def collect_dxf_attributes(source):
    import ezdxf
    doc = ezdxf.readfile(str(source))
    actual = []
    referenced = set()
    for layout in doc.layouts:
        for entity in layout:
            kind = entity.dxftype()
            if kind == 'INSERT':
                referenced.add(entity.dxf.name)
                for attribute in entity.attribs:
                    tag = str(attribute.dxf.get('tag', '')).strip()
                    if tag:
                        actual.append((tag, str(attribute.dxf.get('text', ''))))
            elif kind == 'ATTRIB':
                tag = str(entity.dxf.get('tag', '')).strip()
                if tag:
                    actual.append((tag, str(entity.dxf.get('text', ''))))
    # Use ATTDEF defaults only for tags without an actual ATTRIB.
    seen = {tag.casefold() for tag, _ in actual}
    for name in sorted(referenced):
        if name not in doc.blocks:
            continue
        for entity in doc.blocks[name]:
            if entity.dxftype() != 'ATTDEF':
                continue
            tag = str(entity.dxf.get('tag', '')).strip()
            if tag and tag.casefold() not in seen:
                actual.append((tag, str(entity.dxf.get('text', ''))))
                seen.add(tag.casefold())
    return actual


def write_information(path, attributes):
    """Write native QET information plus registration of nonstandard keys.

    The first effective ATTRIB value wins for duplicate keys. QET element
    information is one value per key; different values from multiple INSERT
    instances cannot be represented as a single element-level property.
    """
    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag != 'definition':
        raise ValueError('Not a QET .elmt definition')
    pairs = list(attributes.items()) if isinstance(attributes, dict) else list(attributes)
    info = root.find('elementInformations')
    if info is None:
        info = ET.Element('elementInformations')
        description = root.find('description')
        if description is not None:
            root.insert(list(root).index(description), info)
        else:
            root.append(info)
    custom = root.find('customInformations')
    if custom is None:
        custom = ET.Element('customInformations')
        root.insert(list(root).index(info) + 1, custom)
    existing = {node.get('name'): node for node in info.findall('elementInformation')}
    registered = {node.get('name') for node in custom.findall('customInformation')}
    seen = set()
    conflicts = []
    mapped = 0
    for tag, value in pairs:
        tag, value = str(tag).strip(), str(value)
        if not tag:
            continue
        key = qet_key(tag)
        if key in seen:
            if existing.get(key) is not None and existing[key].text != value:
                conflicts.append((tag, value))
            continue
        seen.add(key)
        node = existing.get(key)
        if node is None:
            node = ET.SubElement(info, 'elementInformation', {'name': key, 'show': '1'})
            existing[key] = node
        node.text = value
        if key not in STANDARD_KEYS and key not in registered:
            ET.SubElement(custom, 'customInformation', {'name': key})
            registered.add(key)
        mapped += 1
    # Older converter output used acadAttributes, which native QET discarded.
    # Do not rely on this unsupported section in new exports.
    old_archive = root.find('acadAttributes')
    if old_archive is not None:
        root.remove(old_archive)
    ET.indent(root, space='  ')
    tree.write(path, encoding='utf-8', xml_declaration=True)
    return mapped, len(conflicts)
