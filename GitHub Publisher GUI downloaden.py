"""DXFtoQET GitHub publisher GUI. Run beside run.py. Requires Git and PySide6."""
import ast, re, subprocess, sys
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QCheckBox,QComboBox,QPlainTextEdit,QMessageBox)
ROOT=Path(__file__).resolve().parent
EXPECTED='https://github.com/rdsivd/DXFtoQET-2026-27.git'
IGNORE='\n'.join(['.venv/','venv/','__pycache__/','*.py[cod]','.env','.env.*','!.env.example','archief/','**/archief/','*.backup*','*.log','dist/','build/','.idea/','.vscode/','*.zip','*.qet','*.dxf','*.elmt'])+'\n'
def git(*args,check=True):
 p=subprocess.run(['git',*args],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace')
 if check and p.returncode:raise RuntimeError((p.stderr or p.stdout).strip())
 return p.stdout.strip(),p.returncode
def version():
 path=ROOT/'dxfqet'/'__init__.py'
 if not path.exists():return 'unknown'
 tree=ast.parse(path.read_text(encoding='utf-8-sig'))
 for node in tree.body:
  if isinstance(node,ast.Assign) and isinstance(node.value,ast.Constant):
   if any(isinstance(t,ast.Name) and t.id in ('__version__','VERSION','version') for t in node.targets):return str(node.value.value)
 return 'unknown'
class Window(QMainWindow):
 def __init__(self):
  super().__init__();self.setWindowTitle('DXFtoQET | GitHub Publisher');self.resize(800,610)
  base=QWidget();self.setCentralWidget(base);v=QVBoxLayout(base)
  v.addWidget(QLabel('Repository: '+EXPECTED))
  self.ver=QLabel('Application version: '+version());v.addWidget(self.ver)
  row=QHBoxLayout();v.addLayout(row);row.addWidget(QLabel('Commit message:'))
  self.message=QLineEdit('v'+version()+' - DXFtoQET update');row.addWidget(self.message)
  self.mode=QComboBox();self.mode.addItems(['Publish changed files','Refresh all repository files (normal push)']);v.addWidget(self.mode)
  self.include=QCheckBox('Include generated DXF / QET / ELMT / ZIP files (not recommended)');v.addWidget(self.include)
  self.dry=QCheckBox('Preview only, do not commit or push');self.dry.setChecked(True);v.addWidget(self.dry)
  self.confirm=QCheckBox('I have reviewed the file list and authorize publication');v.addWidget(self.confirm)
  buttons=QHBoxLayout();v.addLayout(buttons)
  scan=QPushButton('Preview files');scan.clicked.connect(self.preview);buttons.addWidget(scan)
  publish=QPushButton('Commit and push');publish.clicked.connect(self.publish);buttons.addWidget(publish)
  self.log=QPlainTextEdit();self.log.setReadOnly(True);v.addWidget(self.log,1)
 def note(self,text):self.log.appendPlainText(str(text))
 def prepare(self):
  if not (ROOT/'run.py').exists() or not (ROOT/'dxfqet'/'__init__.py').exists():raise RuntimeError('Place script beside run.py')
  _,code=git('rev-parse','--is-inside-work-tree',check=False)
  if code:raise RuntimeError('Not a Git checkout. Clone the repository first to avoid unrelated histories.')
  remote,_=git('remote','get-url','origin');
  if remote.rstrip('/').removesuffix('.git')!=EXPECTED.removesuffix('.git'):raise RuntimeError('Origin differs from expected GitHub repository')
  branch,_=git('branch','--show-current')
  if not branch:raise RuntimeError('No active branch')
  return branch
 def candidates(self):
  tracked,_=git('ls-files','-co','--exclude-standard')
  names=sorted(set(tracked.splitlines()))
  blocked=('.venv/','venv/','archief/','dxfqet/archief/','__pycache__/')
  excluded=('.dxf','.qet','.elmt','.zip','.log','.pem','.key','.p12','.pfx')
  return [x for x in names if not any(p in x for p in blocked) and not x.endswith(('.pem','.key','.p12','.pfx')) and (self.include.isChecked() or not x.lower().endswith(excluded)) and not Path(x).name.startswith('.env')]
 def preview(self):
  try:
   branch=self.prepare();files=self.candidates();self.note('Branch: '+branch+' | Version: '+version())
   self.note('Mode: '+self.mode.currentText()+'\nFiles considered ('+str(len(files))+'):\n'+'\n'.join(files))
   self.note('Tracked deletions will be included only in Refresh all mode.')
  except Exception as e:QMessageBox.critical(self,'Preview failed',str(e))
 def publish(self):
  try:
   branch=self.prepare()
   if self.dry.isChecked():self.preview();return
   if not self.confirm.isChecked():raise RuntimeError('Review and authorization checkbox required')
   msg=self.message.text().strip()
   if not msg:raise RuntimeError('Commit message required')
   files=self.candidates()
   if not files:raise RuntimeError('No files to stage')
   # Fetch before staging or committing, to avoid creating a commit on diverged history.
   git('fetch','origin')
   _,exists=git('show-ref','--verify','--quiet','refs/remotes/origin/'+branch,check=False)
   if exists==0:
    behind,_=git('rev-list','--count','HEAD..origin/'+branch)
    if int(behind):raise RuntimeError('Remote has newer commits. Pull/reconcile before publishing.')
   if self.mode.currentIndex()==1:
    # All non-excluded source files, including tracked deletions.
    git('add','-A','--',*files)
    deleted,_=git('ls-files','--deleted')
    for name in deleted.splitlines():
     if name not in files and not any(part in name for part in ('archief/','.venv/')):git('add','-u','--',name)
   else:git('add','--',*files)
   staged,_=git('diff','--cached','--name-only')
   if not staged:self.note('Nothing changed.');return
   if QMessageBox.question(self,'Confirm publication','Commit and push these files?\n\n'+staged[:3500])!=QMessageBox.StandardButton.Yes:return
   git('commit','-m',msg)
   git('push','-u','origin',branch)
   self.note('Published: '+msg+'\n'+staged)
  except Exception as e:QMessageBox.critical(self,'Publication failed',str(e));self.note('ERROR: '+str(e))
if __name__=='__main__':
 app=QApplication(sys.argv);w=Window();w.show();sys.exit(app.exec())
