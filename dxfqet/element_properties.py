"""QET element properties editor and DXF ATTRIB -> element information helper."""
from pathlib import Path
from datetime import datetime
import re
import shutil
import xml.etree.ElementTree as ET
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QTabWidget,QWidget,QFormLayout,QComboBox,
    QCheckBox,QLineEdit,QTableWidget,QTableWidgetItem,QPushButton,QHBoxLayout,
    QDialogButtonBox,QMessageBox,QInputDialog,QLabel)
from PySide6.QtCore import Qt

FIELDS = {
 'label':'Label','installation':'Installation','location':'Location','comment':'Comment',
 'function':'Function','description':'Description','designation':'Article number',
 'manufacturer':'Manufacturer','manufacturer_reference':'Order number',
 'machine_manufacturer_reference':'Internal number','supplier':'Supplier',
 'quantity':'Quantity','unity':'Unit','plant':'Plant',
 'auxiliary1':'Auxiliary block 1','auxiliary2':'Auxiliary block 2',
}
TYPES = {
    'Simple': 'simple',
    'Master': 'master',
    'Slave': 'slave',
    'Next page reference': 'next_report',
    'Previous page reference': 'previous_report',
    'Terminal': 'terminal',
    'Junction': 'junction',
    'Label': 'folio',
    'Conductor definition': 'conductor',
}
# Types confirmed in the QET interface; the last three XML identifiers need
# verification against the installed QET build before production use.


ALIASES = {'ARTICLE':'designation','ARTICLE_NO':'designation','PART_NO':'manufacturer_reference',
 'PART_NUMBER':'manufacturer_reference','MFR':'manufacturer','MFG':'manufacturer',
 'BRAND':'manufacturer','FABRIKANT':'manufacturer','LOCATION':'location','LABEL':'label'}

def key_for_tag(tag):
    normalized = re.sub(r'[^a-z0-9_-]+','_',tag.lower()).strip('_')
    return ALIASES.get(normalized.upper(), normalized)

def collect_dxf_attributes(source):
    """Return real DXF ATTRIB values and ATTDEF defaults, no fabricated metadata."""
    import ezdxf
    doc=ezdxf.readfile(str(source))
    result={}
    referenced=set()
    for layout in doc.layouts:
        for e in layout:
            if e.dxftype()=='INSERT':
                referenced.add(e.dxf.name)
                for a in e.attribs:
                    tag=str(a.dxf.get('tag','')).strip()
                    if tag:result.setdefault(key_for_tag(tag),str(a.dxf.get('text','')))
            elif e.dxftype()=='ATTRIB':
                tag=str(e.dxf.get('tag','')).strip()
                if tag:result.setdefault(key_for_tag(tag),str(e.dxf.get('text','')))
    for name in referenced:
        if name in doc.blocks:
            for e in doc.blocks[name]:
                if e.dxftype()=='ATTDEF':
                    tag=str(e.dxf.get('tag','')).strip()
                    if tag:result.setdefault(key_for_tag(tag),str(e.dxf.get('text','')))
    return result

def write_information(path, values):
    tree=ET.parse(path);root=tree.getroot()
    if root.tag!='definition':raise ValueError('Not an ELMT definition')
    infos=root.find('elementInformations')
    if infos is None:infos=ET.SubElement(root,'elementInformations')
    existing={e.get('name'):e for e in infos.findall('elementInformation')}
    for key,value in values.items():
        if not re.fullmatch(r'[a-z0-9_-]+',key):raise ValueError(f'Invalid information key: {key}')
        node=existing.get(key)
        if node is None:node=ET.SubElement(infos,'elementInformation',{'name':key,'show':'1'})
        node.text=str(value)
    ET.indent(root,space='  ')
    tree.write(path,encoding='utf-8',xml_declaration=True)

