"""DXF -> QET Converter GUI, v0.2. Replace dxfqet/main.py with this file.
Compatible with the v0.1 batch_processor, dxf_reader and preview_widget modules.
"""
import sys
from . import __version__
import json
import os
import shutil
import subprocess
import zipfile
import tempfile
import math
from datetime import datetime
from pathlib import Path
import xml.etree.ElementTree as ET

from PySide6.QtCore import Qt, QThread, Signal, QDir, QPointF
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QBrush, QPolygonF
from PySide6.QtWidgets import QGroupBox, QGridLayout
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
    QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QLineEdit,
    QListWidgetItem, QTreeWidget, QTreeWidgetItem,
    QFileSystemModel, QTreeView,
    QListWidget, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)
from .batch_processor import collect_files, process
from .element_properties import ElementPropertiesDialog
from .project_converter import convert_project
from .project_viewer import ProjectViewer
from .qet_styles import QETStyles, COLORS, WEIGHTS
from .dxf_reader import load_dxf
from .preview_widget import PreviewWidget


from PySide6.QtWidgets import QStackedWidget, QFormLayout
import xml.etree.ElementTree as ET
class Worker(QThread):
    message = Signal(str)
    progress = Signal(int, int)
    completed = Signal(object)

    def __init__(self, files, directory, scale, overwrite, styles=None):
        super().__init__()
        self.files = list(files)
        self.directory = directory
        self.factor = scale
        self.overwrite = overwrite
        self.styles = styles
        self.stop = False

    def run(self):
        results = process(
            self.files, self.directory, scale=self.factor,
            overwrite=self.overwrite, log=self.message.emit,
            progress=self.progress.emit, cancelled=lambda: self.stop, styles=self.styles,
        )
        self.completed.emit(results)


