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

class Window(QMainWindow):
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
                    frame_names=[n.strip() for n in self.frame_block_names.text().split(',') if n.strip()])
                self.log_line(f'[OK] {target.name}: {result["blocks"]} blocks, {result["instances"]} placements')
                self.show_qet_project(target)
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
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
