"""DXF block inspector. Diagnostic views do not change project conversion."""
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

import ezdxf
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QFileDialog, QListWidget, QGraphicsScene, QGraphicsView, QSplitter,
    QTableWidget, QTableWidgetItem, QComboBox, QMessageBox)


def safe_name(name):
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', name).strip('._')[:100] or 'block'


def instances(doc):
    return [e for e in doc.modelspace() if e.dxftype() == 'INSERT']


def _attributes(insert):
    return {a.dxf.tag: a.dxf.text for a in insert.attribs}


def _point(p):
    return float(p.x), -float(p.y)


def draw_entity(scene, e, pen, depth=0):
    if depth > 12:
        return 0
    kind = e.dxftype()
    try:
        if kind == 'LINE':
            a, b = _point(e.dxf.start), _point(e.dxf.end)
            scene.addLine(*a, *b, pen)
        elif kind == 'CIRCLE':
            x, y = _point(e.dxf.center); r = abs(float(e.dxf.radius))
            scene.addEllipse(x-r, y-r, 2*r, 2*r, pen)
        elif kind == 'ARC':
            # Approximate arc only in the inspector preview.
            c = e.dxf.center; r = float(e.dxf.radius)
            start = float(e.dxf.start_angle); end = float(e.dxf.end_angle)
            sweep = (end-start) % 360 or 360
            points = [(c.x+r*math.cos(math.radians(start+sweep*i/48)),
                       -(c.y+r*math.sin(math.radians(start+sweep*i/48)))) for i in range(49)]
            for a, b in zip(points, points[1:]): scene.addLine(*a, *b, pen)
        elif kind == 'LWPOLYLINE':
            points = list(e.get_points('xy'))
            for a, b in zip(points, points[1:] + (points[:1] if e.closed else [])):
                scene.addLine(a[0], -a[1], b[0], -b[1], pen)
        elif kind == 'POLYLINE':
            points = [(v.dxf.location.x, -v.dxf.location.y) for v in e.vertices]
            for a, b in zip(points, points[1:] + (points[:1] if e.is_closed else [])):
                scene.addLine(*a, *b, pen)
        elif kind in ('TEXT', 'MTEXT', 'ATTRIB', 'ATTDEF'):
            p = e.dxf.insert if kind == 'TEXT' else e.dxf.insert
            text = e.text if kind == 'MTEXT' else e.dxf.get('text', '')
            label = scene.addText(str(text)[:100]); label.setDefaultTextColor(QColor('#28466b'))
            label.setPos(*_point(p))
            label.setRotation(-float(e.dxf.get('rotation', 0)))
            height = abs(float(e.dxf.get('height', e.dxf.get('char_height', 2.5))))
            label.setScale(max(0.01, height / 14.0))
        elif kind == 'INSERT':
            for child in e.virtual_entities():
                draw_entity(scene, child, pen, depth+1)
        else:
            return 0
        return 1
    except (ValueError, TypeError, AttributeError, ArithmeticError):
        return 0