class ElementPropertiesDialog(QDialog):
    def __init__(self,path,parent=None):
        super().__init__(parent)
        self.path=Path(path)
        self.tree=ET.parse(path);self.root=self.tree.getroot()
        self.setWindowTitle('Element properties: '+self.path.name)
        self.resize(720,620)
        layout=QVBoxLayout(self)
        tabs=QTabWidget();layout.addWidget(tabs)
        type_tab=QWidget();form=QFormLayout(type_tab)
        self.kind=QComboBox();self.kind.addItems(TYPES)
        current=self.root.get('link_type','simple')
        for label,value in TYPES.items():
            if value==current:self.kind.setCurrentText(label)
        form.addRow('Base type:',self.kind)
        self.bom=QCheckBox('Exclude from parts list')
        self.bom.setChecked(self.root.get('exclude_from_bom','false')=='true')
        form.addRow(self.bom)
        # QET_TYPES_V028: options depend on the element type.
        self.kind.currentTextChanged.connect(self.update_type_options)
        self.conductor=QCheckBox('Draw symbol in conductor color')
        self.conductor.setChecked(self.root.get('color_from_conductor','false')=='true')
        form.addRow(self.conductor)
        self.layer=QLineEdit(self.root.get('default_layer',''))
        form.addRow('Default layer:',self.layer)
        tabs.addTab(type_tab,'Type')
        self.update_type_options()
        info_tab=QWidget();vl=QVBoxLayout(info_tab)
        self.table=QTableWidget(0,2);self.table.setHorizontalHeaderLabels(['Name / key','Value'])
        self.table.horizontalHeader().setStretchLastSection(True)
        vl.addWidget(self.table)
        infos=self.root.find('elementInformations')
        values={e.get('name'):e.text or '' for e in infos.findall('elementInformation')} if infos is not None else {}
        for key,label in FIELDS.items():self.add_row(key,values.pop(key,''),label)
        for key,value in values.items():self.add_row(key,value)
        buttons=QHBoxLayout()
        add=QPushButton('Add custom property');add.clicked.connect(self.add_custom)
        delete=QPushButton('Remove selected custom property');delete.clicked.connect(self.remove_custom)
        buttons.addWidget(add);buttons.addWidget(delete);vl.addLayout(buttons)
        vl.addWidget(QLabel('Custom keys are stored in ELMT XML. QET may not display them in its native properties dialog.'))
        tabs.addTab(info_tab,'Information')
        bottom=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        bottom.accepted.connect(self.save);bottom.rejected.connect(self.reject)
        layout.addWidget(bottom)

    def update_type_options(self, *args):
        selected = TYPES[self.kind.currentText()]
        # The native QET UI hides options that do not apply to some types.
        is_simple = selected == 'simple'
        self.bom.setVisible(selected in ('simple','master','slave','terminal'))
        self.conductor.setVisible(selected in ('simple','terminal','junction'))
        self.layer.setVisible(selected not in ('next_report','previous_report','folio'))
        self.bom.setEnabled(selected in ('simple','master','slave','terminal'))
        self.conductor.setEnabled(selected in ('simple','terminal','junction'))

    def add_row(self,key,value,label=None):
        row=self.table.rowCount();self.table.insertRow(row)
        item=QTableWidgetItem(key if label is None else f'{label} ({key})')
        item.setData(256,key)
        if label is not None:item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row,0,item)
        self.table.setItem(row,1,QTableWidgetItem(value))

    def add_custom(self):
        key,ok=QInputDialog.getText(self,'Custom property','Attribute name / key:')
        if not ok or not key.strip():return
        key=key_for_tag(key)
        if any(self.table.item(i,0).data(256)==key for i in range(self.table.rowCount())):
            QMessageBox.warning(self,'Duplicate','This key already exists.');return
        self.add_row(key,'')

    def remove_custom(self):
        row=self.table.currentRow()
        if row>=len(FIELDS):self.table.removeRow(row)

    def save(self):
        try:
            values={}
            for i in range(self.table.rowCount()):
                key=self.table.item(i,0).data(256)
                values[key]=self.table.item(i,1).text() if self.table.item(i,1) else ''
            self.root.set('link_type',TYPES[self.kind.currentText()])
            self.root.set('exclude_from_bom',str(self.bom.isChecked()).lower())
            self.root.set('color_from_conductor',str(self.conductor.isChecked()).lower())
            if self.layer.text().strip():self.root.set('default_layer',self.layer.text().strip())
            else:self.root.attrib.pop('default_layer',None)
            infos=self.root.find('elementInformations')
            if infos is None:infos=ET.SubElement(self.root,'elementInformations')
            for child in list(infos):infos.remove(child)
            for key,value in values.items():
                if value:
                    ET.SubElement(infos,'elementInformation',{'name':key,'show':'1'}).text=value
            backup=self.path.with_name(self.path.name+'.backup_'+datetime.now().strftime('%Y%m%d_%H%M%S'))
            shutil.copy2(self.path,backup)
            ET.indent(self.root,space='  ')
            self.tree.write(self.path,encoding='utf-8',xml_declaration=True)
            self.accept()
        except Exception as exc:QMessageBox.critical(self,'Save failed',str(exc))
