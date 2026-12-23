import json, math, os, sys, tempfile, subprocess, zipfile, html, csv, re
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import trimesh
from PySide6.QtCore import Qt, QPointF, QRectF, QLineF, QSize
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QMainWindow, QGraphicsView, QGraphicsScene,
    QGraphicsRectItem, QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsTextItem,
    QGraphicsPathItem, QFileDialog, QMessageBox, QInputDialog, QDialog, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QLineEdit, QListWidget, QListWidgetItem,
    QComboBox, QCheckBox, QDoubleSpinBox, QFormLayout, QDialogButtonBox, QToolBar,
    QDockWidget, QTreeWidget, QTreeWidgetItem, QColorDialog, QStatusBar, QSplitter)

APP_NAME = "PLMtoVISIO"
PAGE_W, PAGE_H = 1122.0, 794.0
GRID = 20

def item_record(item):
    d = {"kind": item.data(0) or "shape", "x": item.pos().x(), "y": item.pos().y(),
         "rotation": item.rotation(), "scale": item.scale()}
    if isinstance(item, QGraphicsRectItem):
        r=item.rect(); d.update(kind="rect", w=r.width(), h=r.height())
    elif isinstance(item, QGraphicsEllipseItem):
        r=item.rect(); d.update(kind="ellipse", w=r.width(), h=r.height())
    elif isinstance(item, QGraphicsLineItem):
        l=item.line(); d.update(kind="line", x2=l.x2(), y2=l.y2())
    elif isinstance(item, QGraphicsTextItem):
        d.update(kind="text", text=item.toPlainText(), color=item.defaultTextColor().name(),
                 font=item.font().toString())
    elif isinstance(item, QGraphicsPathItem):
        path=item.path()
        # Persist path as SVG-like list of move/line segments
        pts=[]
        for i in range(path.elementCount()):
            e=path.elementAt(i); pts.append([e.x,e.y,"M" if e.type==QPainterPath.ElementType.MoveToElement else "L"])
        d.update(kind="path", points=pts)
    pen=item.pen() if hasattr(item,"pen") else QPen(Qt.black)
    d.update(stroke=pen.color().name(), stroke_width=pen.widthF(),
             fill=item.brush().color().name() if hasattr(item,"brush") and item.brush().style()!=Qt.NoBrush else "none")
    return d

def make_item(scene, d):
    k=d.get("kind"); x=float(d.get("x",100)); y=float(d.get("y",100))
    pen=QPen(QColor(d.get("stroke","#202936"))); pen.setWidthF(float(d.get("stroke_width",1.5)))
    fill=d.get("fill","none"); brush=QBrush(QColor(fill)) if fill!="none" else QBrush(Qt.NoBrush)
    if k=="rect": it=QGraphicsRectItem(0,0,float(d.get("w",120)),float(d.get("h",80)))
    elif k=="ellipse": it=QGraphicsEllipseItem(0,0,float(d.get("w",100)),float(d.get("h",100)))
    elif k=="line": it=QGraphicsLineItem(0,0,float(d.get("x2",120)),float(d.get("y2",0)))
    elif k=="text":
        it=QGraphicsTextItem(d.get("text","Text")); it.setDefaultTextColor(QColor(d.get("color",d.get("stroke","#202936"))))
        if d.get("font"):
            f=QFont(); f.fromString(d["font"]); it.setFont(f)
    elif k=="path":
        p=QPainterPath()
        for px,py,cmd in d.get("points",[]):
            (p.moveTo if cmd=="M" else p.lineTo)(float(px),float(py))
        it=QGraphicsPathItem(p)
    else: return None
    if hasattr(it,"setPen"): it.setPen(pen)
    if hasattr(it,"setBrush"): it.setBrush(brush)
    it.setPos(x,y); it.setRotation(float(d.get("rotation",0))); it.setScale(float(d.get("scale",1)))
    it.setFlag(it.GraphicsItemFlag.ItemIsMovable,True); it.setFlag(it.GraphicsItemFlag.ItemIsSelectable,True)
    it.setFlag(it.GraphicsItemFlag.ItemSendsGeometryChanges,True)
    it.setData(0,k)
    scene.addItem(it); return it