class BlockInspector(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = None; self.source = None; self.workspace = None
        self.by_name = defaultdict(list)
        layout = QVBoxLayout(self)
        top = QHBoxLayout(); layout.addLayout(top)
        open_btn = QPushButton('Open DXF'); open_btn.clicked.connect(self.open_file); top.addWidget(open_btn)
        export_btn = QPushButton('Extract Blocks to ELMT'); export_btn.clicked.connect(self.extract); top.addWidget(export_btn)
        self.status = QLabel('Select a DXF project'); top.addWidget(self.status, 1)
        split = QSplitter(); layout.addWidget(split, 1)
        self.names = QListWidget(); self.names.currentRowChanged.connect(self.refresh_preview)
        split.addWidget(self.names)
        self.scene = QGraphicsScene(self); self.view = QGraphicsView(self.scene)
        self.view.setBackgroundBrush(QColor('white')); split.addWidget(self.view)
        self.table = QTableWidget(0, 3); self.table.setHorizontalHeaderLabels(['Instance', 'Attribute', 'Value'])
        split.addWidget(self.table); split.setSizes([260, 720, 340])
        self.details = QLabel(''); layout.addWidget(self.details)

    def open_file(self, path=None):
        if not isinstance(path, (str, Path)) or not path:
            path, _ = QFileDialog.getOpenFileName(self, 'Select DXF project', '', 'DXF (*.dxf)')
        if not path: return
        try:
            doc = ezdxf.readfile(str(path))
        except Exception as exc:
            QMessageBox.warning(self, 'DXF error', str(exc)); return
        self.doc = doc; self.source = Path(path)
        self.workspace = self.source.parent / '_block_workspace' / safe_name(self.source.stem)
        self.by_name.clear()
        for insert in instances(doc): self.by_name[insert.dxf.name].append(insert)
        self.names.clear()
        for block in doc.blocks:
            if block.name.startswith('*'): continue
            self.names.addItem(f'{block.name}  ({len(self.by_name[block.name])})')
            self.names.item(self.names.count()-1).setData(Qt.ItemDataRole.UserRole, block.name)
        self.status.setText(f'{self.names.count()} definitions / {sum(map(len,self.by_name.values()))} modelspace inserts')
        if self.names.count(): self.names.setCurrentRow(0)

    def refresh_preview(self, *_):
        self.scene.clear(); self.table.setRowCount(0)
        item = self.names.currentItem()
        if not item or not self.doc: return
        name = item.data(Qt.ItemDataRole.UserRole)
        entries = self.by_name.get(name, [])
        pen = QPen(QColor('#1976a3')); pen.setWidthF(0)
        count = 0
        # Inspector is exclusively a geometry preview. Diagnostic markers belong in QET.
        for e in self.doc.blocks[name]:
            count += draw_entity(self.scene, e, pen)
        for i, insert in enumerate(entries):
            values = _attributes(insert)
            if not values: values = {'(no attributes)': ''}
            for tag, value in values.items():
                row = self.table.rowCount(); self.table.insertRow(row)
                for col, text in enumerate((str(i+1), tag, value)):
                    self.table.setItem(row, col, QTableWidgetItem(str(text)))
        # Always show instance values, including attribute-only block definitions.
        # Use a separate legend to avoid CAD-position text collisions in the preview.
        values_to_show = []
        for insert in entries[:5]:
            for tag, value in _attributes(insert).items():
                if value is not None and str(value).strip():
                    values_to_show.append(f'{tag}: {value}')
        if values_to_show:
            bounds = self.scene.itemsBoundingRect()
            x = bounds.left() if bounds.isValid() else 0.0
            y = (bounds.bottom() + 12.0) if bounds.isValid() and not bounds.isEmpty() else 0.0
            for line in values_to_show[:40]:
                text_item = self.scene.addText(line)
                text_item.setDefaultTextColor(QColor('#12476b'))
                text_item.setPos(x, y)
                y += text_item.boundingRect().height() + 2.0
        rect = self.scene.itemsBoundingRect()
        if rect.isValid() and not rect.isEmpty():
            self.scene.setSceneRect(rect.adjusted(-10,-10,10,10))
            self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self.details.setText(f'{name} | {len(entries)} insertions | {count} preview objects | Conversion mode')

    def extract(self):
        if not self.doc:
            QMessageBox.information(self, 'Block Inspector', 'Open a DXF first.'); return
        from .dxf_reader import load_dxf
        from .qet_exporter import export_element
        workspace = self.workspace
        elements_dir = workspace / 'elements'; metadata_dir = workspace / 'metadata'
        elements_dir.mkdir(parents=True, exist_ok=True); metadata_dir.mkdir(parents=True, exist_ok=True)
        records = []; failures = []
        for block in self.doc.blocks:
            if block.name.startswith('*'): continue
            output = elements_dir / (safe_name(block.name) + '.elmt')
            # Export through existing project exporter on a standalone DXF with block geometry.
            try:
                temp_doc = ezdxf.new(dxfversion='R2010')
                for entity in block:
                    if entity.dxftype() == 'ENDBLK': continue
                    try: temp_doc.modelspace().add_foreign_entity(entity, copy=True)
                    except Exception: pass
                scratch = workspace / '_scratch.dxf'
                temp_doc.saveas(str(scratch))
                drawing = load_dxf(scratch)
                export_element(drawing, output, name=block.name)
                state = 'exported'
            except Exception as exc:
                state = 'failed'; failures.append(f'{block.name}: {exc}')
            records.append({'block': block.name, 'elmt': output.name, 'status': state,
                            'entity_types': dict(Counter(e.dxftype() for e in block)),
                            'insert_count': len(self.by_name[block.name])})
        try: (workspace / '_scratch.dxf').unlink(missing_ok=True)
        except OSError: pass
        insert_records = [{'block': i.dxf.name, 'position': list(i.dxf.insert),
                           'rotation': float(i.dxf.get('rotation', 0)),
                           'xscale': float(i.dxf.get('xscale', 1)),
                           'yscale': float(i.dxf.get('yscale', 1)),
                           'attributes': _attributes(i)} for i in instances(self.doc)]
        (metadata_dir / 'blocks.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
        (metadata_dir / 'instances.json').write_text(json.dumps(insert_records, indent=2), encoding='utf-8')
        (metadata_dir / 'conversion_report.json').write_text(json.dumps({'errors': failures}, indent=2), encoding='utf-8')
        self.status.setText(f'{len(records)-len(failures)}/{len(records)} exported to {workspace}')
        if failures: QMessageBox.warning(self, 'Partial extraction', '\n'.join(failures[:12]))


def install_block_inspector(window, project):
    """Called once from Shell.__init__, after the project page exists."""
    from PySide6.QtWidgets import QComboBox, QLabel, QHBoxLayout
    if hasattr(window, 'block_inspector'): return
    inspector = BlockInspector(window)
    window.block_inspector = inspector
    # Add as a fifth navigation page without moving existing widgets.
    index = window.stack.addWidget(inspector)
    # Existing navigation layout is held by the central widget.
    nav = window.centralWidget().layout().itemAt(0).layout()
    button = QPushButton('Block Inspector')
    button.setCheckable(True); button.clicked.connect(lambda checked=False: window.select(index))
    nav.addWidget(button); setattr(window, f'nav_{index}', button)
    # Use project mode selector to drive the inspector preview; never mutate converter.
    row = QHBoxLayout(); row.addWidget(QLabel('Block display:'))
    selector = QComboBox(); selector.addItems(['Diagnostic mode', 'Conversion mode']); selector.setCurrentIndex(1)
    row.addWidget(selector); row.addStretch(1)
    project.layout().insertLayout(0, row)
    from PySide6.QtCore import QTimer
    for button in project.findChildren(QPushButton):
        if button.text() == 'Convert to QET projects':
            button.clicked.connect(lambda checked=False: QTimer.singleShot(0, window.refresh_project_outputs_v095))
    window.project_block_mode = selector
    if hasattr(window, "elmt"):
        window.elmt.project_block_mode = selector