class QETPreview(QGraphicsView):
    """Best-effort QET XML renderer; not the native QET rendering engine."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setBackgroundBrush(QColor('#f7f9fc'))

    def show_element(self, filename):
        scene = self.scene()
        scene.clear()
        root = ET.parse(filename).getroot()
        desc = root.find('description')
        if desc is None:
            raise ValueError('Element has no description')
        for element in desc:
            style = dict(part.split(':',1) for part in element.get('style','').split(';') if ':' in part)
            color = QColor(style.get('color','black'))
            if not color.isValid(): color = QColor('black')
            pen = QPen(color)
            weight = style.get('line-weight','normal')
            pen.setWidthF({'none':0, 'thin':0.5, 'normal':1.0, 'ultra':2.0,
                           'big':3.0}.get(weight,1.0))
            if weight == 'none': pen.setStyle(Qt.PenStyle.NoPen)
            if style.get('line-style') == 'dashed': pen.setStyle(Qt.PenStyle.DashLine)
            if style.get('line-style') == 'dotted': pen.setStyle(Qt.PenStyle.DotLine)
            fill = style.get('filling','none')
            brush = QBrush(QColor(fill)) if QColor(fill).isValid() and fill != 'none' else QBrush(Qt.BrushStyle.NoBrush)
            tag = element.tag
            # QET_Z_ORDER_FIX_V012: QET XML z is the stacking order, not DXF elevation.
            try:
                z_order = float(element.get('z', '0'))
                if not (-1000000 <= z_order <= 1000000):
                    z_order = 0.0
            except (ValueError, TypeError):
                z_order = 0.0
            try:
                if tag == 'line':
                    vals = [float(element.get(k)) for k in ('x1','y1','x2','y2')]
                    item = scene.addLine(*vals,pen)
                    item.setZValue(z_order)
                elif tag == 'polygon':
                    pts=[];i=1
                    while element.get(f'x{i}') is not None:
                        pts.append(QPointF(float(element.get(f'x{i}')),float(element.get(f'y{i}'))))
                        i+=1
                    if pts:
                        path=QPainterPath();path.moveTo(pts[0])
                        for pt in pts[1:]:path.lineTo(pt)
                        if element.get('closed','false')=='true':path.closeSubpath()
                        item = scene.addPath(path,pen,brush)
                        item.setZValue(z_order)
                elif tag == 'rect':
                    item = scene.addRect(float(element.get('x','0')),float(element.get('y','0')),
                                  float(element.get('width','0')),float(element.get('height','0')),pen,brush)
                    item.setZValue(z_order)
                elif tag == 'ellipse':
                    item = scene.addEllipse(float(element.get('x','0')),float(element.get('y','0')),
                                     float(element.get('width','0')),float(element.get('height','0')),pen,brush)
                    item.setZValue(z_order)
                elif tag == 'circle':
                    x=float(element.get('x','0'));y=float(element.get('y','0'))
                    r=float(element.get('radius',element.get('r','0')))
                    item = scene.addEllipse(x-r,y-r,2*r,2*r,pen,brush)
                    item.setZValue(z_order)
                elif tag == 'arc':
                    x=float(element.get('x','0'));y=float(element.get('y','0'))
                    w=float(element.get('width','0'));h=float(element.get('height','0'))
                    start=float(element.get('start','0'));angle=float(element.get('angle','0'))
                    path=QPainterPath();path.arcMoveTo(x,y,w,h,start);path.arcTo(x,y,w,h,start,angle)
                    item = scene.addPath(path,pen)
                    item.setZValue(z_order)
                elif tag in ('text','dynamic_text'):
                    text=element.get('text','') or element.findtext('text','') or (element.text or '')
                    font=QFont('Arial')
                    if tag == 'dynamic_text':
                        fontdef=element.get('font','')
                        try: font.setPointSizeF(max(1,float(fontdef.split(',')[1])))
                        except (ValueError,IndexError):font.setPointSizeF(9)
                    else:
                        font.setPointSizeF(max(1,float(element.get('size','9'))))
                    item=scene.addText(text,font)
                    item.setDefaultTextColor(color)
                    item.setPos(float(element.get('x','0')),float(element.get('y','0')))
                    item.setRotation(float(element.get('rotation','0')))
                    item.setZValue(z_order)
                elif tag == 'terminal':
                    x=float(element.get('x','0'));y=float(element.get('y','0'))
                    item = scene.addEllipse(x-1,y-1,2,2,pen)
                    item.setZValue(z_order)
            except (ValueError,TypeError,OverflowError):
                continue
        rect=scene.itemsBoundingRect().adjusted(-10,-10,10,10)
        scene.setSceneRect(rect)
        if scene.items(): self.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.scene().items():self.fitInView(self.scene().sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self,event):
        factor=1.2 if event.angleDelta().y()>0 else 1/1.2
        self.scale(factor,factor)


from PySide6.QtGui import QIcon

from .shortcut_helper import resource_path

class LegacyWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f'DXF → QElectroTech | Batch Converter v{__version__}')
        self.resize(1250, 820)
        # RDS_ABOUT_V031
        self.setWindowIcon(QIcon(str(resource_path('dxftoqet_logo.png'))))
        help_menu = self.menuBar().addMenu('Help')
        about_action = help_menu.addAction('About DXF to QET Converter')
        about_action.triggered.connect(self.show_about_dialog)
        self.worker = None
        self.current_drawing = None
        self.paths = []
        self._temporary_dxf_dir = tempfile.TemporaryDirectory(prefix='dxfqet_')
        self.zip_origins = {}
        self.results = []

        main = QWidget()
        self.setCentralWidget(main)
        layout = QVBoxLayout(main)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        for label, callback in [
            ('Add DXF files', self.add_files),
            ('Add folder', self.add_folder),
            ('Remove selection', self.remove_selected),
            ('Clear list', self.clear_files),
        ]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            bar.addWidget(button)
        self.recursive = QCheckBox('Include subfolders')
        bar.addWidget(self.recursive)
        self.zip_scan = QCheckBox('Include DXF files in ZIP archives')
        bar.addWidget(self.zip_scan)
        self.overwrite = QCheckBox('Overwrite existing')
        layout.addWidget(self.overwrite)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, 1)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.tabs = QTabWidget()
        left_layout.addWidget(self.tabs, 1)

        input_page = QWidget()
        input_layout = QVBoxLayout(input_page)
        input_layout.addWidget(QLabel('DXF files to convert'))
        self.files = QTreeWidget()
        self.files.setHeaderLabels(['DXF sources (folders / ZIP archives)'])
        self.files.currentItemChanged.connect(self.on_source_selection)
        self.files.itemDoubleClicked.connect(self.open_selected_source_dxf)
        self.source_nodes = {}
        self.source_leaves = {}
        self.files.setMinimumHeight(120)
        self.files.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        input_layout.addWidget(self.files, 1)
        self.source_count = QLabel('0 DXF files (0 selected)')
        input_layout.addWidget(self.source_count)
        clear_sources = QPushButton('Clear DXF list')
        clear_sources.clicked.connect(self.clear_files)
        input_layout.addWidget(clear_sources)
        self.files.itemChanged.connect(self.update_source_count)
        self.files.itemChanged.connect(self.on_source_check_changed)
        self._updating_source_checks = False
        self.tabs.addTab(input_page, 'Source files')

        results_page = QWidget()
        results_layout = QVBoxLayout(results_page)
        results_layout.addWidget(QLabel('Conversion results (select an item to preview)'))
        self.result_list = QListWidget()
        self.result_list.currentRowChanged.connect(self.preview_result)
        self.result_list.itemDoubleClicked.connect(self.open_selected_result)
        self.result_list.setMinimumHeight(120)
        self.result_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        results_layout.addWidget(self.result_list, 1)
        self.result_details = QLabel('No results yet.')
        self.result_details.setWordWrap(True)
        self.result_details.setMaximumHeight(90)
        results_layout.addWidget(self.result_details)
        self.tabs.addTab(results_page, 'Results (0)')

        settings_page = QWidget()
        settings_layout = QVBoxLayout(settings_page)
        settings_layout.addWidget(QLabel('Output directory'))
        folder = QHBoxLayout()
        self.output = QLineEdit(str(Path.home() / 'QET_output'))
        folder.addWidget(self.output)
        browse = QPushButton('Browse')
        browse.clicked.connect(self.select_output)
        folder.addWidget(browse)
        open_folder = QPushButton('Open output folder')
        open_folder.clicked.connect(self.open_output_folder)
        folder.addWidget(open_folder)
        settings_layout.addLayout(folder)

        settings = QHBoxLayout()
        settings.addWidget(QLabel('Scale'))
        self.scale_value = QDoubleSpinBox()
        self.scale_value.setRange(0.0001, 10000)
        self.scale_value.setDecimals(4)
        self.scale_value.setValue(2.0)  # DXF_MM_SCALE_V046
        self.scale_value.valueChanged.connect(self.refresh_source_preview)
        settings.addWidget(self.scale_value)
        settings_layout.addLayout(settings)

        style_group = QGroupBox('QET line style per block depth')
        style_grid = QGridLayout(style_group)
        style_grid.addWidget(QLabel('Level'), 0, 0)
        style_grid.addWidget(QLabel('Color'), 0, 1)
        style_grid.addWidget(QLabel('Line width'), 0, 2)
        self.style_controls = []
        default_styles = QETStyles()
        for depth in range(8):
            label = '0 - Modelspace' if depth == 0 else f'{depth} - Block depth {depth}'
            style_grid.addWidget(QLabel(label), depth + 1, 0)
            color = QComboBox()
            color.addItems(COLORS)
            color.setCurrentText(default_styles.colors[depth])
            weight = QComboBox()
            weight.addItems(WEIGHTS)
            weight.setCurrentText('thin')
            style_grid.addWidget(color, depth + 1, 1)
            style_grid.addWidget(weight, depth + 1, 2)
            self.style_controls.append((color, weight))
        settings_layout.addWidget(style_group)

        self.user_collection = QLineEdit()
        self.company_collection = QLineEdit()
        for title, field in [('User collection directory', self.user_collection),
                             ('Company collection directory', self.company_collection)]:
            settings_layout.addWidget(QLabel(title))
            row = QHBoxLayout()
            row.addWidget(field, 1)
            browse_collection = QPushButton('Browse')
            browse_collection.clicked.connect(lambda checked=False, target=field: self.choose_collection(target))
            row.addWidget(browse_collection)
            settings_layout.addLayout(row)
        settings_buttons = QHBoxLayout()
        save_settings = QPushButton('Save settings')
        save_settings.clicked.connect(self.save_settings)
        cancel_settings = QPushButton('Cancel changes')
        cancel_settings.clicked.connect(self.cancel_settings)
        settings_buttons.addWidget(save_settings)
        settings_buttons.addWidget(cancel_settings)
        settings_layout.addLayout(settings_buttons)


        settings_layout.addStretch(1)
        # DXF_EXTERNAL_EDITOR_V034
        settings_layout.addWidget(QLabel('DXF application (optional)'))
        cad_row = QHBoxLayout()
        self.dxf_application = QLineEdit()
        self.dxf_application.setPlaceholderText('Empty = Windows default DXF application')
        cad_row.addWidget(self.dxf_application, 1)
        cad_browse = QPushButton('Browse application')
        cad_browse.clicked.connect(self.browse_dxf_application)
        cad_row.addWidget(cad_browse)
        settings_layout.addLayout(cad_row)
        self.tabs.addTab(settings_page, 'Conversion settings')
        # DXF_PROJECT_IMPORT_V013: independent DXF project source queue
        project_page = QWidget()
        project_layout = QVBoxLayout(project_page)
        project_layout.addWidget(QLabel('DXF project source files (one .qet per DXF)'))
        self.project_files = QListWidget()
        project_layout.addWidget(self.project_files, 1)
        self.project_files.itemClicked.connect(self.preview_project_source)
        project_buttons = QHBoxLayout()
        add_project = QPushButton('Add DXF project files')
        add_project.clicked.connect(self.add_project_files)
        convert_projects = QPushButton('Convert to QET projects')
        convert_projects.clicked.connect(self.convert_project_files)
        project_buttons.addWidget(add_project)
        project_buttons.addWidget(convert_projects)
        # PROJECT_FRAMES_V052
        analyze_frames = QPushButton('Analyze frames and layers')
        analyze_frames.clicked.connect(self.analyze_project_frames)
        project_buttons.addWidget(analyze_frames)
        project_layout.addWidget(QLabel('Frame block names (comma separated):'))
        self.frame_block_names = QLineEdit('EPLFRAME')
        project_layout.addWidget(self.frame_block_names)

        clear_projects = QPushButton('Clear project DXF list')
        clear_projects.clicked.connect(self.clear_project_files)
        project_buttons.addWidget(clear_projects)
        open_qet = QPushButton('Open QET project')
        open_qet.clicked.connect(self.open_qet_project_dialog)
        project_buttons.addWidget(open_qet)
        project_layout.addLayout(project_buttons)
        self.tabs.addTab(project_page, 'Source DXF projectfiles')

        actions = QHBoxLayout()
        self.start = QPushButton('Convert batch')
        self.start.clicked.connect(self.start_batch)
        self.cancel = QPushButton('Cancel')
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.cancel_batch)
        actions.addWidget(self.start)
        actions.addWidget(self.cancel)
        left_layout.addLayout(actions)
        self.progress = QProgressBar()
        left_layout.addWidget(self.progress)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.preview_title = QLabel('Preview: select a source file or result')
        # ELEMENT_PROPERTIES_V027
        preview_header = QHBoxLayout()
        preview_header.addWidget(self.preview_title, 1)
        self.properties_button = QPushButton('Element properties...')
        self.properties_button.clicked.connect(self.edit_selected_element)
        self.properties_button.setEnabled(False)
        preview_header.addWidget(self.properties_button)
        right_layout.addLayout(preview_header)
        self.preview_tabs = QTabWidget()
        self.source_preview = PreviewWidget()
        self.qet_preview = QETPreview()
        self.preview_tabs.addTab(self.source_preview, 'DXF source')
        self.preview_tabs.addTab(self.qet_preview, 'Generated QET element')
        self.collection_preview = QETPreview()
        self.preview_tabs.addTab(self.collection_preview, 'Collection element')
        # QET_PROJECT_VIEWER_V014
        self.project_viewer = ProjectViewer()
        self.preview_tabs.addTab(self.project_viewer, 'QET project viewer')
        right_splitter = QSplitter(Qt.Orientation.Vertical)
        preview_row = QSplitter(Qt.Orientation.Horizontal)
        preview_row.addWidget(self.preview_tabs)
        collection_panel = QWidget()
        collection_layout = QVBoxLayout(collection_panel)
        collection_layout.setContentsMargins(2, 0, 2, 0)
        collection_layout.addWidget(QLabel('QET element collections'))
        self.collection_tabs = QTabWidget()
        self.collection_models = {}
        self.collection_trees = {}
        for collection_type, title in [('user', 'User'), ('company', 'Company')]:
            tree = QTreeView()
            model = QFileSystemModel(tree)
            model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
            model.setNameFilters(['*.elmt'])
            model.setNameFilterDisables(False)
            tree.setModel(model)
            tree.setHeaderHidden(True)
            for col in (1, 2, 3):
                tree.hideColumn(col)
            tree.setAlternatingRowColors(True)
            tree.clicked.connect(lambda index, t=collection_type: self.preview_collection_item(t, index))
            tree.doubleClicked.connect(lambda index, t=collection_type: self.open_collection_item(t, index))
            self.collection_models[collection_type] = model
            self.collection_trees[collection_type] = tree
            self.collection_tabs.addTab(tree, title)
        collection_layout.addWidget(self.collection_tabs, 1)
        refresh = QPushButton('Refresh collections')
        refresh.clicked.connect(self.refresh_collections)
        collection_layout.addWidget(refresh)
        preview_row.addWidget(collection_panel)
        preview_row.setStretchFactor(0, 3)
        preview_row.setStretchFactor(1, 1)
        preview_row.setSizes([630, 260])
        right_splitter.addWidget(preview_row)
        log_panel = QWidget()
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.addWidget(QLabel('Process log'))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(10000)
        log_layout.addWidget(self.log)
        save = QPushButton('Save log')
        save.clicked.connect(self.save_log)
        # LOG_BUTTONS_V022
        clear_log = QPushButton('Clear log')
        clear_log.clicked.connect(self.clear_log)
        copy_log = QPushButton('Copy log')
        copy_log.clicked.connect(self.copy_log)
        # LOG_BUTTONS_HORIZONTAL_V023
        log_buttons = QHBoxLayout()
        log_buttons.addWidget(save)
        log_buttons.addWidget(clear_log)
        log_buttons.addWidget(copy_log)
        log_layout.addLayout(log_buttons)
        right_splitter.addWidget(log_panel)
        right_splitter.setSizes([490, 210])
        right_layout.addWidget(right_splitter, 1)
        splitter.addWidget(right)
        splitter.setSizes([430, 770])

        self.load_settings()
        self.refresh_collections()
        self.log_line('Application started')

    @property
    def settings_path(self):
        return Path(__file__).resolve().parent.parent / 'conversion_settings.json'

    def choose_collection(self, field):
        directory = QFileDialog.getExistingDirectory(self, 'Select collection directory', field.text() or str(Path.home()))
        if directory:
            field.setText(directory)

    def settings_snapshot(self):
        return {
            'output_directory': self.output.text(),
            'dxf_application': self.dxf_application.text().strip(),
            'scale': self.scale_value.value(),
            'user_collection': self.user_collection.text(),
            'company_collection': self.company_collection.text(),
            'colors': [c.currentText() for c, _ in self.style_controls],
            'line_weights': [w.currentText() for _, w in self.style_controls],
        }

    def apply_settings(self, data):
        if not isinstance(data, dict):
            return
        self.output.setText(str(data.get('output_directory', self.output.text())))
        self.dxf_application.setText(str(data.get('dxf_application', '')))
        try:
            self.scale_value.setValue(float(data.get('scale', 2.0)))
        except (ValueError, TypeError):
            self.scale_value.setValue(2.0)
        self.user_collection.setText(str(data.get('user_collection', '')))
        self.company_collection.setText(str(data.get('company_collection', '')))
        for key, index in [('colors', 0), ('line_weights', 1)]:
            values = data.get(key, [])
            if isinstance(values, list):
                for i, value in enumerate(values[:len(self.style_controls)]):
                    widget = self.style_controls[i][index]
                    if isinstance(value, str) and widget.findText(value) >= 0:
                        widget.setCurrentText(value)

    def load_settings(self):
        self.saved_settings = self.settings_snapshot()
        if self.settings_path.exists():
            try:
                data = json.loads(self.settings_path.read_text(encoding='utf-8'))
                self.apply_settings(data)
                self.saved_settings = self.settings_snapshot()
            except (OSError, ValueError, TypeError) as exc:
                self.log_line(f'[WARNING] Could not load settings: {exc}')

    def save_settings(self):
        data = self.settings_snapshot()
        try:
            self.settings_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
            self.saved_settings = data
            self.refresh_collections()
            self.log_line(f'[INFO] Settings saved: {self.settings_path}')
        except OSError as exc:
            QMessageBox.critical(self, 'Settings error', str(exc))

    def cancel_settings(self):
        self.apply_settings(self.saved_settings)
        self.refresh_collections()
        self.log_line('[INFO] Unsaved conversion settings discarded')

    def refresh_collections(self):
        for collection_type, path_text in [
            ('user', self.user_collection.text()),
            ('company', self.company_collection.text()),
        ]:
            model = self.collection_models[collection_type]
            tree = self.collection_trees[collection_type]
            path = Path(path_text).expanduser() if path_text.strip() else None
            if path and path.is_dir():
                root_index = model.setRootPath(str(path.resolve()))
                tree.setRootIndex(root_index)
                tree.setEnabled(True)
            else:
                model.setRootPath('')
                tree.setRootIndex(model.index(''))
                tree.setEnabled(False)
                if path_text.strip():
                    self.log_line(f'[WARNING] Collection directory not found: {path_text}')

    def edit_selected_element(self):
        path = getattr(self, '_selected_element_path', None)
        if not path or not Path(path).is_file():
            return
        try:
            dialog = ElementPropertiesDialog(path, self)
            if dialog.exec():
                self.log_line(f'[INFO] Element properties saved: {path}')
                if self.preview_tabs.currentIndex() == 2:
                    self.collection_preview.show_element(path)
                else:
                    self.qet_preview.show_element(path)
        except Exception as exc:
            QMessageBox.warning(self, 'Element properties', str(exc))

    def select_element_for_properties(self, path):
        self._selected_element_path = str(path) if path and Path(path).is_file() else None
        self.properties_button.setEnabled(bool(self._selected_element_path))

    def preview_collection_item(self, collection_type, index):
        model = self.collection_models[collection_type]
        path = Path(model.filePath(index))
        if not path.is_file() or path.suffix.lower() != '.elmt':
            return
        self.select_element_for_properties(path)
        try:
            self.collection_preview.show_element(path)
            self.preview_title.setText(f'{collection_type.title()} collection: {path.name}')
            self.preview_tabs.setCurrentIndex(2)
        except Exception as exc:
            self.collection_preview.scene().clear()
            self.log_line(f'[PREVIEW ERROR] {path}: {exc}')

    def open_collection_item(self, collection_type, index):
        model = self.collection_models[collection_type]
        path = Path(model.filePath(index))
        if path.is_file() and path.suffix.lower() == '.elmt':
            self.open_qet_editor(path)

    def open_selected_result(self, item):
        row = self.result_list.row(item)
        if row < 0 or row >= len(self.results):
            return
        result = self.results[row]
        if result.output and Path(result.output).is_file():
            self.open_qet_editor(Path(result.output))
        else:
            QMessageBox.warning(self, 'No element', 'The selected result has no existing .elmt output file.')

    def open_qet_editor(self, element_path):
        element_path = Path(element_path).resolve()
        if not element_path.is_file():
            QMessageBox.warning(self, 'Missing element', f'File not found: {element_path}')
            return
        candidates = []
        found = shutil.which('qelectrotech')
        if found:
            candidates.append(found)
        if sys.platform == 'win32':
            for base in (os.environ.get('ProgramFiles', ''), os.environ.get('ProgramFiles(x86)', '')):
                if base:
                    candidates.extend([
                        str(Path(base) / 'QElectroTech' / 'qelectrotech.exe'),
                        str(Path(base) / 'QElectroTech' / 'bin' / 'qelectrotech.exe'),
                    ])
        for executable in candidates:
            if Path(executable).is_file():
                try:
                    subprocess.Popen([executable, str(element_path)])
                    self.log_line(f'[INFO] Opened QET element editor: {element_path}')
                    return
                except OSError as exc:
                    self.log_line(f'[WARNING] QET launch failed: {exc}')
        try:
            if sys.platform == 'win32':
                os.startfile(str(element_path))
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', str(element_path)])
            else:
                subprocess.Popen(['xdg-open', str(element_path)])
            self.log_line(f'[INFO] Opened element using system association: {element_path}')
        except OSError as exc:
            QMessageBox.warning(self, 'QET editor not found',
                'Install QElectroTech or associate .elmt files with QElectroTech.\n' + str(exc))

    def show_about_dialog(self):
        # DXFTOQET_ABOUT_V032
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QTextBrowser, QDialogButtonBox, QPushButton, QMessageBox
        from PySide6.QtGui import QPixmap
        from PySide6.QtCore import Qt
        from .shortcut_helper import resource_path, create_desktop_shortcut
        dialog = QDialog(self)
        dialog.setWindowTitle('About DXF to QET Converter')
        dialog.setWindowIcon(self.windowIcon())
        dialog.resize(580, 620)
        layout = QVBoxLayout(dialog)
        logo = QLabel()
        pixmap = QPixmap(str(resource_path('dxftoqet_logo.png')))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaled(240, 240, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        logo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(logo)
        info = QTextBrowser()
        info.setOpenExternalLinks(True)
        try:
            from . import __version__
        except ImportError:
            __version__ = 'development'
        info.setHtml(f'''<h2>DXF to QElectroTech Converter</h2>
        <p><b>Version:</b> {__version__}</p>
        <p><b>Purpose:</b> Convert AutoCAD DXF drawings and blocks into
        QElectroTech elements (.elmt) and experimental QET projects (.qet).</p>
        <p><b>Features:</b> batch conversion, nested blocks, geometry optimization,
        HATCH contours, previews, element collections and process logging.</p>
        <p><b>Author:</b> Ronny Desmedt</p>
        <p><b>GitHub:</b> <a href="https://github.com/rdsivd/DXFtoQET-2026-27">https://github.com/rdsivd/DXFtoQET-2026-27</a></p>
        <p><i>Check converted elements in QElectroTech before use.</i></p>''')
        layout.addWidget(info, 1)
        shortcut_button = QPushButton('Create desktop shortcut')
        def create_shortcut():
            try:
                location = create_desktop_shortcut()
                QMessageBox.information(dialog, 'Desktop shortcut created',
                                        'Shortcut created:\n' + location)
            except Exception as exc:
                QMessageBox.warning(dialog, 'Shortcut not created', str(exc))
        shortcut_button.clicked.connect(create_shortcut)
        shortcut_button.setEnabled(sys.platform == 'win32')
        layout.addWidget(shortcut_button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def log_line(self, text):
        self.log.appendPlainText(f'{datetime.now():%Y-%m-%d %H:%M:%S} {text}')

    def add_paths(self, paths):
        # SOURCE_TREE_V015: one parent folder node, DXF filenames underneath.
        # ZIP entries are grouped beneath their archive path.
        for source in paths:
            path = str(Path(source).resolve())
            if path in self.source_leaves:
                continue
            self.paths.append(path)
            origin = self.zip_origins.get(path, path)
            if path in self.zip_origins:
                # ZIP origin has the form <archive.zip>/<member/path.dxf>.
                marker = '.zip/'
                pos = origin.lower().find(marker)
                group_path = origin[:pos + 4] if pos >= 0 else str(Path(origin).parent)
                filename = origin[pos + len(marker):] if pos >= 0 else Path(origin).name
            else:
                group_path = str(Path(origin).parent)
                filename = Path(origin).name
            group_key = ('folder', group_path)
            group = self.source_nodes.get(group_key)
            if group is None:
                group = QTreeWidgetItem(self.files.invisibleRootItem(), [group_path])
                group.setToolTip(0, group_path)
                # FOLDER_CHECKBOX_V043: check/uncheck every DXF under this folder.
                group.setFlags(group.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                group.setCheckState(0, Qt.CheckState.Checked)
                self.source_nodes[group_key] = group
                group.setExpanded(True)
            item = QTreeWidgetItem(group, [filename])
            item.setData(0, Qt.ItemDataRole.UserRole, path)
            item.setToolTip(0, origin)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked)
            self.source_leaves[path] = item
        self.update_source_count()

    def on_source_check_changed(self, item, column):
        if column != 0 or getattr(self, '_updating_source_checks', False):
            return
        if item.data(0, Qt.ItemDataRole.UserRole) is not None:
            return  # A single DXF checkbox does not change other files.
        self._updating_source_checks = True
        try:
            checked = item.checkState(0)
            def apply_to_children(parent):
                for i in range(parent.childCount()):
                    child = parent.child(i)
                    if child.data(0, Qt.ItemDataRole.UserRole) is not None:
                        child.setCheckState(0, checked)
                    else:
                        child.setCheckState(0, checked)
                        apply_to_children(child)
            apply_to_children(item)
        finally:
            self._updating_source_checks = False
        self.update_source_count()

    def update_source_count(self, *args):
        total = len(self.source_leaves)
        checked = sum(item.checkState(0) == Qt.CheckState.Checked for item in self.source_leaves.values())
        self.source_count.setText(f'{total} DXF files ({checked} selected)')
        self.tabs.setTabText(0, f'Source files ({total})')

    def open_qet_project_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open QET project', '', 'QET projects (*.qet *.txt)')
        if path: self.show_qet_project(path)

    def show_qet_project(self, path):
        try:
            self.project_viewer.load_project(path)
            self.preview_tabs.setCurrentWidget(self.project_viewer)
            self.preview_title.setText(f'QET project: {Path(path).name}')
        except Exception as exc:
            self.log_line(f'[PROJECT PREVIEW ERROR] {path}: {exc}')
            QMessageBox.warning(self, 'Project preview', str(exc))

    def preview_project_source(self, item):
        path = Path(item.text())
        output = Path(self.output.text()) / (path.stem + '.qet')
        if output.is_file(): self.show_qet_project(output)

    def clear_project_files(self):
        self.project_files.clear()
        self.log_line('[INFO] Project DXF source list cleared')

    def analyze_project_frames(self):
        import json
        from pathlib import Path
        from .project_frame_analyzer import save_analysis
        names = [s.strip() for s in self.frame_block_names.text().split(',') if s.strip()]
        if not names:
            QMessageBox.warning(self, 'Project frames', 'Enter at least one frame block name.')
            return
        if not self.project_files.count():
            QMessageBox.information(self, 'Project frames', 'Add DXF project files first.')
            return
        output = Path(self.output.text()).expanduser()
        output.mkdir(parents=True, exist_ok=True)
        for index in range(self.project_files.count()):
            source = Path(self.project_files.item(index).text())
            try:
                report = output / (source.stem + '_frames_layers.json')
                result = save_analysis(source, report, names)
                self.log_line(f'[PROJECT] {source.name}: {len(result["frames"])} frames, '
                              f'{len(result["cad_layers"])} CAD layers, '
                              f'{len(result["symbol_inserts"])} symbol INSERTs; {report}')
                for frame in result['frames']:
                    self.log_line(f'  Frame {frame["name"]} @ '
                                  f'({frame["x"]:.3f}, {frame["y"]:.3f}); '
                                  f'{len(frame["attributes"])} attributes')
            except Exception as exc:
                self.log_line(f'[PROJECT ANALYSIS ERROR] {source.name}: {exc}')

    def add_project_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Select DXF project files', '', 'DXF (*.dxf)')
        existing = {self.project_files.item(i).text() for i in range(self.project_files.count())}
        for path in paths:
            if path not in existing:
                self.project_files.addItem(path)

    def convert_project_files(self):
        if not self.project_files.count():
            QMessageBox.warning(self, 'No projects', 'Add DXF project files first.')
            return
        output_dir = Path(self.output.text())
        template = Path(__file__).resolve().parent / 'qet_project_template.xml'
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, 'Output directory', str(exc))
            return
        succeeded = 0
        for index in range(self.project_files.count()):
            source = Path(self.project_files.item(index).text())
            target = output_dir / (source.stem + '.qet')
            if target.exists() and not self.overwrite.isChecked():
                self.log_line(f'[SKIPPED] {source.name}: project already exists')
                continue
            try:
                result = convert_project(source, target, template,
                    scale=self.scale_value.value(), styles=self.get_styles(), log=self.log_line,
                    frame_names=[n.strip() for n in self.frame_block_names.text().split(',') if n.strip()],
                    columns=self.project_columns.value(), rows=self.project_rows.value(),
                    colsize=self.project_colsize.value(), rowsize=self.project_rowsize.value(),
                    show_col_headers=self.project_colheaders.isChecked(),
                    show_row_headers=self.project_rowheaders.isChecked(),
                    keep_grid=self.project_keep_grid.isChecked(),
                    diagnostic=(getattr(getattr(self, "project_block_mode", None), "currentIndex", lambda: 1)() == 0),
                    titleblock_path=(str(__import__('PySide6.QtCore', fromlist=['QSettings']).QSettings('RonnyDesmedt', 'DXFtoQET').value('project/titleblock', '') or '') or None))
                self.log_line(f'[OK] {target.name}: {result["blocks"]} blocks, {result["instances"]} placements')
                self.show_qet_project(target)
                # PROJECT_ANALYSIS_V1017
                try:
                    from .project_analysis_v1016 import write_sidecars
                    analysis_dir = target.parent / (target.stem + '_analysis')
                    write_sidecars([source], analysis_dir,
                                   titleblock=str(__import__('PySide6.QtCore', fromlist=['QSettings']).QSettings('RonnyDesmedt', 'DXFtoQET').value('project/titleblock', '') or ''))
                    self.log_line(f'[ANALYSIS] {analysis_dir / "manifest.json"}')
                except Exception as analysis_exc:
                    self.log_line(f'[ANALYSIS ERROR] {source.name}: {analysis_exc}')
                succeeded += 1
            except Exception as exc:
                self.log_line(f'[ERROR] {source.name}: {exc}')
        QMessageBox.information(self, 'DXF project conversion',
            f'{succeeded}/{self.project_files.count()} projects exported. See process log.')

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'DXF files', '', 'DXF (*.dxf)')
        self.add_paths(paths)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'DXF folder')
        if folder:
            self.add_paths(self.scan_folder(Path(folder)))

    def scan_folder(self, folder):
        files = list(folder.rglob('*') if self.recursive.isChecked() else folder.iterdir())
        found = [p for p in files if p.is_file() and p.suffix.lower() == '.dxf']
        if self.zip_scan.isChecked():
            for archive in files:
                if not archive.is_file() or archive.suffix.lower() != '.zip': continue
                try:
                    with zipfile.ZipFile(archive) as z:
                        # SECURE_INPUT_LIMITS_V0351
                        entries = z.infolist()
                        dxf_entries = [e for e in entries if not e.is_dir() and e.filename.lower().endswith('.dxf')]
                        if len(entries) > 1000:
                            raise ValueError('ZIP rejected: more than 1000 entries')
                        if sum(e.file_size for e in dxf_entries) > 500 * 1024 * 1024:
                            raise ValueError('ZIP rejected: total DXF size exceeds 500 MB')
                        for entry in dxf_entries:
                            if entry.file_size > 100 * 1024 * 1024:
                                raise ValueError('ZIP rejected: DXF exceeds 100 MB')
                            if entry.file_size and (entry.compress_size == 0 or entry.file_size / entry.compress_size > 100):
                                raise ValueError('ZIP rejected: compression ratio exceeds 100:1')
                        for member in z.infolist():
                            if member.is_dir() or not member.filename.lower().endswith('.dxf'):continue
                            if not self.recursive.isChecked() and '/' in member.filename.strip('/'):
                                continue
                            if member.file_size > 100*1024*1024:
                                self.log_line(f'[WARNING] ZIP entry too large: {member.filename}')
                                continue
                            # ZIP_ORIGINAL_NAMES_V026: each archive member has a
                            # separate temporary folder, but keeps its exact DXF
                            # basename, including -back, -front, -left, etc.
                            import uuid
                            member_name = member.filename.replace('\\', '/').rsplit('/', 1)[-1]
                            temporary_folder = Path(self._temporary_dxf_dir.name) / uuid.uuid4().hex
                            temporary_folder.mkdir(parents=True, exist_ok=False)
                            destination = temporary_folder / member_name
                            with z.open(member) as src, destination.open('wb') as dst:
                                import shutil as file_shutil
                                remaining = min(member.file_size, 100 * 1024 * 1024)
                                while True:
                                    chunk = src.read(min(1024 * 1024, remaining + 1))
                                    if not chunk:
                                        break
                                    remaining -= len(chunk)
                                    if remaining < 0:
                                        raise ValueError('ZIP extraction exceeded allowed size')
                                    dst.write(chunk)
                            found.append(destination)
                            self.zip_origins[str(destination.resolve())] = str(archive.resolve()) + '/' + member.filename
                except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
                    self.log_line(f'[WARNING] Cannot read ZIP {archive}: {exc}')
        return found

    def on_source_selection(self, current, previous):
        if current is not None:
            path = current.data(0, Qt.ItemDataRole.UserRole)
            if path: self.preview_file(path)

    def remove_selected(self):
        for item in list(self.files.selectedItems()):
            parent = item.parent() or self.files.invisibleRootItem()
            def remove_branch(node):
                path = node.data(0, Qt.ItemDataRole.UserRole)
                if path in self.source_leaves:
                    self.source_leaves.pop(path, None)
                    if path in self.paths:
                        self.paths.remove(path)
                for i in range(node.childCount()):
                    remove_branch(node.child(i))
            remove_branch(item)
            parent.removeChild(item)
        # Reindex surviving folder nodes without altering selected files.
        self.source_nodes.clear()
        root_node = self.files.invisibleRootItem()
        for i in range(root_node.childCount()):
            folder = root_node.child(i)
            self.source_nodes[('folder', folder.text(0))] = folder
        self.update_source_count()

    def clear_files(self):
        self.paths.clear()
        self.source_leaves.clear()
        self.source_nodes.clear()
        self.zip_origins.clear()
        self.files.clear()
        self.current_drawing = None
        self.source_preview.show_drawing(None)
        self.update_source_count()

    def open_output_folder(self):
        # OPEN_OUTPUT_FOLDER_V019
        import os
        import subprocess
        import sys
        path = Path(self.output.text()).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform == 'win32':
                os.startfile(str(path.resolve()))
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', str(path.resolve())])
            else:
                subprocess.Popen(['xdg-open', str(path.resolve())])
        except OSError as exc:
            QMessageBox.warning(self, 'Open output folder', str(exc))

    def browse_dxf_application(self):
        from PySide6.QtWidgets import QFileDialog
        import sys
        file_filter = 'Programs (*.exe);;All files (*)' if sys.platform == 'win32' else 'All files (*)'
        path, _ = QFileDialog.getOpenFileName(self, 'Select DXF application',
                                              self.dxf_application.text(), file_filter)
        if path:
            self.dxf_application.setText(path)

    def open_dxf_in_application(self, path):
        import os
        import subprocess
        import sys
        from pathlib import Path
        from PySide6.QtWidgets import QMessageBox
        source = Path(path)
        if not source.is_file() or source.suffix.lower() != '.dxf':
            QMessageBox.warning(self, 'Open DXF', 'Select an existing DXF file.')
            return
        application = self.dxf_application.text().strip()
        if application:
            program = Path(application.strip('"'))
            if not program.is_file():
                QMessageBox.warning(self, 'DXF application not found',
                                    'Check the program path in Conversion settings:\n' + application)
                return
            try:
                subprocess.Popen([str(program), str(source.resolve())], cwd=str(program.parent))
                self.log_line(f'[INFO] Opened DXF with {program.name}: {source.name}')
            except OSError as exc:
                QMessageBox.warning(self, 'Open DXF failed', str(exc))
            return
        # Automatic fallback uses the OS default .dxf file association.
        try:
            if sys.platform == 'win32':
                os.startfile(str(source.resolve()))
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', str(source.resolve())])
            else:
                subprocess.Popen(['xdg-open', str(source.resolve())])
            self.log_line(f'[INFO] Opened DXF with default application: {source.name}')
        except OSError as exc:
            QMessageBox.warning(self, 'Open DXF failed',
                                'Select a CAD application in Conversion settings.\n' + str(exc))

    def open_selected_source_dxf(self, item, column=0):
        from PySide6.QtCore import Qt
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if path:
            self.open_dxf_in_application(path)

    def select_output(self):
        folder = QFileDialog.getExistingDirectory(self, 'Output directory', self.output.text())
        if folder:
            self.output.setText(folder)

    def preview_file(self, path):
        if not path:
            return
        self.preview_title.setText(f'DXF source: {Path(path).name}')
        self.preview_tabs.setCurrentIndex(0)
        self._load_source(path)

    def _load_source(self, path):
        try:
            self.current_drawing = load_dxf(path)
            self.refresh_source_preview()
            for warning in self.current_drawing.warnings:
                self.log_line('[PREVIEW WARNING] ' + warning)
        except Exception as exc:
            self.current_drawing = None
            self.source_preview.show_drawing(None)
            self.log_line('[PREVIEW ERROR] ' + str(exc))

    def refresh_source_preview(self, *args):
        self.source_preview.show_drawing(self.current_drawing, self.scale_value.value())

    def preview_result(self, row):
        if row < 0 or row >= len(self.results):
            self.result_details.setText('No result selected.')
            return
        result = self.results[row]
        self.select_element_for_properties(result.output)
        self.result_details.setText(
            f'Status: {result.status}\nSource: {result.source}\n'
            f'Output: {result.output or "None"}\n{result.message}\n'
            + '\n'.join(result.warnings)
        )
        self.preview_title.setText(f'Result: {result.source.name} [{result.status}]')
        self._load_source(str(result.source))
        if result.output and Path(result.output).is_file():
            try:
                self.qet_preview.show_element(result.output)
                self.preview_tabs.setCurrentIndex(1)
            except Exception as exc:
                self.qet_preview.scene().clear()
                self.preview_tabs.setCurrentIndex(0)
                self.log_line(f'[PREVIEW ERROR] {result.output}: {exc}')
        else:
            self.qet_preview.scene().clear()
            self.preview_tabs.setCurrentIndex(0)

    def get_styles(self):
        return QETStyles(
            colors=[color.currentText() for color, _ in self.style_controls],
            weights=[weight.currentText() for _, weight in self.style_controls],
        )

    def start_batch(self):
        selected = [path for path, item in self.source_leaves.items()
                    if item.checkState(0) == Qt.CheckState.Checked]
        if not selected:
            QMessageBox.warning(self, 'No files', 'Voeg eerst DXF files toe.')
            return
        self.results.clear()
        self.result_list.clear()
        self.result_details.setText('Converting...')
        self.tabs.setTabText(1, 'Results (0)')
        self.start.setEnabled(False)
        self.cancel.setEnabled(True)
        self.progress.setRange(0, len(selected))
        self.progress.setValue(0)
        self.worker = Worker(selected, self.output.text(), self.scale_value.value(), self.overwrite.isChecked(),self.get_styles())
        self.worker.message.connect(self.log_line)
        self.worker.progress.connect(lambda n, total: self.progress.setValue(n))
        self.worker.completed.connect(self.finished)
        self.worker.start()

    def cancel_batch(self):
        if self.worker:
            self.worker.stop = True
            self.log_line('Cancellation requested')

    def finished(self, results):
        self.results = list(results)
        self.start.setEnabled(True)
        self.cancel.setEnabled(False)
        colors = {'OK': '#187a36', 'WARNING': '#aa6800', 'ERROR': '#b42318', 'SKIPPED': '#667085'}
        for result in self.results:
            self.result_list.addItem(f'[{result.status}] {result.source.name}  →  {result.output.name if result.output else "no output"}')
            item = self.result_list.item(self.result_list.count() - 1)
            item.setForeground(QColor(colors.get(result.status, '#444444')))
            item.setToolTip(f'{result.source}\n{result.message}')
        self.tabs.setTabText(1, f'Results ({len(self.results)})')
        self.tabs.setCurrentIndex(1)
        if self.results:
            self.result_list.setCurrentRow(0)
        else:
            self.result_details.setText('No files processed.')
        counts = {key: sum(r.status == key for r in self.results)
                  for key in ('OK', 'WARNING', 'ERROR', 'SKIPPED')}
        summary = ', '.join(f'{key}={value}' for key, value in counts.items())
        # Log every failed result, including errors that the worker did not emit.
        for result in self.results:
            if result.status == 'ERROR':
                source = str(result.source)
                reason = str(result.message).strip() or 'No error details supplied by converter'
                self.log_line(f'[ERROR] {source}: {reason}')
                for warning in result.warnings:
                    self.log_line(f'[ERROR DETAIL] {source}: {warning}')
        self.log_line('Batch completed: ' + summary)
        QMessageBox.information(self, 'Conversion results', summary)

    def clear_log(self):
        self.log.clear()

    def copy_log(self):
        QApplication.clipboard().setText(self.log.toPlainText())

    def save_log(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save log', 'conversion.log', 'Log (*.log *.txt)')
        if path:
            Path(path).write_text(self.log.toPlainText(), encoding='utf-8')

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            QMessageBox.warning(self, 'Batch running', 'Cancel the batch and wait for it to finish.')
            event.ignore()
        else:
            self._temporary_dxf_dir.cleanup()
            super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    window = Window()
    from .gui_v10270 import setup as setup_new_gui
    setup_new_gui(window)
    window.show()
    return app.exec()


class ProjectPreview(QGraphicsView):
 def __init__(self):
  super().__init__();self.setScene(QGraphicsScene(self));self.setBackgroundBrush(QColor('white'))
 def load(self,path):
  scene=self.scene();scene.clear();root=ET.parse(path).getroot()
  d=root.find('diagram')
  if d is None:raise ValueError('Geen QET diagram gevonden')
  width=float(d.get('cols','1'))*float(d.get('colsize','100'))
  height=float(d.get('rows','1'))*float(d.get('rowsize','100'))
  scene.addRect(0,0,width,height,QPen(QColor('#333333')))
  for e in d.findall('./elements/element'):
   try:x=float(e.get('x','0'));y=float(e.get('y','0'))
   except ValueError:continue
   scene.addEllipse(x-2,y-2,4,4,QPen(QColor('#303030')))
  self.fitInView(scene.itemsBoundingRect(),Qt.AspectRatioMode.KeepAspectRatio)

class Shell(QMainWindow):
 def __init__(self):
  super().__init__();self.setWindowTitle(f"DXF to QET | GUI v{__import__('dxfqet').__version__}");self.resize(1450,850)
  central=QWidget();self.setCentralWidget(central);outer=QVBoxLayout(central)
  nav=QHBoxLayout();outer.addLayout(nav);self.stack=QStackedWidget();outer.addWidget(self.stack,1)
  for index,name in enumerate(('Settings','ELMT conversion','Project conversion','Title blocks')):
   b=QPushButton(name);b.setCheckable(True);nav.addWidget(b)
   b.clicked.connect(lambda checked=False,i=index:self.select(i))
   setattr(self,f'nav_{index}',b)
  settings=QWidget();form=QFormLayout(settings)
  form.addRow(QLabel('De bestaande converterinstellingen blijven behouden.'))
  form.addRow(QLabel('Deze GUI-shell wijzigt geen project- of ELMT-conversiecode.'))
  self.add_titleblock_directories_v080(settings)
  self.stack.addWidget(settings)
  self.elmt=LegacyWindow();self.elmt.setParent(None);self.elmt.setWindowFlags(Qt.Widget)
  # Set white backgrounds on all existing QGraphicsView previews.
  for view in self.elmt.findChildren(QGraphicsView):view.setBackgroundBrush(QColor('white'))
  self.stack.addWidget(self.elmt)
  project=QWidget();v=QVBoxLayout(project);controls=QHBoxLayout();v.addLayout(controls)
  for title,fn in [('Open DXF',self.open_dxf),('Open QET',self.open_qet)]:
   b=QPushButton(title);b.clicked.connect(fn);controls.addWidget(b)
  splitter=QSplitter();v.addWidget(splitter,1)
  self.dxf=PreviewWidget();self.dxf.setBackgroundBrush(QColor('white'))
  self.qet=ProjectPreview();splitter.addWidget(self.dxf);splitter.addWidget(self.qet)
  v.addWidget(QLabel('Project preview: element positions and page boundaries. Full ELMT rendering is not yet available.'))
  self.setup_project_titleblock_v087(project)
  self.setup_paired_project_lists_v091(project)
  self.finish_project_gui_v092(project)
  self.finish_project_gui_v093(project)
  self.stack.addWidget(project)
  self.relocate_tabs(settings,project)
  self.rebuild_project_panel_v095(project)
  self.tidy_project_layout_v096(project)
  self.connect_project_overwrite_v097(project)
  self.setup_etiketten_v081(settings)
  self.setup_etiketten_v082(settings)
  from .block_inspector import install_block_inspector
  install_block_inspector(self, project)
  # V099_2_SHARED_LOG_AND_GRID
  # Project conversion still runs in LegacyWindow, while controls live on Window.
  if not hasattr(self, 'project_columns') or not hasattr(self, 'project_rows'):
   raise RuntimeError('Project Columns/Rows controls are missing')
  self.elmt.project_columns = self.project_columns
  self.elmt.project_rows = self.project_rows
  self.elmt.project_colsize = self.project_colsize
  self.elmt.project_rowsize = self.project_rowsize
  self.elmt.project_colheaders = self.project_colheaders
  self.elmt.project_rowheaders = self.project_rowheaders
  self.elmt.project_keep_grid = self.project_keep_grid
  # The single log serves both ELMT and project conversion.
  # Move the existing widget, keeping all signal connections and buttons.
  from PySide6.QtWidgets import QDockWidget
  log_widget = self.elmt.log.parentWidget()
  if log_widget is None or log_widget.layout() is None:
   raise RuntimeError('Existing process log panel not found')
  old_parent = log_widget.parentWidget()
  if old_parent is not None and old_parent.layout() is not None:
   old_parent.layout().removeWidget(log_widget)
  self.process_log_dock = QDockWidget('Process log', self)
  self.process_log_dock.setObjectName('shared_process_log_dock')
  self.process_log_dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
  self.process_log_dock.setWidget(log_widget)
  self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.process_log_dock)
  self.process_log_dock.show()
  self.select(1)
  from PySide6.QtCore import QTimer
  QTimer.singleShot(0, lambda: self.select(1) if hasattr(self,'nav_1') else None)
 def relocate_tabs(self,settings,project):
  """Move matched pages while keeping all unmatched pages visible in ELMT."""
  from PySide6.QtWidgets import QTabWidget,QVBoxLayout,QGroupBox
  settings_layout=settings.layout()
  project_layout=project.layout()
  moved=[]
  for tab in list(self.elmt.findChildren(QTabWidget)):
   if tab is self.elmt.preview_tabs:continue
   for index in range(tab.count()-1,-1,-1):
    title=tab.tabText(index).strip()
    normalized=' '.join(title.lower().replace('_',' ').replace('-',' ').split())
    is_settings=('setting' in normalized or 'instelling' in normalized)
    is_project=('project' in normalized and ('dxf' in normalized or 'source' in normalized or 'bron' in normalized))
    if not (is_settings or is_project):continue
    page=tab.widget(index)
    tab.removeTab(index)
    if is_settings:
     page.setParent(settings)
     settings_layout.addRow(title,page)
     page.show()  # removeTab hides the legacy page; show after reparenting
     moved.append(('Settings',title))
    else:
     page.setParent(project)
     project_layout.insertWidget(1,page)
     page.show()
     moved.append(('Project conversion',title))
  # The v0.72 pages are never cleared or replaced. If a legacy tab is
  # not found, leave it untouched rather than silently hiding it.
  self.statusBar().showMessage('Moved: '+(', '.join(t for _,t in moved) if moved else 'no legacy tabs found; existing content preserved'))

 def add_titleblock_directories_v080(self, settings):
  from PySide6.QtCore import QSettings
  from PySide6.QtWidgets import QGroupBox, QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QFileDialog, QWidget
  store = QSettings('RonnyDesmedt', 'DXFtoQET')
  box = QGroupBox('Predefined title blocks')
  form = QFormLayout(box)
  self.titleblock_directory_inputs = {}
  for key, label in [('user', 'User Etiket directory'), ('company', 'Company Etiket directory')]:
   row = QWidget()
   layout = QHBoxLayout(row)
   layout.setContentsMargins(0, 0, 0, 0)
   edit = QLineEdit(str(store.value('titleblocks/' + key, '')))
   edit.setPlaceholderText('Selecteer map met bestaande etikettemplates')
   edit.setObjectName('titleblock_' + key + '_directory')
   edit.editingFinished.connect(lambda e=edit, k=key: store.setValue('titleblocks/' + k, e.text().strip()))
   button = QPushButton('Browse...')
   def choose(checked=False, e=edit, k=key):
    folder = QFileDialog.getExistingDirectory(self, 'Selecteer ' + k + ' etikettenmap', e.text())
    if folder:
     e.setText(folder)
     store.setValue('titleblocks/' + k, folder)
   button.clicked.connect(choose)
   layout.addWidget(edit, 1)
   layout.addWidget(button)
   form.addRow(label, row)
   self.titleblock_directory_inputs[key] = edit
  settings.layout().addRow(box)
  # Move the existing collection controls, never create disconnected duplicates.
  from PySide6.QtWidgets import QFormLayout, QGroupBox, QLabel
  for label_text in ('User collection directory', 'Company collection directory'):
   for label_widget in (self.elmt.findChildren(QLabel) if hasattr(self, 'elmt') else []) + settings.findChildren(QLabel):
    if label_widget.text().strip().lower() != label_text.lower():
     continue
    container = label_widget.parentWidget()
    if container is None: continue
    layout = container.layout()
    if not isinstance(layout, QFormLayout): continue
    for row_index in range(layout.rowCount()):
     item = layout.itemAt(row_index, QFormLayout.ItemRole.LabelRole)
     if item is not None and item.widget() is label_widget:
      taken = layout.takeRow(row_index)
      if taken.labelItem and taken.fieldItem:
       box.layout().addRow(taken.labelItem.widget(), taken.fieldItem.widget())
      break



 def setup_etiketten_v081(self, settings):
  from PySide6.QtCore import Qt, QSettings
  from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem, QPushButton, QLabel, QGroupBox
  from pathlib import Path
  self.etiketten_page = QWidget()
  layout = QVBoxLayout(self.etiketten_page)
  layout.addWidget(QLabel('User en Company etiketten (.titleblock). Dubbelklik om te bewerken in QElectroTech.'))
  self.etiketten_tree = QTreeWidget()
  self.etiketten_tree.setHeaderLabels(['Etiket / map', 'Locatie'])
  self.etiketten_tree.itemDoubleClicked.connect(self.open_etiket_v081)
  layout.addWidget(self.etiketten_tree, 1)
  refresh = QPushButton('Refresh')
  refresh.clicked.connect(self.refresh_etiketten_v081)
  layout.addWidget(refresh)
  # GUI_TITLEBLOCK_APPEND_V0972: the stack has only three pages here.
  # Title blocks is the fourth page; do not assume a placeholder exists.
  if self.stack.count() != 3:
   raise RuntimeError('Expected three pages before adding Title blocks')
  self.stack.addWidget(self.etiketten_page)
  nav = self.nav_3
  nav.setText('Title blocks')
  self.refresh_etiketten_v081()

 def refresh_etiketten_v081(self):
  from PySide6.QtCore import Qt, QSettings
  from PySide6.QtWidgets import QTreeWidgetItem
  from pathlib import Path
  tree = self.etiketten_tree
  tree.clear()
  settings = QSettings('RonnyDesmedt', 'DXFtoQET')
  for key, label in [('user', 'User etiketten'), ('company', 'Company etiketten')]:
   root = Path(str(settings.value('titleblocks/' + key, '') or ''))
   parent = QTreeWidgetItem(tree, [label, str(root) if str(root) != '.' else '(niet ingesteld)'])
   if not root.is_dir():
    QTreeWidgetItem(parent, ['Directory niet gevonden of niet ingesteld', ''])
    continue
   nodes = {root: parent}
   for path in sorted(root.rglob('*'), key=lambda p: (len(p.relative_to(root).parts), str(p).lower())):
    if not path.is_dir() and path.suffix.lower() != '.titleblock':
     continue
    node = QTreeWidgetItem(nodes.get(path.parent, parent), [path.name, str(path)])
    if path.is_dir():
     nodes[path] = node
    else:
     node.setData(0, Qt.ItemDataRole.UserRole, str(path))
   parent.setExpanded(True)
  tree.resizeColumnToContents(0)

 def open_etiket_v081(self, item, column):
  import os, subprocess, shutil
  from pathlib import Path
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QMessageBox
  path_text = item.data(0, Qt.ItemDataRole.UserRole)
  if not path_text:
   return
  path = Path(path_text)
  if not path.is_file() or path.suffix.lower() != '.titleblock':
   QMessageBox.warning(self, 'Etiket', 'Etiketbestand niet gevonden.')
   return
  # Windows file association is the supported integration point. QET may
  # register .titleblock with its native editor; do not pass unsupported CLI flags.
  try:
   if os.name == 'nt':
    os.startfile(str(path))
   else:
    subprocess.Popen(['xdg-open', str(path)])
  except Exception as exc:
   QMessageBox.warning(self, 'QET Etiket editor',
    'Automatisch openen mislukt: ' + str(exc) + '\nOpen QElectroTech en kies de etiket-editor om dit bestand te bewerken:\n' + str(path))


 def setup_etiketten_v082(self, settings):
  from PySide6.QtWidgets import QWidget,QVBoxLayout,QTabWidget,QTreeWidget,QPushButton
  self.etiketten_tabs = QTabWidget()
  self.etiketten_trees = {}
  for key,caption in [('user','User'),('company','Company')]:
   page=QWidget();layout=QVBoxLayout(page)
   tree=QTreeWidget();tree.setHeaderHidden(True)
   tree.itemDoubleClicked.connect(self.open_etiket_v081)
   layout.addWidget(tree)
   button=QPushButton('Refresh')
   button.clicked.connect(self.refresh_etiketten_v082)
   layout.addWidget(button)
   self.etiketten_tabs.addTab(page,caption)
   self.etiketten_trees[key]=tree
  self.etiketten_page.layout().addWidget(self.etiketten_tabs)
  self.etiketten_tree.hide()
  self.refresh_etiketten_v082()
  self.setup_etiket_preview_v084()

 def refresh_etiketten_v082(self):
  from pathlib import Path
  from PySide6.QtCore import Qt,QSettings
  from PySide6.QtWidgets import QTreeWidgetItem
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  for key,tree in self.etiketten_trees.items():
   tree.clear()
   raw=str(settings.value('titleblocks/'+key,'') or '').strip()
   if not raw:
    QTreeWidgetItem(tree,['Geen etikettendirectory ingesteld']);continue
   root=Path(raw)
   if not root.is_dir():
    QTreeWidgetItem(tree,['Directory niet gevonden: '+raw]);continue
   nodes={root:tree.invisibleRootItem()}
   for path in sorted(root.rglob('*'),key=lambda p:(len(p.relative_to(root).parts),str(p).casefold())):
    if not path.is_dir() and path.suffix.lower()!='.titleblock':continue
    item=QTreeWidgetItem(nodes.get(path.parent,tree.invisibleRootItem()),[path.stem if path.is_file() else path.name])
    if path.is_dir():nodes[path]=item
    else:
     item.setData(0,Qt.ItemDataRole.UserRole,str(path))
     item.setToolTip(0,str(path))
   tree.expandToDepth(0)


 def setup_etiket_preview_v083(self):
  from PySide6.QtWidgets import QSplitter,QGraphicsView,QGraphicsScene,QLabel
  from PySide6.QtCore import Qt
  from PySide6.QtGui import QColor
  self.etiket_previews_v083={}
  for key,tree in self.etiketten_trees.items():
   page=tree.parentWidget()
   layout=page.layout()
   layout.removeWidget(tree)
   splitter=QSplitter(Qt.Orientation.Horizontal,page)
   splitter.addWidget(tree)
   view=QGraphicsView()
   view.setScene(QGraphicsScene(view))
   view.setBackgroundBrush(QColor('white'))
   splitter.addWidget(view)
   splitter.setStretchFactor(0,1)
   splitter.setStretchFactor(1,2)
   layout.insertWidget(0,splitter,1)
   self.etiket_previews_v083[key]=view
   tree.currentItemChanged.connect(lambda item,previous,k=key:self.preview_etiket_v083(k,item))
  self.etiketten_tabs.currentChanged.connect(lambda index:self.preview_active_etiket_v083(index))

 def preview_active_etiket_v083(self,index):
  key='user' if index==0 else 'company'
  self.preview_etiket_v083(key,self.etiketten_trees[key].currentItem())

 def preview_etiket_v083(self,key,item):
  import xml.etree.ElementTree as ET
  from pathlib import Path
  from PySide6.QtCore import Qt
  from PySide6.QtGui import QPen,QColor,QFont
  view=self.etiket_previews_v083[key]
  scene=view.scene();scene.clear()
  if item is None:return
  filename=item.data(0,Qt.ItemDataRole.UserRole)
  if not filename:return
  try:
   root=ET.parse(Path(filename)).getroot()
   grid=root.find('grid')
   if grid is None:raise ValueError('Geen QET grid')
   widths=[]
   for spec in grid.get('cols','').split(';'):
    spec=spec.strip()
    if not spec:continue
    if spec.startswith('r') and spec.endswith('%'):
     widths.append(100.0)
    else:widths.append(float(spec.replace('px','')))
   heights=[float(v.replace('px','')) for v in grid.get('rows','').split(';') if v.strip()]
   if not widths or not heights:raise ValueError('Leeg raster')
   xx=[0.0]
   for w in widths:xx.append(xx[-1]+w)
   yy=[0.0]
   for h in heights:yy.append(yy[-1]+h)
   pen=QPen(QColor('#333333'))
   for field in grid.findall('field'):
    col=int(field.get('col','0'));row=int(field.get('row','0'))
    cs=max(1,int(field.get('colspan','1')));rs=max(1,int(field.get('rowspan','1')))
    if col<0 or row<0 or col+cs>=len(xx) or row+rs>=len(yy):continue
    x,y=xx[col],yy[row];w=xx[col+cs]-x;h=yy[row+rs]-y
    scene.addRect(x,y,w,h,pen)
    text=field.findtext('./value/translation') or field.findtext('./label/translation') or field.get('name','')
    if text:
     obj=scene.addText(text[:120]);obj.setDefaultTextColor(QColor('black'))
     obj.setFont(QFont('Arial',8));obj.setPos(x+3,y+2)
   scene.setSceneRect(0,0,xx[-1],yy[-1])
   view.fitInView(scene.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
  except Exception as exc:
   scene.addText('Preview niet beschikbaar: '+str(exc))


 def setup_etiket_preview_v084(self):
  from PySide6.QtWidgets import QSplitter,QGraphicsView,QGraphicsScene,QLabel
  from PySide6.QtCore import Qt
  from PySide6.QtGui import QColor
  self.etiket_previews_v084={}
  for key,tree in self.etiketten_trees.items():
   page=tree.parentWidget()
   layout=page.layout()
   layout.removeWidget(tree)
   splitter=QSplitter(Qt.Orientation.Horizontal,page)
   splitter.addWidget(tree)
   view=QGraphicsView()
   view.setScene(QGraphicsScene(view))
   view.setBackgroundBrush(QColor('white'))
   splitter.addWidget(view)
   tree.setMinimumWidth(180)
   view.setMinimumWidth(300)
   splitter.setChildrenCollapsible(False)
   splitter.setStretchFactor(0,0)
   splitter.setStretchFactor(1,1)
   splitter.setSizes([245,1100])
   layout.insertWidget(0,splitter,1)
   self.etiket_previews_v084[key]=view
   tree.currentItemChanged.connect(lambda item,previous,k=key:self.preview_etiket_v086(k,item))
  self.etiketten_tabs.currentChanged.connect(lambda index:self.preview_active_etiket_v084(index))

 def preview_active_etiket_v084(self,index):
  key='user' if index==0 else 'company'
  self.preview_etiket_v086(key,self.etiketten_trees[key].currentItem())

 def preview_etiket_v086(self,key,item):
  import xml.etree.ElementTree as ET
  import base64
  from PySide6.QtGui import QPixmap,QImage
  from PySide6.QtCore import QByteArray
  from PySide6.QtSvg import QSvgRenderer
  from PySide6.QtGui import QPainter
  from pathlib import Path
  from PySide6.QtCore import Qt,QRectF
  from PySide6.QtGui import QColor,QPen,QFont
  from PySide6.QtWidgets import QGraphicsTextItem
  view=self.etiket_previews_v084[key]
  scene=view.scene();scene.clear()
  if item is None:return
  filename=item.data(0,Qt.ItemDataRole.UserRole)
  if not filename:return
  try:
   root=ET.parse(Path(filename)).getroot();grid=root.find('grid')
   if grid is None:raise ValueError('Geen grid in QET etiket')
   specs=[v.strip() for v in grid.get('cols','').split(';') if v.strip()]
   row_specs=[v.strip() for v in grid.get('rows','').split(';') if v.strip()]
   def dimension(spec):
    if spec.endswith('px'):return float(spec[:-2]),None
    if spec.startswith(('r','t')) and spec.endswith('%'):return 0.0,float(spec[1:-1])
    return float(spec),None
   parsed=[dimension(v) for v in specs]
   fixed=sum(x for x,p in parsed if p is None)
   # QET's relative columns share the remaining width. The preview uses
   # a 1200-unit titleblock canvas, matching the QET editor default display.
   total=max(1200.0,fixed+100.0)
   weight=sum(p for x,p in parsed if p is not None)
   remaining=max(0.0,total-fixed)
   widths=[x if p is None else remaining*p/weight if weight else 0.0 for x,p in parsed]
   heights=[float(v.removesuffix('px')) for v in row_specs]
   if not widths or not heights:raise ValueError('Leeg raster')
   xx=[0.0];yy=[0.0]
   for w in widths:xx.append(xx[-1]+w)
   for h in heights:yy.append(yy[-1]+h)
   pen=QPen(QColor('#444444'));pen.setWidthF(0.7)
   # All primitive cells are drawn, including empty cells.
   for r in range(len(heights)):
    for c in range(len(widths)):
     scene.addRect(xx[c],yy[r],widths[c],heights[r],pen)
   for node in grid:
    if node.tag not in ('field','logo'):continue
    col=int(node.get('col','0'));row=int(node.get('row','0'))
    cs=max(1,int(node.get('colspan','1')));rs=max(1,int(node.get('rowspan','1')))
    if col<0 or row<0 or col+cs>len(widths) or row+rs>len(heights):continue
    x,y=xx[col],yy[row];w=xx[col+cs]-x;h=yy[row+rs]-y
    # Cover internal primitive lines of merged regions, then redraw border.
    if cs>1 or rs>1:
     scene.addRect(x,y,w,h,QPen(QColor('#444444')),QColor('white'))
    if node.tag=='logo':
     resource=node.get('resource','')
     logo=next((z for z in root.findall('./logos/logo') if z.get('name')==resource),None)
     if logo is None:continue
     image=QImage()
     if logo.get('storage')=='base64':
      image.loadFromData(base64.b64decode(''.join((logo.text or '').split())))
     elif logo.get('type')=='svg':
      svg=next((z for z in logo if z.tag.endswith('svg')),None)
      if svg is not None:
       renderer=QSvgRenderer(QByteArray(ET.tostring(svg,encoding='utf-8')))
       if renderer.isValid():
        image=QImage(max(1,int(w*2)),max(1,int(h*2)),QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter=QPainter(image);renderer.render(painter);painter.end()
     if not image.isNull():
      pix=scene.addPixmap(QPixmap.fromImage(image))
      pix.setPos(x,y)
      pix.setScale(min(w/image.width(),h/image.height()))
     continue
    text=(node.findtext('./value/translation') or node.findtext('./label/translation') or node.get('name','')).strip()
    if not text:continue
    obj=QGraphicsTextItem(text[:500]);obj.setDefaultTextColor(QColor('black'))
    obj.setFont(QFont('Arial',max(6,min(13,int(float(node.get('fontsize','9')))))))
    obj.setTextWidth(max(5,w-6));obj.setPos(x+3,y+2)
    obj.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemClipsToShape,True)
    scene.addItem(obj)
   scene.setSceneRect(0,0,xx[-1],yy[-1]);view.fitInView(scene.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
  except Exception as exc:
   scene.addText('Preview niet beschikbaar: '+str(exc))




 def setup_project_titleblock_v087(self, project):
  from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QComboBox,QPushButton,QSpinBox
  from PySide6.QtCore import QSettings
  bar=QWidget(project);row=QHBoxLayout(bar);row.setContentsMargins(0,0,0,0)
  row.addWidget(QLabel('Project title block:'))
  self.project_titleblock_combo=QComboBox()
  self.project_titleblock_combo.setMinimumWidth(300)
  row.addWidget(self.project_titleblock_combo,1)
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  row.addWidget(QLabel('Columns'))
  self.project_columns=QSpinBox(bar)
  self.project_columns.setRange(1,10)
  self.project_columns.setValue(max(1,min(10,int(settings.value('project/columns',10)))))
  self.project_columns.valueChanged.connect(lambda value: settings.setValue('project/columns',value))
  row.addWidget(self.project_columns)
  row.addWidget(QLabel('Rows'))
  self.project_rows=QSpinBox(bar)
  self.project_rows.setRange(1,100)
  self.project_rows.setValue(max(1,min(100,int(settings.value('project/rows',8)))))
  self.project_rows.valueChanged.connect(lambda value: settings.setValue('project/rows',value))
  row.addWidget(self.project_rows)
  from PySide6.QtWidgets import QCheckBox
  # Project-only QET page properties; never modify the ELMT controls.
  for key,label,default in (('colsize','Column width',506),('rowsize','Row height',445)):
   row.addWidget(QLabel(label+' (px)'))
   spin=QSpinBox(bar);spin.setRange(1,10000)
   spin.setValue(max(1,min(10000,int(settings.value('project/'+key,default)))))
   spin.valueChanged.connect(lambda value,k=key: settings.setValue('project/'+k,value))
   setattr(self,'project_'+key,spin);row.addWidget(spin)
  for key,label in (('colheaders','Column headers'),('rowheaders','Row headers'),('keep_grid','Keep grid')):
   box=QCheckBox(label,bar)
   box.setChecked(str(settings.value('project/'+key,'true')).lower() in ('true','1','yes'))
   box.toggled.connect(lambda checked,k=key: settings.setValue('project/'+k,checked))
   setattr(self,'project_'+key,box);row.addWidget(box)
  button=QPushButton('Refresh title blocks')
  button.clicked.connect(self.refresh_project_titleblocks_v087)
  row.addWidget(button)
  project.layout().insertWidget(0,bar)
  self.project_titleblock_combo.currentIndexChanged.connect(self.save_project_titleblock_v087)
  self.refresh_project_titleblocks_v087()

 def refresh_project_titleblocks_v087(self):
  from pathlib import Path
  from PySide6.QtCore import QSettings
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  saved=str(settings.value('project/titleblock','') or '')
  combo=self.project_titleblock_combo
  combo.blockSignals(True);combo.clear();combo.addItem('Select a title block...', '')
  for key,label in [('user','User'),('company','Company')]:
   directory=str(settings.value('titleblocks/'+key,'') or '').strip()
   if not directory:continue
   root=Path(directory)
   if root.is_dir():
    for file in sorted(root.rglob('*.titleblock')):
     combo.addItem(label+' / '+str(file.relative_to(root)),str(file))
  index=combo.findData(saved)
  if index>=0:combo.setCurrentIndex(index)
  combo.blockSignals(False)

 def save_project_titleblock_v087(self,index):
  from PySide6.QtCore import QSettings
  QSettings('RonnyDesmedt','DXFtoQET').setValue('project/titleblock',self.project_titleblock_combo.currentData() or '')


 def setup_project_results_v088(self, project):
  from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QCheckBox,QPushButton,QFileDialog,QSplitter
  from PySide6.QtCore import Qt,QSettings
  from pathlib import Path
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  panel=QWidget(project);layout=QVBoxLayout(panel)
  layout.addWidget(QLabel('Converted QET projects'))
  self.project_output_list_v088=QListWidget(panel)
  layout.addWidget(self.project_output_list_v088,1)
  for key,label in [('zip','Create ZIP files'),('subfolders','Create subfolders'),('overwrite','Overwrite existing output')]:
   option=QCheckBox(label,panel)
   option.setChecked(str(settings.value('project/'+key,False)).lower() in ('true','1'))
   option.toggled.connect(lambda checked,k=key:settings.setValue('project/'+k,checked))
   layout.addWidget(option)
  refresh=QPushButton('Refresh output list',panel)
  refresh.clicked.connect(self.refresh_project_outputs_v088)
  layout.addWidget(refresh)
  self.project_output_list_v088.itemDoubleClicked.connect(self.open_project_output_v088)
  splitter=QSplitter(Qt.Orientation.Horizontal,project)
  project_layout=project.layout()
  project_layout.removeWidget(self.qet)
  splitter.addWidget(self.qet)
  splitter.addWidget(panel)
  splitter.setSizes([850,350])
  project_layout.addWidget(splitter,1)
  self.refresh_project_outputs_v088()

 def refresh_project_outputs_v088(self):
  from pathlib import Path
  from PySide6.QtCore import Qt,QSettings
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  directory=Path(str(settings.value('output_dir','') or ''))
  if not directory.is_dir():directory=Path.home()/'QET_output'
  self.project_output_list_v088.clear()
  if directory.is_dir():
   for file in sorted(directory.rglob('*.qet'),key=lambda p:p.stat().st_mtime,reverse=True)[:500]:
    from PySide6.QtWidgets import QListWidgetItem
    item=QListWidgetItem(file.name)
    item.setToolTip(str(file))
    item.setData(Qt.ItemDataRole.UserRole,str(file))
    self.project_output_list_v088.addItem(item)

 def open_project_output_v088(self,item):
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QMessageBox
  path=item.data(Qt.ItemDataRole.UserRole)
  try:self.qet.load(path)
  except Exception as exc:QMessageBox.warning(self,'Project preview',str(exc))


 def setup_project_batch_v089(self,project):
  from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QCheckBox,QListWidget,QFileDialog,QLabel
  from PySide6.QtCore import QSettings,Qt
  from pathlib import Path
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  panel=QWidget(project);vertical=QVBoxLayout(panel)
  vertical.addWidget(QLabel('Source DXF project files'))
  bar=QHBoxLayout();vertical.addLayout(bar)
  self.project_batch_files_v089=QListWidget(panel)
  for caption,handler in [('Add DXF files',self.add_project_files_v089),('Add folder',self.add_project_folder_v089),('Remove selection',self.remove_project_selection_v089),('Clear list',self.project_batch_files_v089.clear)]:
   button=QPushButton(caption);button.clicked.connect(handler);bar.addWidget(button)
  opts=QHBoxLayout();vertical.addLayout(opts)
  self.project_batch_options_v089={}
  for key,caption in [('subfolders','Include subfolders'),('zip_sources','Include DXF files in ZIP archives'),('overwrite','Overwrite existing')]:
   cb=QCheckBox(caption)
   cb.setChecked(str(settings.value('project/'+key,False)).lower() in ('true','1'))
   cb.toggled.connect(lambda state,k=key:settings.setValue('project/'+k,state))
   opts.addWidget(cb);self.project_batch_options_v089[key]=cb
  vertical.addWidget(self.project_batch_files_v089,1)
  project.layout().insertWidget(1,panel,1)

 def add_project_files_v089(self):
  from PySide6.QtWidgets import QFileDialog
  paths,_=QFileDialog.getOpenFileNames(self,'Add DXF project files','','DXF files (*.dxf)')
  self.add_project_paths_v089(paths)

 def add_project_folder_v089(self):
  from pathlib import Path
  from PySide6.QtWidgets import QFileDialog
  folder=QFileDialog.getExistingDirectory(self,'Select DXF project folder')
  if not folder:return
  root=Path(folder)
  paths=root.rglob('*.dxf') if self.project_batch_options_v089['subfolders'].isChecked() else root.glob('*.dxf')
  self.add_project_paths_v089([str(p) for p in paths])

 def add_project_paths_v089(self,paths):
  from pathlib import Path
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QListWidgetItem
  existing={self.project_batch_files_v089.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.project_batch_files_v089.count())}
  for path in paths:
   file=Path(path).resolve()
   if file.suffix.lower()!='.dxf' or not file.is_file() or str(file) in existing:continue
   item=QListWidgetItem(file.name);item.setToolTip(str(file));item.setData(Qt.ItemDataRole.UserRole,str(file))
   self.project_batch_files_v089.addItem(item);existing.add(str(file))
  if paths:
   try:self.dxf.show_drawing(load_dxf(Path(paths[0])))
   except Exception:pass

 def remove_project_selection_v089(self):
  for item in self.project_batch_files_v089.selectedItems():
   self.project_batch_files_v089.takeItem(self.project_batch_files_v089.row(item))


 def setup_paired_project_lists_v091(self,project):
  from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QListWidget,QLabel,QPushButton,QSplitter,QFileDialog,QMessageBox
  from PySide6.QtCore import Qt,QSettings
  from pathlib import Path
  import os
  layout=project.layout()
  # Existing source page remains functional, but its duplicate source list is hidden.
  for label in project.findChildren(QLabel):
   if label.text().startswith('DXF project source files (one .qet'):
    label.hide()
  self.project_source_v091=QListWidget(project)
  self.project_output_v091=QListWidget(project)
  self.project_source_v091.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
  lists=QSplitter(Qt.Orientation.Horizontal,project)
  for title,widget in [('DXF project source files',self.project_source_v091),('QET project output files',self.project_output_v091)]:
   pane=QWidget();v=QVBoxLayout(pane);v.setContentsMargins(0,0,0,0)
   v.addWidget(QLabel(title));v.addWidget(widget);lists.addWidget(pane)
  lists.setSizes([700,700]);layout.insertWidget(1,lists,1)
  # Remove only the two standalone preview-open buttons.
  for button in project.findChildren(QPushButton):
   if button.text() in ('Open DXF','Open QET'):
    button.hide()
  self.project_source_v091.currentItemChanged.connect(self.preview_source_v091)
  self.project_output_v091.currentItemChanged.connect(self.preview_output_v091)
  self.project_source_v091.itemDoubleClicked.connect(lambda item:self.launch_file_v091(item))
  self.project_output_v091.itemDoubleClicked.connect(lambda item:self.launch_file_v091(item))
  self.refresh_project_lists_v091()

 def refresh_project_lists_v091(self):
  from pathlib import Path
  from PySide6.QtCore import Qt,QSettings
  from PySide6.QtWidgets import QListWidgetItem
  settings=QSettings('RonnyDesmedt','DXFtoQET')
  # Mirror the existing source list without changing the conversion backend.
  self.project_source_v091.clear()
  for widget in self.elmt.findChildren(type(self.project_source_v091)):
   if widget is self.project_source_v091:continue
   for i in range(widget.count()):
    item=widget.item(i)
    path=item.data(Qt.ItemDataRole.UserRole) or item.text()
    if str(path).lower().endswith('.dxf') and Path(str(path)).is_file():
     copy=QListWidgetItem(Path(str(path)).name)
     copy.setData(Qt.ItemDataRole.UserRole,str(path));self.project_source_v091.addItem(copy)
  self.project_output_v091.clear()
  directory=Path(str(settings.value('output_dir','') or ''))
  if not directory.is_dir():directory=Path.home()/'QET_output'
  if directory.is_dir():
   for path in sorted(directory.rglob('*.qet'),key=lambda p:p.stat().st_mtime,reverse=True)[:500]:
    item=QListWidgetItem(path.name);item.setData(Qt.ItemDataRole.UserRole,str(path));self.project_output_v091.addItem(item)

 def preview_source_v091(self,item,previous):
  from pathlib import Path
  from PySide6.QtCore import Qt
  if item:
   try:self.dxf.show_drawing(load_dxf(Path(item.data(Qt.ItemDataRole.UserRole))))
   except Exception as exc:self.statusBar().showMessage('DXF preview: '+str(exc))

 def preview_output_v091(self,item,previous):
  from PySide6.QtCore import Qt
  if item:
   try:self.qet.load(item.data(Qt.ItemDataRole.UserRole))
   except Exception as exc:self.statusBar().showMessage('QET preview: '+str(exc))

 def launch_file_v091(self,item):
  import os,subprocess
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QMessageBox
  path=item.data(Qt.ItemDataRole.UserRole)
  try:
   if os.name=='nt':os.startfile(path)
   else:subprocess.Popen(['xdg-open',path])
  except Exception as exc:QMessageBox.warning(self,'Open file',str(exc))


 def finish_project_gui_v092(self,project):
  from PySide6.QtWidgets import QWidget,QHBoxLayout,QPushButton,QCheckBox,QLabel,QListWidget,QFileDialog
  from PySide6.QtCore import Qt,QSettings
  from pathlib import Path
  # Reuse both existing preview views. No new preview is created.
  # Hide the legacy top source list, while retaining its conversion data.
  from PySide6.QtWidgets import QListWidget as LW
  lists=[w for w in project.findChildren(LW) if w not in (self.project_source_v091,self.project_output_v091)]
  for w in lists:w.hide()
  self.project_legacy_lists_v092=lists
  for label in project.findChildren(QLabel):
   if label.text().startswith('DXF project source files (one .qet'):label.hide()
  controls=QWidget(project);row=QHBoxLayout(controls);row.setContentsMargins(0,0,0,0)
  for caption,fn in [('Add DXF files',self.project_add_files_v092),('Add folder',self.project_add_folder_v092),('Remove selection',self.project_remove_v092),('Clear list',self.project_clear_v092)]:
   button=QPushButton(caption);button.clicked.connect(fn);row.addWidget(button)
  for key,caption in [('subfolders','Include subfolders'),('zip_sources','Include DXF files in ZIP archives'),('overwrite','Overwrite existing')]:
   cb=QCheckBox(caption)
   store=QSettings('RonnyDesmedt','DXFtoQET')
   cb.setChecked(str(store.value('project/'+key,False)).lower() in ('true','1'))
   cb.toggled.connect(lambda checked,k=key:QSettings('RonnyDesmedt','DXFtoQET').setValue('project/'+k,checked))
   row.addWidget(cb)
   setattr(self,'project_'+key+'_v092',cb)
  project.layout().insertWidget(1,controls)
  self.project_source_v091.itemDoubleClicked.disconnect()
  self.project_source_v091.itemDoubleClicked.connect(self.launch_file_v091)
  self.project_source_v091.currentItemChanged.connect(self.preview_source_v091)
  self.project_output_v091.currentItemChanged.connect(self.preview_output_v091)
  self.project_source_v091.setMinimumHeight(130)
  self.project_output_v091.setMinimumHeight(130)
  self.refresh_project_lists_v091()

 def project_add_files_v092(self):
  from PySide6.QtWidgets import QFileDialog
  files,_=QFileDialog.getOpenFileNames(self,'Select DXF projects','','DXF files (*.dxf)')
  self.project_add_paths_v092(files)

 def project_add_folder_v092(self):
  from PySide6.QtWidgets import QFileDialog
  from pathlib import Path
  folder=QFileDialog.getExistingDirectory(self,'Select source folder')
  if folder:
   root=Path(folder)
   paths=root.rglob('*.dxf') if self.project_subfolders_v092.isChecked() else root.glob('*.dxf')
   self.project_add_paths_v092([str(p) for p in paths])

 def project_add_paths_v092(self,paths):
  from pathlib import Path
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QListWidgetItem
  current={self.project_source_v091.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.project_source_v091.count())}
  for raw in paths:
   path=Path(raw).resolve()
   if not path.is_file() or path.suffix.lower()!='.dxf' or str(path) in current:continue
   item=QListWidgetItem(path.name);item.setData(Qt.ItemDataRole.UserRole,str(path));item.setToolTip(str(path))
   self.project_source_v091.addItem(item);current.add(str(path))
  # Legacy converter is not silently given a different input list.
  self.statusBar().showMessage('Project batch selection ready; conversion integration pending')

 def project_remove_v092(self):
  for item in self.project_source_v091.selectedItems():self.project_source_v091.takeItem(self.project_source_v091.row(item))

 def project_clear_v092(self):
  self.project_source_v091.clear()


 def finish_project_gui_v093(self,project):
  # FIX_PROJECT_V094: reuse the original source list and existing preview widgets.
  from PySide6.QtWidgets import QListWidget,QPushButton
  self.project_legacy_source_v093=next((w for w in getattr(self,'project_legacy_lists_v092',[]) if isinstance(w,QListWidget)),None)
  # FIX_V094_1: legacy source widget is optional; do not abort GUI startup.
  if self.project_legacy_source_v093 is None:
   self.statusBar().showMessage('Legacy project source list unavailable; conversion linkage not verified')
  # The active list stays visible; the legacy converter receives mirrored paths.
  self.sync_project_source_v093()
  source=self.project_source_v091
  source.model().rowsInserted.connect(lambda *args:self.sync_project_source_v093())
  source.model().rowsRemoved.connect(lambda *args:self.sync_project_source_v093())
  source.model().modelReset.connect(lambda *args:self.sync_project_source_v093())
  for button in project.findChildren(QPushButton):
   if button.text() in ('Open QET project','Open DXF','Open QET'):button.hide()
  # Retain the existing preview widgets and all conversion handlers.

 def sync_project_source_v093(self):
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QListWidgetItem
  legacy=getattr(self,'project_legacy_source_v093',None)
  if legacy is None:return
  legacy.clear()
  for i in range(self.project_source_v091.count()):
   item=self.project_source_v091.item(i)
   path=item.data(Qt.ItemDataRole.UserRole)
   if not path:continue
   duplicate=QListWidgetItem(str(path))
   duplicate.setData(Qt.ItemDataRole.UserRole,str(path))
   legacy.addItem(duplicate)


 def rebuild_project_panel_v095(self,project):
  from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QSplitter,QLabel,QPushButton,QCheckBox,QListWidgetItem
  from PySide6.QtCore import Qt,QSettings
  from pathlib import Path
  legacy=self.elmt
  # One source of truth: the exact list consumed by convert_project_files().
  source=legacy.project_files
  source.setParent(None)
  source.show()
  output=self.project_output_v091
  output.setParent(None)
  output.show()
  for widget in (self.project_source_v091,):widget.hide()
  # Remove the old duplicated legacy project page from the project layout.
  for widget in project.findChildren(QWidget):
   if widget is source or widget is output:continue
   if widget.layout() and any(isinstance(c,QLabel) and c.text().startswith('DXF project source files (one .qet') for c in widget.findChildren(QLabel)):
    widget.hide()
  pane=QWidget(project);v=QVBoxLayout(pane)
  files=QSplitter(Qt.Orientation.Horizontal)
  for title,view in [('DXF project source files',source),('QET project output files',output)]:
   col=QWidget();lay=QVBoxLayout(col);lay.setContentsMargins(0,0,0,0)
   lay.addWidget(QLabel(title));lay.addWidget(view,1);files.addWidget(col)
  v.addWidget(files,1)
  buttons=QHBoxLayout();v.addLayout(buttons)
  for title,callback in [('Add DXF files',self.project_add_files_v095),('Add folder',self.project_add_folder_v095),('Remove selection',self.project_remove_v095),('Clear list',source.clear),('Convert to QET projects',legacy.convert_project_files),('Analyze frames and layers',legacy.analyze_project_frames)]:
   b=QPushButton(title);b.clicked.connect(callback);buttons.addWidget(b)
  options=QHBoxLayout();v.addLayout(options)
  for name,title in [('subfolders','Include subfolders'),('zip_sources','Include DXF files in ZIP archives'),('overwrite','Overwrite existing')]:
   cb=getattr(self,'project_'+name+'_v092');cb.setParent(pane);options.addWidget(cb)
  v.addWidget(QLabel('Frame block names (comma separated):'))
  frame=legacy.frame_block_names;frame.setParent(pane);v.addWidget(frame)
  project.layout().insertWidget(1,pane,2)
  source.itemClicked.connect(lambda item:self.preview_source_v095(item))
  source.itemDoubleClicked.connect(lambda item:self.launch_project_source_v095(item))
  output.currentItemChanged.connect(self.preview_output_v091)
  self.refresh_project_outputs_v095()
 def project_add_files_v095(self):
  from PySide6.QtWidgets import QFileDialog
  paths,_=QFileDialog.getOpenFileNames(self,'Select DXF project files','','DXF (*.dxf)')
  self.project_add_paths_v095(paths)
 def project_add_folder_v095(self):
  from PySide6.QtWidgets import QFileDialog
  from pathlib import Path
  folder=QFileDialog.getExistingDirectory(self,'Select DXF project folder')
  if not folder:return
  root=Path(folder);recursive=self.project_subfolders_v092.isChecked()
  entries=root.rglob('*') if recursive else root.iterdir()
  paths=[str(p) for p in entries if p.is_file() and p.suffix.lower()=='.dxf']
  self.project_add_paths_v095(paths)
 def project_add_paths_v095(self,paths):
  from pathlib import Path
  queue=self.elmt.project_files
  existing={queue.item(i).text() for i in range(queue.count())}
  for value in paths:
   p=Path(value).resolve()
   if p.is_file() and p.suffix.lower()=='.dxf' and str(p) not in existing:
    queue.addItem(str(p));existing.add(str(p))
 def project_remove_v095(self):
  queue=self.elmt.project_files
  for item in queue.selectedItems():queue.takeItem(queue.row(item))
 def preview_source_v095(self,item):
  from pathlib import Path
  try:self.dxf.show_drawing(load_dxf(Path(item.text())))
  except Exception as exc:self.statusBar().showMessage('DXF preview: '+str(exc))
 def launch_project_source_v095(self,item):
  self.elmt.open_dxf_in_application(item.text())
 def refresh_project_outputs_v095(self):
  from pathlib import Path
  from PySide6.QtCore import Qt
  from PySide6.QtWidgets import QListWidgetItem
  target=self.project_output_v091;target.clear()
  directory=Path(self.elmt.output.text()).expanduser()
  if directory.is_dir():
   for path in sorted(directory.glob('*.qet')):
    item=QListWidgetItem(path.name);item.setData(Qt.ItemDataRole.UserRole,str(path));target.addItem(item)


 def tidy_project_layout_v096(self, project):
  # v0.96.2: Restore the v0.95 panel. Do not hide any ancestor of its lists.
  from PySide6.QtWidgets import QWidget, QPushButton, QLabel
  from PySide6.QtCore import Qt
  source = self.elmt.project_files
  output = self.project_output_v091
  if source is None or output is None:
   raise RuntimeError('Project source/output widgets are unavailable')
  protected = {project}
  for widget in (source, output):
   current = widget
   while current is not None and current is not project:
    protected.add(current)
    current = current.parentWidget()
  # Re-show the actual panel, its lists and its existing action buttons.
  for widget in protected:
   widget.show()
  # Do not hide the conversion panel merely because it contains the
  # same four button labels as an older duplicate control row.
  for widget in project.findChildren(QWidget):
   if widget in protected:
    continue
   if widget is getattr(self, 'project_source_v091', None):
    widget.hide()
    continue
   direct = widget.findChildren(QPushButton, options=Qt.FindChildOption.FindDirectChildrenOnly)
   labels = {button.text() for button in direct}
   if {'Add DXF files', 'Add folder', 'Remove selection', 'Clear list'} <= labels:
    widget.hide()
  # Frame detection retains its existing value but is not shown.
  self.elmt.frame_block_names.hide()
  for label in project.findChildren(QLabel):
   if label.text().startswith('Frame block names'):
    label.hide()
  source.setMaximumHeight(180)
  output.setMaximumHeight(180)


 def connect_project_overwrite_v097(self, project):
  from PySide6.QtWidgets import QCheckBox, QSplitter, QGraphicsView
  from PySide6.QtCore import Qt
  project_checkbox = getattr(self, 'project_overwrite_v092', None)
  if not isinstance(project_checkbox, QCheckBox):
   raise RuntimeError('Project overwrite checkbox not found')
  candidates = [w for w in self.elmt.findChildren(QCheckBox)
                if w is not project_checkbox and 'overwrite' in w.text().lower()]
  if len(candidates) != 1:
   raise RuntimeError('Expected one ELMT overwrite checkbox, found %d' % len(candidates))
  converter_checkbox = candidates[0]
  # The existing converter reads its original checkbox. Keep the project
  # option synchronized instead of introducing a second overwrite mechanism.
  project_checkbox.toggled.connect(converter_checkbox.setChecked)
  converter_checkbox.toggled.connect(project_checkbox.setChecked)
  converter_checkbox.setChecked(project_checkbox.isChecked())
  # Existing viewers are reused; no new preview or list widgets are created.
  self.elmt.project_files.setMaximumHeight(125)
  self.project_output_v091.setMaximumHeight(125)
  self.elmt.project_files.setMinimumHeight(85)
  self.project_output_v091.setMinimumHeight(85)
  for view in (self.dxf, self.qet):
   view.setMinimumHeight(250)
  for splitter in project.findChildren(QSplitter):
   if any(v is splitter or splitter.isAncestorOf(v) for v in (self.dxf, self.qet)):
    splitter.setStretchFactor(0, 1)
    if splitter.count() > 1:splitter.setStretchFactor(1, 1)

 def select(self,index):
  if not 0 <= index < self.stack.count():
   raise RuntimeError('Invalid main GUI page')
  self.stack.setCurrentIndex(index)
  # Ensure pages are never shown independently of the active stack index.
  for i in range(self.stack.count()):
   page = self.stack.widget(i)
   if i != index: page.hide()
   else: page.show()
   getattr(self,f'nav_{i}',None) and getattr(self,f'nav_{i}').setChecked(i==index)
 def open_dxf(self):
  path,_=QFileDialog.getOpenFileName(self,'Open DXF','','DXF (*.dxf)')
  if path:
   try:self.dxf.show_drawing(load_dxf(Path(path)))
   except Exception as e:QMessageBox.warning(self,'DXF',str(e))
 def open_qet(self):
  path,_=QFileDialog.getOpenFileName(self,'Open QET','','QET (*.qet)')
  if path:
   try:self.qet.load(path)
   except Exception as e:QMessageBox.warning(self,'QET',str(e))

Window = Shell

if __name__ == '__main__':
    sys.exit(main())

# FIX_V081_1: guard against premature self.elmt access