class Canvas(QGraphicsView):
    def __init__(self, parent=None):
        self.scene=QGraphicsScene(0,0,PAGE_W,PAGE_H)
        super().__init__(self.scene,parent)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setBackgroundBrush(QColor("#e9edf2"))
        self.tool="select"; self.start=None; self.temp=None; self.grid=True
        self.scene.selectionChanged.connect(self.selection_changed)
        self.setSceneRect(-300,-300,PAGE_W+600,PAGE_H+600)
    def drawBackground(self,painter,rect):
        painter.fillRect(rect,QColor("#e9edf2"))
        page=QRectF(0,0,PAGE_W,PAGE_H); painter.fillRect(page,QColor("white"))
        painter.setPen(QPen(QColor("#dce2e9"),1)); painter.drawRect(page)
        if self.grid:
            painter.setPen(QPen(QColor("#edf0f4"),0.6))
            left=int(rect.left()//GRID)*GRID; top=int(rect.top()//GRID)*GRID
            x=left
            while x<rect.right():
                painter.drawLine(QLineF(x,max(0,rect.top()),x,min(PAGE_H,rect.bottom()))); x+=GRID
            y=top
            while y<rect.bottom():
                painter.drawLine(QLineF(max(0,rect.left()),y,min(PAGE_W,rect.right()),y)); y+=GRID
    def selection_changed(self):
        if self.parent(): self.parent().update_properties()
    def mousePressEvent(self,e):
        if self.tool in ("rect","ellipse","line"):
            self.start=self.mapToScene(e.position().toPoint())
            if self.tool=="line": self.temp=self.scene.addLine(QLineF(self.start,self.start),QPen(QColor("#2563eb"),2))
            elif self.tool=="rect": self.temp=self.scene.addRect(QRectF(self.start,self.start),QPen(QColor("#2563eb"),2),QBrush(Qt.NoBrush))
            else: self.temp=self.scene.addEllipse(QRectF(self.start,self.start),QPen(QColor("#2563eb"),2),QBrush(Qt.NoBrush))
            e.accept(); return
        super().mousePressEvent(e)
    def mouseMoveEvent(self,e):
        if self.start and self.temp:
            end=self.mapToScene(e.position().toPoint())
            if self.tool=="line": self.temp.setLine(QLineF(self.start,end))
            else: self.temp.setRect(QRectF(self.start,end).normalized())
            return
        super().mouseMoveEvent(e)
    def mouseReleaseEvent(self,e):
        if self.start and self.temp:
            end=self.mapToScene(e.position().toPoint()); self.scene.removeItem(self.temp)
            if (end-self.start).manhattanLength()>4:
                r=QRectF(self.start,end).normalized()
                d={"kind":self.tool,"x":r.x(),"y":r.y(),"w":max(1,r.width()),"h":max(1,r.height()),
                   "x2":end.x()-self.start.x(),"y2":end.y()-self.start.y()}
                if self.tool=="line": d.update(x=self.start.x(),y=self.start.y(),x2=end.x()-self.start.x(),y2=end.y()-self.start.y())
                make_item(self.scene,d)
            self.start=None; self.temp=None; self.tool="select"; self.setCursor(Qt.ArrowCursor); e.accept(); return
        super().mouseReleaseEvent(e)
    def wheelEvent(self,e):
        factor=1.15 if e.angleDelta().y()>0 else 1/1.15
        self.scale(factor,factor)

class LibraryDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent); self.setWindowTitle("Библиотека объектов PLM"); self.resize(680,480)
        self.parent=parent; self.rows=[]
        lay=QVBoxLayout(self)
        top=QHBoxLayout(); self.search=QLineEdit(); self.search.setPlaceholderText("Название, обозначение или ключевое слово…")
        self.source=QComboBox(); self.source.addItems(["Все источники","Локальный каталог CSV","Добавленные ссылки"])
        top.addWidget(self.search,1); top.addWidget(self.source); lay.addLayout(top)
        self.list=QListWidget(); lay.addWidget(self.list,1)
        buttons=QHBoxLayout()
        for label,fn in [("Добавить ссылку",self.add_url),("Импорт CSV",self.import_csv),("Открыть PLM",self.open_url)]:
            b=QPushButton(label); b.clicked.connect(fn); buttons.addWidget(b)
        lay.addLayout(buttons)
        bb=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)
        self.search.textChanged.connect(self.refresh); self.load_catalog(); self.refresh()
    def load_catalog(self):
        try:
            p=Path.home()/".plmtovisio"/"catalog.json"
            if p.exists(): self.rows=json.loads(p.read_text(encoding="utf-8"))
        except Exception: self.rows=[]
    def save_catalog(self):
        p=Path.home()/".plmtovisio"; p.mkdir(parents=True,exist_ok=True)
        (p/"catalog.json").write_text(json.dumps(self.rows,ensure_ascii=False,indent=2),encoding="utf-8")
    def add_url(self):
        url,ok=QInputDialog.getText(self,"Добавить PLM-ссылку","Название или обозначение:")
        if not ok or not url.strip(): return
        name=url.strip(); link,ok=QInputDialog.getText(self,"Ссылка на PLM","URL карточки изделия:")
        if ok and link.strip(): self.rows.append({"name":name,"designation":"","url":link.strip(),"source":"link"}); self.save_catalog(); self.refresh()
    def import_csv(self):
        f,_=QFileDialog.getOpenFileName(self,"Каталог PLM CSV","","CSV (*.csv)")
        if not f:return
        try:
            with open(f,encoding="utf-8-sig",newline="") as h:
                for row in csv.DictReader(h):
                    if row.get("name"): self.rows.append({"name":row["name"],"designation":row.get("designation",""),"url":row.get("url",""),"source":"csv"})
            self.save_catalog(); self.refresh()
        except Exception as ex: QMessageBox.warning(self,"CSV",str(ex))
    def refresh(self):
        q=self.search.text().lower(); self.list.clear()
        for row in self.rows:
            hay=" ".join(str(row.get(k,"")) for k in ("name","designation","url")).lower()
            if q in hay:
                it=QListWidgetItem(f'{row.get("name","")}   [{row.get("designation","")}]')
                it.setData(Qt.ItemDataRole.UserRole,row); self.list.addItem(it)
    def open_url(self):
        it=self.list.currentItem()
        if it and it.data(Qt.ItemDataRole.UserRole).get("url"):
            import webbrowser; webbrowser.open(it.data(Qt.ItemDataRole.UserRole)["url"])
    def selected(self):
        it=self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

