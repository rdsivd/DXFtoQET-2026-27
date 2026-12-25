"""Optional v1.027.0 navigation and theme layer; conversion logic is unchanged."""

import json

from PySide6.QtCore import Qt, QSettings

from PySide6.QtGui import QColor

from PySide6.QtWidgets import (QApplication,QWidget,QVBoxLayout,QHBoxLayout,QPushButton,

    QLabel,QDialog,QComboBox,QColorDialog,QLineEdit,QFormLayout,QDialogButtonBox,QInputDialog,QMessageBox)



STORE = QSettings('RonnyDesmedt','DXFtoQET')

PRESETS = {

 'Default': ['#edf3f8','#142c46','#0078d4','#ffffff','#103f70'],

 'Licht': ['#f6f8fb','#1b2838','#2875bd','#ffffff','#dce7f2'],

 'Donker': ['#182331','#edf5ff','#297cce','#26364a','#101a27'],

 'DXF-to-QET Blue & Green': ['#e3f3ff','#142c46','#0078d4','#ffffff','#103f70'],

}

FIELDS = ['Achtergrond','Tekst','Accent','Panelen','Navigatie']



def custom():

 try:

  data=json.loads(STORE.value('gui/custom_themes','{}'))

  return {k:v for k,v in data.items() if isinstance(v,list) and len(v)==5 and all(QColor(c).isValid() for c in v)}

 except (ValueError,TypeError): return {}



def theme_names(): return list(PRESETS)+list(custom())+['Systeem']



def apply_theme(app, name):

 if name == 'Systeem': app.setStyleSheet('');return

 colors=(PRESETS | custom()).get(name,PRESETS['Default'])

 bg,fg,accent,panel,nav=colors

 light=QColor(accent).lighter(135).name();dark=QColor(accent).darker(155).name()

 app.setStyleSheet(f"""QWidget {{background:{bg};color:{fg};font-size:10pt;}}

 QMainWindow,QDialog {{background:{bg};}}

 QGroupBox,QTabWidget::pane,QTreeWidget,QListWidget,QPlainTextEdit,QGraphicsView,

 QLineEdit,QComboBox,QTextBrowser,QTableWidget {{background:{panel};color:{fg};border:1px solid {nav};border-radius:5px;}}

 QPushButton {{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {light},stop:0.45 {accent},stop:1 {dark});color:white;

 border:1px solid {dark};border-top:2px solid {light};border-bottom:3px solid {dark};border-radius:8px;padding:7px 12px;font-weight:600;}}

 QPushButton:hover {{border:2px solid {light};}}

 QPushButton:pressed {{padding-top:9px;padding-bottom:5px;background:{dark};}}

 QTabBar::tab {{background:{nav};color:white;padding:9px 12px;border-radius:4px;}}

 QTabBar::tab:selected {{background:{accent};}}

 QSplitter::handle {{background:{nav};}}

 """)



