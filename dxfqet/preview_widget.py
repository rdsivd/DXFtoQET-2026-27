from PySide6.QtWidgets import QGraphicsView, QGraphicsScene
from PySide6.QtGui import QPen, QColor, QPainter, QPainterPath, QFont
from PySide6.QtCore import Qt, QRectF

class PreviewWidget(QGraphicsView):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setBackgroundBrush(QColor('#f7f9fc'))
        self._drawing=None
        self._scale=1.0
        self._qet=False

    def show_drawing(self,drawing,scale=1.0,qet=False):
        self._drawing=drawing
        self._scale=scale
        self._qet=qet
        scene=self.scene();scene.clear()
        if drawing is None or not drawing.bounds(): return
        x0,y0,x1,y1=drawing.bounds()
        def transform(p):
            if qet: return ((p[0]-x0)*scale, (y1-p[1])*scale)
            return (p[0]-x0, y1-p[1])
        pen=QPen(QColor('#123e67'));pen.setWidthF(0)
        for shape in drawing.shapes:
            if not shape.points: continue
            if shape.kind=='text':
                x,y=transform(shape.points[0])
                item=scene.addText(shape.text,QFont('Arial',max(1,int(shape.size*(scale if qet else 1)))))
                item.setDefaultTextColor(QColor('#123e67'));item.setPos(x,y)
                continue
            path=QPainterPath()
            x,y=transform(shape.points[0]);path.moveTo(x,y)
            for p in shape.points[1:]:
                x,y=transform(p);path.lineTo(x,y)
            if shape.closed: path.closeSubpath()
            scene.addPath(path,pen)
        rect=scene.itemsBoundingRect().adjusted(-10,-10,10,10)
        scene.setSceneRect(rect)
        self.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self._drawing and self.scene().items():
            self.fitInView(self.scene().sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self,event):
        factor=1.2 if event.angleDelta().y()>0 else 1/1.2
        self.scale(factor,factor)