class ProjectionDialog(QDialog):
    def __init__(self,parent,mesh):
        super().__init__(parent); self.setWindowTitle("Преобразование 3D → 2D"); self.resize(780,600)
        self.mesh=mesh; self.paths=[]
        root=QVBoxLayout(self); row=QHBoxLayout()
        self.view=QComboBox(); self.view.addItems(["Спереди","Сверху","Справа","Изометрия"])
        self.scale=QDoubleSpinBox(); self.scale.setRange(.01,100); self.scale.setValue(1); self.scale.setSuffix(" мм/ед.")
        self.hidden=QCheckBox("Показывать все рёбра (включая невидимые)"); self.hidden.setChecked(True)
        row.addWidget(QLabel("Проекция:")); row.addWidget(self.view); row.addWidget(QLabel("Масштаб:")); row.addWidget(self.scale); row.addWidget(self.hidden); root.addLayout(row)
        self.preview=QGraphicsView(); self.preview_scene=QGraphicsScene(self); self.preview.setScene(self.preview_scene); self.preview.setMinimumHeight(420); root.addWidget(self.preview,1)
        self.view.currentIndexChanged.connect(self.render); self.scale.valueChanged.connect(self.render); self.hidden.toggled.connect(self.render)
        bb=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Добавить на лист")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); root.addWidget(bb); self.render()
    def render(self):
        self.preview_scene.clear(); self.paths=[]
        v=self.view.currentIndex()
        if v==0: rot=np.eye(3)
        elif v==1: rot=np.array([[1,0,0],[0,0,1],[0,-1,0]],float)
        elif v==2: rot=np.array([[0,0,1],[0,1,0],[-1,0,0]],float)
        else:
            a=math.radians(35.264); b=math.radians(45)
            rot=np.array([[math.cos(b),math.sin(b)*math.sin(a),math.sin(b)*math.cos(a)],[-math.sin(b),math.cos(b)*math.sin(a),math.cos(b)*math.cos(a)],[0,-math.cos(a),math.sin(a)]])
        verts=np.asarray(self.mesh.vertices)@rot.T
        edges=np.asarray(self.mesh.edges_unique)
        pts=verts[edges][:,:,:2]
        lo=pts.reshape(-1,2).min(axis=0); hi=pts.reshape(-1,2).max(axis=0)
        span=np.maximum(hi-lo,1e-6); factor=min(520/span[0],340/span[1])*self.scale.value()
        center=(lo+hi)/2
        pen=QPen(QColor("#172b4d")); pen.setWidthF(1.0)
        for seg in pts:
            p1=QPointF((seg[0,0]-center[0])*factor+370, -(seg[0,1]-center[1])*factor+230)
            p2=QPointF((seg[1,0]-center[0])*factor+370, -(seg[1,1]-center[1])*factor+230)
            line=QLineF(p1,p2); self.preview_scene.addLine(line,pen)
            self.paths.append([[float(p1.x()),float(p1.y())],[float(p2.x()),float(p2.y())]])
        self.preview_scene.setSceneRect(0,0,740,460)
    def insert(self,scene):
        # Normalize preview coordinates into drawing coordinates; retain each edge as editable line.
        for seg in self.paths:
            d={"kind":"line","x":seg[0][0]+80,"y":seg[0][1]+80,"x2":seg[1][0]-seg[0][0],"y2":seg[1][1]-seg[0][1],"stroke":"#172b4d","stroke_width":1}
            make_item(scene,d)