def configure(window):

 dlg=QDialog(window);dlg.setWindowTitle('About - Interface en thema');dlg.resize(460,370)

 lay=QVBoxLayout(dlg);lay.addWidget(QLabel('DXF-to-QET Converter v'+__import__('dxfqet').__version__))

 form=QFormLayout();lay.addLayout(form)

 mode=QComboBox();mode.addItems(['Nieuwe GUI','Oude GUI']);mode.setCurrentIndex(0 if STORE.value('gui/mode','new')=='new' else 1)

 form.addRow('Interface',mode)

 theme=QComboBox();theme.addItems(theme_names());theme.setCurrentText(STORE.value('gui/theme','DXF-to-QET Blue & Green'));form.addRow('Thema',theme)

 def change_theme(name):

  STORE.setValue('gui/theme',name);apply_theme(QApplication.instance(),name)

 theme.currentTextChanged.connect(change_theme)

 def change_mode(i):

  STORE.setValue('gui/mode','new' if i==0 else 'old')

  QMessageBox.information(dlg,'Interface','Herstart de applicatie om de GUI te wisselen.')

 mode.currentIndexChanged.connect(change_mode)

 def edit():

  name,ok=QInputDialog.getText(dlg,'Thema Creator','Naam eigen thema:')

  name=name.strip()

  if not ok or not name:return

  if name in PRESETS or name=='Systeem': QMessageBox.warning(dlg,'Naam','Kies een andere naam.');return

  data=custom();values=list(data.get(name,PRESETS['DXF-to-QET Blue & Green']))

  for i,label in enumerate(FIELDS):

   color=QColorDialog.getColor(QColor(values[i]),dlg,label)

   if not color.isValid():return

   values[i]=color.name()

  data[name]=values;STORE.setValue('gui/custom_themes',json.dumps(data));theme.clear();theme.addItems(theme_names());theme.setCurrentText(name)

 def remove():

  name=theme.currentText();data=custom()

  if name in data:

   del data[name];STORE.setValue('gui/custom_themes',json.dumps(data));theme.clear();theme.addItems(theme_names());theme.setCurrentText('Default')

 row=QHBoxLayout();lay.addLayout(row)

 create=QPushButton('Kleurkiezer / Thema Creator');create.clicked.connect(edit);row.addWidget(create)

 delete=QPushButton('Verwijder eigen thema');delete.clicked.connect(remove);row.addWidget(delete)

 lay.addWidget(QLabel('Thema wordt toegepast op alle pagina’s. GUI-wissel na herstart.'))

 close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);close.rejected.connect(dlg.reject);lay.addWidget(close);dlg.exec()



def setup(window):

 app=QApplication.instance()

 mode=STORE.value('gui/mode','new')

 if mode=='new':

  # Shell has no .tabs: locate the actual tab widget safely.

  from PySide6.QtWidgets import QTabWidget

  tabs = getattr(window, 'tabs', None)

  if not isinstance(tabs, QTabWidget):

   candidates = window.findChildren(QTabWidget)

   tabs = max(candidates, key=lambda t: t.count(), default=None)

  if tabs is not None:

   tabs.setTabPosition(QTabWidget.TabPosition.West)

   tabs.setDocumentMode(True)

   tabs.setMinimumWidth(450)

  window.resize(1500,940)

  if hasattr(window,'preview_tabs'):

   window.preview_tabs.setMinimumHeight(360)

  # Existing pages, widgets and signal connections remain the source of truth.

 if mode=='new': install_eight_page_navigation(window)
 window.menuBar().addAction('Interface / Thema',lambda:configure(window))

 apply_theme(app,STORE.value('gui/theme','DXF-to-QET Blue & Green'))



