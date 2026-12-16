"""Read-only multi-page QET project preview for the DXF-QET GUI."""
from pathlib import Path
import xml.etree.ElementTree as ET
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QGraphicsView,QGraphicsScene,QPushButton
from PySide6.QtGui import QPainter,QPen,QColor,QBrush,QFont,QPainterPath
from PySide6.QtCore import Qt,QRectF

class ProjectViewer(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        layout=QVBoxLayout(self)
        row=QHBoxLayout()
        row.addWidget(QLabel('Page:'))
        self.pages=QComboBox()
        self.pages.currentIndexChanged.connect(self.show_page)
        row.addWidget(self.pages,1)
        self.summary=QLabel('Open a QET project')
        row.addWidget(self.summary)
        layout.addLayout(row)
        self.view=QGraphicsView()
        self.scene=QGraphicsScene(self)
        self.view.setScene(self.scene)
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        layout.addWidget(self.view,1)
        self.diagrams=[]
        self.definitions={}

    def load_project(self,filename):
        root=ET.parse(filename).getroot()
        if root.tag!='project':raise ValueError('Not a QET project XML')
        self.definitions={}
        def walk(category,prefix=''):
            path=prefix+category.get('name','')+'/'
            for node in category:
                if node.tag=='category':walk(node,path)
                elif node.tag=='element':
                    definition=node.find('definition')
                    if definition is not None:
                        self.definitions['embed://'+path+node.get('name','')]=definition
        for category in root.findall('collection/category'):walk(category)
        self.diagrams=root.findall('diagram')
        self.pages.blockSignals(True)
        self.pages.clear()
        for index,d in enumerate(self.diagrams):
            self.pages.addItem(f'{index+1}. {d.get("title") or "Untitled"}')
        self.pages.blockSignals(False)
        self.summary.setText(f'{len(self.diagrams)} pages')
        self.show_page(0)

    def show_page(self,index):
        self.scene.clear()
        if index<0 or index>=len(self.diagrams):return
        diagram=self.diagrams[index]
        width=float(diagram.get('cols','9'))*float(diagram.get('colsize','200'))
        height=float(diagram.get('rows','8'))*float(diagram.get('rowsize','140'))
        width=max(width,100);height=max(height,100)
        self.scene.addRect(0,0,width,height,QPen(QColor('#777777')),QBrush(QColor('#ffffff'))).setZValue(-10000)
        count=0;missing=0
        for element in diagram.findall('elements/element'):
            definition=self.definitions.get(element.get('type',''))
            if definition is None:
                missing+=1
                continue
            x=float(element.get('x','0'));y=float(element.get('y','0'))
            hx=float(definition.get('hotspot_x','0'));hy=float(definition.get('hotspot_y','0'))
            group=self.scene.createItemGroup([])
            group.setPos(x,y)
            try:group.setRotation(int(element.get('orientation','0'))*90)
            except ValueError:pass
            desc=definition.find('description')
            if desc is None:continue
            for shape in desc:
                style=dict(v.split(':',1) for v in shape.get('style','').split(';') if ':' in v)
                color=QColor(style.get('color','black'))
                if not color.isValid():color=QColor('black')
                pen=QPen(color)
                pen.setWidthF({'thin':0.5,'normal':1,'ultra':2,'big':3,'none':0}.get(style.get('line-weight','normal'),1))
                fill=QColor(style.get('filling','none'))
                brush=QBrush(fill) if fill.isValid() else QBrush(Qt.BrushStyle.NoBrush)
                item=None
                try:
                    if shape.tag=='line':
                        item=self.scene.addLine(float(shape.get('x1','0'))-hx,float(shape.get('y1','0'))-hy,
                            float(shape.get('x2','0'))-hx,float(shape.get('y2','0'))-hy,pen)
                    elif shape.tag in ('rect','ellipse'):
                        x0=float(shape.get('x','0'))-hx;y0=float(shape.get('y','0'))-hy
                        w=float(shape.get('width','0'));h=float(shape.get('height','0'))
                        item=self.scene.addRect(x0,y0,w,h,pen,brush) if shape.tag=='rect' else self.scene.addEllipse(x0,y0,w,h,pen,brush)
                    elif shape.tag=='polygon':
                        path=QPainterPath();i=1
                        while shape.get(f'x{i}') is not None:
                            x0=float(shape.get(f'x{i}'))-hx;y0=float(shape.get(f'y{i}'))-hy
                            if i==1:path.moveTo(x0,y0)
                            else:path.lineTo(x0,y0)
                            i+=1
                        if shape.get('closed','false')=='true':path.closeSubpath()
                        item=self.scene.addPath(path,pen,brush)
                    elif shape.tag in ('text','dynamic_text'):
                        text=shape.get('text','') or shape.findtext('text','') or ''
                        item=self.scene.addText(text,QFont('Arial',max(1,int(float(shape.get('size','9'))))))
                        item.setPos(float(shape.get('x','0'))-hx,float(shape.get('y','0'))-hy)
                        item.setDefaultTextColor(color)
                except (ValueError,TypeError):continue
                if item:
                    item.setParentItem(group)
                    item.setZValue(float(shape.get('z','0')))
            count+=1
        self.summary.setText(f'{count} elements; {missing} unresolved')
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-20,-20,20,20))
        self.view.fitInView(self.scene.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