def export_svg(items,path):
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_W}" height="{PAGE_H}" viewBox="0 0 {PAGE_W} {PAGE_H}">']
    for it in items:
        d=item_record(it); x=d.get("x",0); y=d.get("y",0); stroke=d.get("stroke","#202936"); sw=d.get("stroke_width",1.5)
        if d["kind"]=="rect": parts.append(f'<rect x="{x}" y="{y}" width="{d["w"]}" height="{d["h"]}" fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
        elif d["kind"]=="ellipse": parts.append(f'<ellipse cx="{x+d["w"]/2}" cy="{y+d["h"]/2}" rx="{d["w"]/2}" ry="{d["h"]/2}" fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
        elif d["kind"]=="line": parts.append(f'<line x1="{x}" y1="{y}" x2="{x+d["x2"]}" y2="{y+d["y2"]}" stroke="{stroke}" stroke-width="{sw}"/>')
        elif d["kind"]=="text": parts.append(f'<text x="{x}" y="{y+18}" fill="{stroke}" font-family="Arial" font-size="16">{html.escape(d["text"])}</text>')
        elif d["kind"]=="path" and d.get("points"):
            cmds=" ".join(("M" if p[2]=="M" else "L")+f" {p[0]} {p[1]}" for p in d["points"])
            parts.append(f'<path d="{cmds}" transform="translate({x} {y})" fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
    parts.append("</svg>"); Path(path).write_text("\n".join(parts),encoding="utf-8")

def export_vsdx(items,path):
    # Minimal native Visio package: one page, each primitive is an independently editable shape.
    ns="http://schemas.microsoft.com/office/visio/2012/main"
    ET.register_namespace("",ns)
    def tag(t): return "{"+ns+"}"+t
    shapes=[]
    for idx,it in enumerate(items,1):
        d=item_record(it); x=float(d.get("x",0)); y=float(d.get("y",0))
        w=max(0.02,float(d.get("w",d.get("x2",80) or 80))); h=max(0.02,float(d.get("h",d.get("y2",40) or 40)))
        # Visio coordinates are inches, origin at lower-left.
        cx=(x+w/2)/96; cy=(PAGE_H-y-h/2)/96
        sh=ET.Element(tag("Shape"),{"ID":str(idx),"NameU":f"Shape.{idx}","Name":f"Object {idx}","Type":"Shape"})
        ET.SubElement(sh,tag("XForm"))
        xf=sh.find(tag("XForm"))
        for k,v in [("PinX",cx),("PinY",cy),("Width",w/96),("Height",h/96),("LocPinX",w/192),("LocPinY",h/192),("Angle",0)]: ET.SubElement(xf,tag(k)).text=str(v)
        geom=ET.SubElement(sh,tag("Geom"),{"IX":"0"})
        ET.SubElement(geom,tag("NoFill")).text="1" if d.get("fill","none")=="none" else "0"
        ET.SubElement(geom,tag("NoLine")).text="0"
        if d["kind"] in ("rect","ellipse"):
            ET.SubElement(geom,tag("MoveTo"),{"IX":"1"}); ET.SubElement(geom[-1],tag("X")).text="0"; ET.SubElement(geom[-1],tag("Y")).text="0"
            if d["kind"]=="ellipse":
                # Ellipse represented by Visio Ellipse row.
                geom.remove(geom[-1]); row=ET.SubElement(geom,tag("Ellipse"),{"IX":"1"})
                for k,v in [("X",w/192),("Y",h/192),("A",w/96),("B",h/192),("C",w/192),("D",h/96)]: ET.SubElement(row,tag(k)).text=str(v)
            else:
                for ix,xx,yy in [(2,w/96,0),(3,w/96,h/96),(4,0,h/96),(5,0,0)]:
                    row=ET.SubElement(geom,tag("LineTo"),{"IX":str(ix)}); ET.SubElement(row,tag("X")).text=str(xx); ET.SubElement(row,tag("Y")).text=str(yy)
        elif d["kind"]=="line":
            row=ET.SubElement(geom,tag("MoveTo"),{"IX":"1"}); ET.SubElement(row,tag("X")).text="0"; ET.SubElement(row,tag("Y")).text="0"
            row=ET.SubElement(geom,tag("LineTo"),{"IX":"2"}); ET.SubElement(row,tag("X")).text=str(float(d["x2"])/96); ET.SubElement(row,tag("Y")).text=str(-float(d["y2"])/96)
        elif d["kind"]=="text":
            tx=ET.SubElement(sh,tag("Text")); tx.text=d.get("text","")
        elif d["kind"]=="path":
            pts=d.get("points",[])
            if pts:
                first=pts[0]; row=ET.SubElement(geom,tag("MoveTo"),{"IX":"1"}); ET.SubElement(row,tag("X")).text=str(float(first[0])/96); ET.SubElement(row,tag("Y")).text=str(-float(first[1])/96)
                for j,p in enumerate(pts[1:],2):
                    row=ET.SubElement(geom,tag("LineTo"),{"IX":str(j)}); ET.SubElement(row,tag("X")).text=str(float(p[0])/96); ET.SubElement(row,tag("Y")).text=str(-float(p[1])/96)
        shapes.append(sh)
    page=ET.Element(tag("PageContents"))
    page.addprevious # no-op for compatibility
    ss=ET.SubElement(page,tag("Shapes"))
    for s in shapes: ss.append(s)
    pages=ET.Element(tag("Pages")); pg=ET.SubElement(pages,tag("Page"),{"ID":"0","Name":"Page-1","NameU":"Page-1","ViewScale":"1","ViewCenterX":"5.84","ViewCenterY":"4.14"})
    ET.SubElement(pg,tag("PageSheet"))
    relroot='''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/document" Target="visio/document.xml"/></Relationships>'''
    content='''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types" xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/visio/document.xml" ContentType="application/vnd.ms-visio.drawing.main+xml"/><Override PartName="/visio/pages/pages.xml" ContentType="application/vnd.ms-visio.pages+xml"/><Override PartName="/visio/pages/page1.xml" ContentType="application/vnd.ms-visio.page+xml"/></Types>'''
    doc=f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><VisioDocument xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><DocumentSettings/><Colors/><FaceNames/><StyleSheets/><DocumentSheet/></VisioDocument>'''
    pagesrel='''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/page" Target="page1.xml"/></Relationships>'''
    pagerel='''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'''
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",content); z.writestr("_rels/.rels",relroot)
        z.writestr("visio/document.xml",doc); z.writestr("visio/pages/pages.xml",ET.tostring(pages,encoding="utf-8",xml_declaration=True))
        z.writestr("visio/pages/_rels/pages.xml.rels",pagesrel); z.writestr("visio/pages/page1.xml",ET.tostring(page,encoding="utf-8",xml_declaration=True))
        z.writestr("visio/pages/_rels/page1.xml.rels",pagerel)

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle("PLMtoVISIO — редактор схем"); self.resize(1450,900)
        self.canvas=Canvas(self); self.setCentralWidget(self.canvas); self.current_file=None
        self.setStatusBar(QStatusBar()); self.statusBar().showMessage("Готово · Проект не сохранён")
        self.build_toolbar(); self.build_docks(); self.build_menu(); self.apply_style()
    def apply_style(self):
        self.setStyleSheet("""
        QMainWindow{background:#f3f5f8} QToolBar{background:#ffffff;border:0;border-bottom:1px solid #dce2e9;padding:7px;spacing:5px}
        QToolButton{padding:7px 10px;border-radius:5px} QToolButton:hover{background:#e8effa}
        QDockWidget{font-weight:600} QLineEdit,QComboBox{padding:7px;border:1px solid #cbd5e1;border-radius:5px;background:white}
        QPushButton{padding:7px 12px;border:1px solid #cbd5e1;border-radius:5px;background:white}
        QPushButton:hover{background:#eff6ff} QTreeWidget{background:white;border:0}
        """)
    def build_toolbar(self):
        tb=QToolBar("Основная панель"); tb.setIconSize(QSize(18,18)); self.addToolBar(tb)
        for name,fn in [("Новый",self.new_file),("Открыть",self.open_file),("Сохранить",self.save_file),("Добавить объект PLM",self.add_plm),("Импорт 3D",self.import_3d)]:
            a=QAction(name,self); a.triggered.connect(fn); tb.addAction(a); tb.addSeparator() if name=="Импорт 3D" else None
        for name,tool in [("Выбор","select"),("Прямоугольник","rect"),("Эллипс","ellipse"),("Линия","line")]:
            a=QAction(name,self); a.triggered.connect(lambda checked=False,t=tool:self.set_tool(t)); tb.addAction(a)
        a=QAction("Текст",self); a.triggered.connect(self.add_text); tb.addAction(a)
        tb.addSeparator()
        for name,fn in [("Увеличить",lambda:self.canvas.scale(1.2,1.2)),("Уменьшить",lambda:self.canvas.scale(.83,.83)),("Вписать лист",self.fit_page),("Экспорт VSDX",self.export_vsdx)]:
            a=QAction(name,self); a.triggered.connect(fn); tb.addAction(a)
    def build_docks(self):
        dock=QDockWidget("Библиотека объектов",self); tree=QTreeWidget(); tree.setHeaderHidden(True)
        for label in ["Союз-PLM","Локальные объекты","Последние использованные","Избранное"]:
            root=QTreeWidgetItem([label]); tree.addTopLevelItem(root)
        dock.setWidget(tree); self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea,dock)
        prop=QDockWidget("Свойства",self); panel=QWidget(); form=QFormLayout(panel)
        self.prop_name=QLabel("Ничего не выбрано"); self.prop_x=QLabel("—"); self.prop_y=QLabel("—")
        form.addRow("Объект:",self.prop_name); form.addRow("X:",self.prop_x); form.addRow("Y:",self.prop_y)
        b=QPushButton("Удалить выбранное"); b.clicked.connect(self.delete_selected); form.addRow(b)
        prop.setWidget(panel); self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,prop)
    def build_menu(self):
        m=self.menuBar().addMenu("Файл")
        for t,f in [("Новый",self.new_file),("Открыть…",self.open_file),("Сохранить",self.save_file),("Сохранить как…",self.save_as),("Экспорт VSDX…",self.export_vsdx),("Экспорт SVG…",self.export_svg),("Выход",self.close)]:
            a=m.addAction(t); a.triggered.connect(f)
        edit=self.menuBar().addMenu("Правка"); a=edit.addAction("Удалить"); a.triggered.connect(self.delete_selected)
        view=self.menuBar().addMenu("Вид"); a=view.addAction("Сетка"); a.setCheckable(True); a.setChecked(True); a.triggered.connect(lambda v:setattr(self.canvas,"grid",v))
    def set_tool(self,t):
        self.canvas.tool=t; self.canvas.setCursor(Qt.CrossCursor if t!="select" else Qt.ArrowCursor)
    def fit_page(self): self.canvas.fitInView(QRectF(0,0,PAGE_W,PAGE_H),Qt.AspectRatioMode.KeepAspectRatio)
    def add_text(self):
        text,ok=QInputDialog.getMultiLineText(self,"Текст","Введите текст:")
        if ok and text:
            it=make_item(self.canvas.scene,{"kind":"text","x":120,"y":120,"text":text,"stroke":"#172b4d"})
            self.canvas.scene.clearSelection(); it.setSelected(True)
    def add_plm(self):
        dlg=LibraryDialog(self)
        if dlg.exec()==QDialog.DialogCode.Accepted:
            row=dlg.selected()
            if row:
                label=row.get("designation") or row.get("name","PLM object")
                it=make_item(self.canvas.scene,{"kind":"rect","x":160,"y":150,"w":180,"h":90,"stroke":"#2563eb","fill":"#eff6ff"})
                txt=make_item(self.canvas.scene,{"kind":"text","x":170,"y":180,"text":label,"stroke":"#172b4d"})
                it.setSelected(True)
                self.statusBar().showMessage("Добавлена карточка объекта; для геометрии импортируйте CAD-модель.")
    def import_3d(self):
        f,_=QFileDialog.getOpenFileName(self,"Открыть 3D-модель","","3D meshes (*.stl *.obj *.ply *.glb *.gltf);;STEP/IGES (*.step *.stp *.iges *.igs)")
        if not f:return
        ext=Path(f).suffix.lower()
        try:
            if ext in (".step",".stp",".iges",".igs"):
                fc,_=QFileDialog.getOpenFileName(self,"Укажите FreeCADCmd.exe (один раз)","C:/Program Files/FreeCAD 1.0/bin","FreeCADCmd.exe (FreeCADCmd.exe)")
                if not fc: return
                meshfile=Path(tempfile.gettempdir())/(Path(f).stem+"_plm_mesh.stl")
                macro=Path(tempfile.gettempdir())/"plm_export.FCMacro"
                macro.write_text("import FreeCAD, Part\\ndoc=FreeCAD.newDocument('Convert')\\nshape=Part.read(r'"+f.replace("\\\\","/")+"')\\nobj=doc.addObject('Part::Feature','Model'); obj.Shape=shape\\ndoc.recompute()\\nPart.export([obj],r'"+str(meshfile).replace("\\\\","/")+"')\\n",encoding="utf-8")
                subprocess.run([fc,str(macro)],check=True,timeout=180)
                f=str(meshfile)
            mesh=trimesh.load(f,force="mesh")
            if not isinstance(mesh,trimesh.Trimesh): mesh=trimesh.util.concatenate(tuple(mesh.geometry.values()))
            dlg=ProjectionDialog(self,mesh)
            if dlg.exec()==QDialog.DialogCode.Accepted:
                dlg.insert(self.canvas.scene); self.statusBar().showMessage(f"Импортирована проекция: {Path(f).name}")
        except Exception as ex: QMessageBox.critical(self,"Ошибка импорта 3D",f"Не удалось обработать модель:\n{ex}")
    def delete_selected(self):
        for it in self.canvas.scene.selectedItems(): self.canvas.scene.removeItem(it)
    def update_properties(self):
        items=self.canvas.scene.selectedItems()
        if items:
            it=items[0]; self.prop_name.setText(str(it.data(0) or "Объект")); self.prop_x.setText(f"{it.pos().x():.1f}"); self.prop_y.setText(f"{it.pos().y():.1f}")
        else: self.prop_name.setText("Ничего не выбрано"); self.prop_x.setText("—"); self.prop_y.setText("—")
    def all_items(self): return [i for i in self.canvas.scene.items() if i.data(0) is not None]
    def save_as(self):
        f,_=QFileDialog.getSaveFileName(self,"Сохранить проект","","PLMtoVISIO (*.plmv)")
        if f:
            if not f.lower().endswith(".plmv"): f+=".plmv"
            self.current_file=f; self.save_file()
    def save_file(self):
        if not self.current_file:return self.save_as()
        data={"version":1,"page":{"width":PAGE_W,"height":PAGE_H},"items":[item_record(i) for i in self.all_items()]}
        Path(self.current_file).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        self.statusBar().showMessage("Сохранено: "+self.current_file)
    def open_file(self):
        f,_=QFileDialog.getOpenFileName(self,"Открыть проект","","PLMtoVISIO (*.plmv)")
        if not f:return
        try:
            data=json.loads(Path(f).read_text(encoding="utf-8")); self.canvas.scene.clear()
            for d in data.get("items",[]): make_item(self.canvas.scene,d)
            self.current_file=f; self.statusBar().showMessage("Открыт: "+f)
        except Exception as ex: QMessageBox.critical(self,"Ошибка проекта",str(ex))
    def new_file(self):
        if self.all_items() and QMessageBox.question(self,"Новый проект","Очистить текущий лист?")!=QMessageBox.StandardButton.Yes:return
        self.canvas.scene.clear(); self.current_file=None
    def export_vsdx(self):
        f,_=QFileDialog.getSaveFileName(self,"Экспорт в Visio","","Visio (*.vsdx)")
        if f:
            if not f.lower().endswith(".vsdx"): f+=".vsdx"
            try: export_vsdx(self.all_items(),f); QMessageBox.information(self,"Экспорт","Файл VSDX создан:\n"+f)
            except Exception as ex: QMessageBox.critical(self,"Ошибка экспорта",str(ex))
    def export_svg(self):
        f,_=QFileDialog.getSaveFileName(self,"Экспорт SVG","","SVG (*.svg)")
        if f: export_svg(self.all_items(),f); QMessageBox.information(self,"Экспорт","SVG сохранён.")
def main():
    app=QApplication(sys.argv); app.setApplicationName(APP_NAME)
    w=MainWindow(); w.show(); w.fit_page(); sys.exit(app.exec())
if __name__=="__main__": main()