def install_eight_page_navigation(window):
 """GUI-only navigation: preserve original conversion widgets and callbacks."""
 from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget, QLabel, QPushButton, QPlainTextEdit, QTabWidget
 from PySide6.QtCore import Qt
 from PySide6.QtGui import QFont
 outer=window.centralWidget().layout()
 old=outer.itemAt(0).layout()
 if old is None: return
 while old.count():
  item=old.takeAt(0)
  if item.widget(): item.widget().hide()
 outer.removeItem(old)
 nav=QHBoxLayout();outer.insertLayout(0,nav)
 stack=window.stack
 def page(title,description):
  w=QWidget();lay=QVBoxLayout(w);heading=QLabel(title);f=heading.font();f.setPointSize(16);f.setBold(True);heading.setFont(f);lay.addWidget(heading);lay.addWidget(QLabel(description));return w,lay
 # ABOUT_POWERPOINT_V10277: slide 1, logo left and scrollable GitHub README right.
 from PySide6.QtWidgets import QTextBrowser, QSplitter, QSizePolicy
 from PySide6.QtGui import QPixmap
 from PySide6.QtCore import QTimer
 from pathlib import Path
 about=QWidget()
 al=QHBoxLayout(about)
 al.setContentsMargins(8,8,8,8)
 splitter=QSplitter(Qt.Orientation.Horizontal,about)
 logo=QLabel()
 logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
 logo.setMinimumWidth(210)
 logo.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
 try:
  from .shortcut_helper import resource_path
  pix=QPixmap(str(resource_path('dxftoqet_logo.png')))
  if pix.isNull():
   pix=QPixmap(str(resource_path('DXFtoQET_Icon.ico')))
  if not pix.isNull():
   logo.setPixmap(pix.scaled(430,430,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
  else: logo.setText('DXF to QET Converter')
 except Exception:
  logo.setText('DXF to QET Converter')
 readme=QTextBrowser()
 readme.setObjectName('about_github_readme')
 readme.setOpenExternalLinks(True)
 readme.setReadOnly(True)
 readme.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
 splitter.addWidget(logo)
 splitter.addWidget(readme)
 splitter.setStretchFactor(0,2)
 splitter.setStretchFactor(1,3)
 splitter.setSizes([560,840])
 al.addWidget(splitter,1)
 github='https://github.com/rdsivd/DXF-to-QET-Converter'
 raw='https://raw.githubusercontent.com/rdsivd/DXF-to-QET-Converter/main/README.md'
 local_readme=Path(__file__).resolve().parent.parent/'README.md'
 if local_readme.is_file():
  try: readme.setMarkdown(local_readme.read_text(encoding='utf-8'))
  except OSError: pass
 if not readme.toPlainText().strip():
  readme.setHtml('<h2>DXF to QET Converter</h2><p>README: <a href="'+github+'">'+github+'</a></p><p>De online README wordt geladen.</p>')
 # Network fetch is asynchronous; no GUI blocking on slow/offline connections.
 from PySide6.QtCore import QObject, Signal, QRunnable, QThreadPool
 class _ReadmeSignals(QObject):
  ready=Signal(str)
 class _ReadmeJob(QRunnable):
  def __init__(self,signals):
   super().__init__();self.signals=signals
  def run(self):
   try:
    from urllib.request import Request,urlopen
    req=Request(raw,headers={'User-Agent':'DXFtoQET-About/1.027.7'})
    with urlopen(req,timeout=6) as response:
     text=response.read(1024*1024).decode('utf-8','replace')
    if text.strip(): self.signals.ready.emit(text)
   except Exception: pass
 signals=_ReadmeSignals(about)
 signals.ready.connect(readme.setMarkdown)
 QTimer.singleShot(0,lambda:QThreadPool.globalInstance().start(_ReadmeJob(signals)))
 inspector,il=page('DXF block Inspector','De bestaande inspector blijft bereikbaar vanuit de projectpagina.');il.addStretch()
 collections,cl=page('QET ELMT collections','Elementcollecties blijven beschikbaar in de bestaande converterinterface.');cl.addStretch()
 log, ll=page('Log','Algemeen proceslog voor ELMT- en projectconversie.')
 dock=getattr(window,'process_log_dock',None)
 if dock is not None and dock.widget() is not None:
  panel=dock.widget()
  panel.setParent(log)
  dock.hide()
  ll.addWidget(panel,1)
 else:
  ll.addWidget(QLabel('Proceslog niet beschikbaar.'))
 # Existing stack order: Settings, ELMT, Project, Title blocks.
 for w in (inspector,collections,log,about):stack.addWidget(w)

 # GUI_COLLECTIONS_V10278: retain original conversion callbacks and models.
 from PySide6.QtWidgets import QSplitter, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QPushButton, QTabWidget
 from PySide6.QtCore import Qt
 legacy=window.elmt
 if not all(hasattr(legacy,k) for k in ('collection_trees','collection_preview','collection_tabs','preview_tabs')):
  raise RuntimeError('Existing collection widgets missing')
 # Move existing trees, not their models or signal handlers.
 if cl.count() and cl.itemAt(cl.count()-1).spacerItem(): cl.takeAt(cl.count()-1)
 # Column titles belong to their respective panels, not a spacing-dependent label.
 columns=QSplitter(Qt.Orientation.Horizontal,collections)
 for key,title in (('user','User'),('company','Company')):
  tree=legacy.collection_trees[key]
  index=legacy.collection_tabs.indexOf(tree)
  if index>=0: legacy.collection_tabs.removeTab(index)
  tree.setParent(collections)
  tree.setVisible(True)
  tree.setMinimumWidth(170)
 user=legacy.collection_trees['user'];company=legacy.collection_trees['company']
 center=QWidget();cv=QVBoxLayout(center)
 cv.addWidget(QLabel('Selected QET element'))
 # A dedicated preview keeps the converter's existing preview index intact.
 from .main import QETPreview
 collection_view=QETPreview()
 cv.addWidget(collection_view,1)
 def show_collection(key,index):
  from pathlib import Path
  path=Path(legacy.collection_models[key].filePath(index))
  if path.is_file() and path.suffix.lower()=='.elmt':
   legacy.select_element_for_properties(path)
   try: collection_view.show_element(path)
   except Exception: collection_view.scene().clear()
 user.clicked.connect(lambda index:show_collection('user',index))
 company.clicked.connect(lambda index:show_collection('company',index))
 # Existing double-click handlers from main.py open the QET element editor.
 # Do not connect a duplicate handler.
 left=QWidget();left_lay=QVBoxLayout(left);left_lay.addWidget(QLabel('User collection'));left_lay.addWidget(user,1)
 right=QWidget();right_lay=QVBoxLayout(right);right_lay.addWidget(QLabel('Company collection'));right_lay.addWidget(company,1)
 columns.addWidget(left);columns.addWidget(center);columns.addWidget(right)
 columns.setStretchFactor(0,1);columns.setStretchFactor(1,2);columns.setStretchFactor(2,1)
 columns.setSizes([350,700,350])
 cl.addWidget(columns,1)
 for tree in (user,company):
  tree.show()
 columns.show()
 actions=QHBoxLayout()
 refresh=QPushButton('Refresh collections');refresh.clicked.connect(legacy.refresh_collections)
 actions.addWidget(refresh)
 props=QPushButton('Element properties...');props.clicked.connect(legacy.edit_selected_element)
 actions.addWidget(props)
 cl.addLayout(actions)
 # Remove obsolete empty collection pane from conversion page.
 old_tabs=legacy.collection_tabs
 old_panel=old_tabs.parentWidget()
 if old_panel is not None and old_panel is not legacy: old_panel.hide()
 # Hide only the old properties control, leaving About and preview intact.
 legacy.properties_button.hide()
 # Keep source/result and preview functional; give them available width.
 for splitter in legacy.findChildren(QSplitter):
  if splitter.count()==2 and splitter.widget(0) is legacy.preview_tabs:
   splitter.setSizes([1100,0])
 if legacy.preview_tabs.count()>2: legacy.preview_tabs.setTabVisible(2,False)
 # About: GitHub link below logo and resolve relative README image paths.
 logo_column=QWidget(about);logo_layout=QVBoxLayout(logo_column)
 splitter.replaceWidget(0,logo_column)
 logo_layout.addWidget(logo,1)
 github_link=QLabel('<a href="'+github+'">GitHub: DXF-to-QET-Converter</a>')
 github_link.setOpenExternalLinks(True)
 github_link.setAlignment(Qt.AlignmentFlag.AlignCenter)
 logo_layout.addWidget(github_link)
 from PySide6.QtCore import QUrl
 from PySide6.QtGui import QTextDocument
 import re as _re
 def github_markdown(markdown):
  # Relative Markdown images resolve to the GitHub raw content location.
  base='https://raw.githubusercontent.com/rdsivd/DXFtoQET-2026-27/main/'
  def image(match):
   path=match.group(2).strip()
   if path.startswith(('https://','http://','data:','/')):return match.group(0)
   from urllib.parse import urljoin
   return '!['+match.group(1)+']('+urljoin(base,path)+')'
  return _re.sub(r'!\[([^\]]*)\]\(([^)]+)\)',image,markdown)
 # Qt QTextBrowser does not automatically fetch remote images; load via resource provider.
 from PySide6.QtCore import QObject, Signal, QRunnable, QThreadPool
 from PySide6.QtGui import QImage
 class ImageSignals(QObject):
  ready=Signal(str,bytes)
 image_signals=ImageSignals(about)
 class ImageJob(QRunnable):
  def __init__(self,url):super().__init__();self.url=url
  def run(self):
   try:
    from urllib.request import Request,urlopen
    with urlopen(Request(self.url,headers={'User-Agent':'DXFtoQET-GUI/1.027.8'}),timeout=8) as response:
     data=response.read(5*1024*1024+1)
    if len(data)<=5*1024*1024:image_signals.ready.emit(self.url,data)
   except Exception:pass
 def loaded_image(url,data):
  image=QImage.fromData(data)
  if not image.isNull():
   readme.document().addResource(QTextDocument.ResourceType.ImageResource,QUrl(url),image)
   readme.viewport().update()
 image_signals.ready.connect(loaded_image)
 def render_readme(markdown):
  markdown=github_markdown(markdown)
  readme.setMarkdown(markdown)
  # Scale README images to available viewport width minus 40 px.
  from PySide6.QtGui import QTextImageFormat, QTextCursor
  doc=readme.document(); block=doc.begin()
  while block.isValid():
   it=block.begin()
   while not it.atEnd():
    frag=it.fragment()
    if frag.isValid() and frag.charFormat().isImageFormat():
     fmt=frag.charFormat().toImageFormat(); img=doc.resource(QTextDocument.ResourceType.ImageResource,fmt.name())
     if hasattr(img,'width') and img.width()>0:
      width=max(1,readme.viewport().width()-40);fmt.setWidth(min(width,img.width()));fmt.setHeight(img.height()*min(width,img.width())/img.width())
      cur=QTextCursor(doc);cur.setPosition(frag.position());cur.setPosition(frag.position()+frag.length(),QTextCursor.MoveMode.KeepAnchor);cur.setCharFormat(fmt)
    it+=1
   block=block.next()
  urls=set(_re.findall(r'!\[[^\]]*\]\((https?://[^)]+)\)',markdown))
  for url in urls:
   if url.startswith(('https://raw.githubusercontent.com/','https://github.com/')):
    QThreadPool.globalInstance().start(ImageJob(url))
 if local_readme.is_file():
  try:render_readme(local_readme.read_text(encoding='utf-8'))
  except OSError:pass
 try:signals.ready.disconnect(readme.setMarkdown)
 except (RuntimeError,TypeError):pass
 signals.ready.connect(render_readme)
 labels=['Settings','DXF to ELMT conversion','DXF to QET conversion','DXF block Inspector','QET ELMT collections','QET Title blocks','Log','About']
 indices=[0,1,2,4,6,3,7,8]
 buttons=[]
 for title,idx in zip(labels,indices):
  btn=QPushButton(title);btn.setCheckable(True);btn.setMinimumHeight(42);nav.addWidget(btn)
  btn.clicked.connect(lambda checked=False,i=idx:stack.setCurrentIndex(i))
  buttons.append(btn)
 def refresh(index):
  for btn,i in zip(buttons,indices):
   active=i==index;btn.setChecked(active)
   btn.setStyleSheet('QPushButton:checked {background:#16804a;color:white;border:3px solid #a4e6b9;font-weight:bold;}')
 stack.currentChanged.connect(refresh)
 stack.setCurrentIndex(1);refresh(1)
 window.resize(1600,940)
