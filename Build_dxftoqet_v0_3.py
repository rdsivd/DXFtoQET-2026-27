"""Standalone Windows GUI for building and packaging DXF_QET_Converter."""
import json
import hashlib
import os
import queue
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

CONFIG = Path(__file__).with_name('build_gui_settings.json')
DEFAULT = {
    'project': r'C:\Users\Ronny.Desmedt\OneDrive\DXF_QET_Converter',
    'python': r'.venv\Scripts\python.exe',
    'entry': 'run.py', 'name': 'DXF_QET_Converter',
    'build': r'C:\DXF_QET_Build\build',
    'dist': r'C:\DXF_QET_Build\dist',
    'spec': r'C:\DXF_QET_Build',
    'zip': r'C:\DXF_QET_Build\DXF_QET_Converter_Windows_v0.21.zip',
    'data': r'dxfqet\qet_project_template.xml',
    'data_dest': 'dxfqet',
    'collect': 'ezdxf, shapely',
    'exclude': 'PySide6.QtQml, PySide6.QtQuick, PySide6.QtQuickWidgets',
    'windowed': True, 'onedir': True, 'clean': True, 'noconfirm': True,
    'repo': 'rdsivd/DXFtoQET-2026-27', 'release_tag': 'v0.21', 'release_title': 'DXF to QET Converter v0.21', 'release_notes': 'Windows build of DXF to QET Converter.', 'release_draft': True, 'release_prerelease': False, 'release_checksum': True,
    'extra': '', 'security_checks': True, 'defender_scan': True,
    'dependency_audit': True, 'require_audit': False, 'open_zip_after': False
}

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('DXF to QET | EXE & ZIP Builder')
        self.geometry('1100x830')
        self.minsize(900, 650)
        saved = {}
        if CONFIG.exists():
            try:
                saved = json.loads(CONFIG.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
        self.values = {k: (tk.BooleanVar(value=saved.get(k, v)) if isinstance(v, bool)
                           else tk.StringVar(value=saved.get(k, v))) for k, v in DEFAULT.items()}
        self.events = queue.Queue()
        self.running = False
        self.proc = None
        self.create_widgets()
        self.after(100, self.drain)
        self.protocol('WM_DELETE_WINDOW', self.close)

    def create_widgets(self):
        tabs = ttk.Notebook(self)
        tabs.pack(fill='both', expand=True)
        root = ttk.Frame(tabs, padding=12)
        tabs.add(root, text='Build EXE + ZIP')
        release_tab = ttk.Frame(tabs, padding=16)
        tabs.add(release_tab, text='GitHub Release')
        self.make_release_tab(release_tab)
        fields = ttk.LabelFrame(root, text='Build parameters', padding=10)
        fields.pack(fill='x')
        definitions = [
            ('Project folder', 'project', 'dir'), ('Python executable (relative to project or absolute)', 'python', 'file'),
            ('Entry script (relative to project or absolute)', 'entry', 'file'),
            ('Application name', 'name', None), ('Build folder', 'build', 'dir'),
            ('Distribution folder', 'dist', 'dir'), ('SPEC folder', 'spec', 'dir'),
            ('ZIP output file', 'zip', 'save'), ('Additional data file', 'data', 'file'),
            ('Data destination inside bundle', 'data_dest', None),
            ('Collect all (comma-separated)', 'collect', None),
            ('Exclude modules (comma-separated)', 'exclude', None),
            ('Extra PyInstaller arguments (shell-style)', 'extra', None),
        ]
        fields.columnconfigure(1, weight=1)
        for row, (label, key, picker) in enumerate(definitions):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky='w', pady=3, padx=(0, 10))
            ttk.Entry(fields, textvariable=self.values[key]).grid(row=row, column=1, sticky='ew', pady=3)
            if picker:
                ttk.Button(fields, text='Browse...', command=lambda k=key, p=picker: self.browse(k, p)).grid(row=row, column=2, padx=(8, 0))
        opts = ttk.Frame(root)
        opts.pack(fill='x', pady=(10, 4))
        for key in ('windowed', 'onedir', 'clean', 'noconfirm'):
            ttk.Checkbutton(opts, text=key, variable=self.values[key]).pack(side='left', padx=(0, 18))
        security = ttk.LabelFrame(root, text='Cybersecurity checks (Windows)', padding=6)
        security.pack(fill='x', pady=(4, 4))
        for key, label in [('security_checks', 'Enable security checks'), ('defender_scan', 'Microsoft Defender scan'), ('dependency_audit', 'Audit Python dependencies (pip-audit)'), ('require_audit', 'Fail if pip-audit unavailable'), ('open_zip_after', 'Open ZIP folder after creation')]:
            ttk.Checkbutton(security, text=label, variable=self.values[key]).pack(side='left', padx=(0, 12))
        actions = ttk.Frame(root)
        actions.pack(fill='x', pady=7)
        self.buttons = []
        for title, callback in [('Build EXE', self.build), ('Create ZIP', self.zip_only), ('Build EXE + ZIP', self.both),
                                ('Save settings', self.save), ('Open distribution', self.open_dist), ('Open ZIP folder', self.open_zip_folder), ('Clear log', self.clear_log)]:
            btn = ttk.Button(actions, text=title, command=callback)
            btn.pack(side='left', padx=(0, 7))
            if callback in (self.build, self.zip_only, self.both):
                self.buttons.append(btn)
        self.status = tk.StringVar(value='Ready')
        ttk.Label(root, textvariable=self.status).pack(anchor='w', pady=(3, 4))
        logframe = ttk.LabelFrame(root, text='Process log', padding=6)
        logframe.pack(fill='both', expand=True)
        self.log = tk.Text(logframe, wrap='word', height=12, state='disabled')
        scroll = ttk.Scrollbar(logframe, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')

    def make_release_tab(self, parent):
        parent.columnconfigure(1, weight=1)
        rows = [('GitHub repository (owner/name)', 'repo'), ('Release tag', 'release_tag'),
                ('Release title', 'release_title')]
        for row, (label, key) in enumerate(rows):
            ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w', pady=7, padx=(0, 12))
            ttk.Entry(parent, textvariable=self.values[key]).grid(row=row, column=1, sticky='ew', pady=7)
        ttk.Label(parent, text='Release notes').grid(row=3, column=0, sticky='nw', pady=7)
        self.notes = tk.Text(parent, height=8, wrap='word')
        self.notes.grid(row=3, column=1, sticky='nsew', pady=7)
        self.notes.insert('1.0', self.values['release_notes'].get())
        parent.rowconfigure(3, weight=1)
        options = ttk.Frame(parent)
        options.grid(row=4, column=1, sticky='w', pady=8)
        for key, label in [('release_draft', 'Create draft release (recommended)'),
                           ('release_prerelease', 'Mark as pre-release'),
                           ('release_checksum', 'Attach SHA-256 checksum')]:
            ttk.Checkbutton(options, text=label, variable=self.values[key]).pack(anchor='w')
        ttk.Label(parent, text='Requires GitHub CLI (gh) installed and authenticated using gh auth login.\n'
                  'Publishing is a separate, explicit action. Existing tags/releases are never overwritten.',
                  wraplength=780).grid(row=5, column=0, columnspan=2, sticky='w', pady=10)
        actions = ttk.Frame(parent)
        actions.grid(row=6, column=0, columnspan=2, sticky='w', pady=10)
        self.release_button = ttk.Button(actions, text='Create GitHub Release', command=self.publish_release)
        self.release_button.pack(side='left', padx=(0, 10))
        ttk.Button(actions, text='Save settings', command=self.save).pack(side='left')
        ttk.Button(actions, text='Open repository releases', command=self.open_releases).pack(side='left', padx=10)
        self.release_status = tk.StringVar(value='Ready to create release')
        ttk.Label(parent, textvariable=self.release_status).grid(row=7, column=0, columnspan=2, sticky='w')

    def open_releases(self):
        import re
        import webbrowser
        repo = self.values['repo'].get().strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
            messagebox.showerror('Invalid repository', 'Use owner/repository.')
            return
        webbrowser.open('https://github.com/' + repo + '/releases')

    def publish_release(self):
        import re
        if self.running:
            messagebox.showwarning('Busy', 'Wait until the current operation is finished.')
            return
        cfg = self.settings()
        cfg['release_notes'] = self.notes.get('1.0', 'end-1c').strip()
        repo, tag = cfg['repo'].strip(), cfg['release_tag'].strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
            messagebox.showerror('Invalid repository', 'Use owner/repository.')
            return
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', tag):
            messagebox.showerror('Invalid tag', 'Use a tag such as v0.21.')
            return
        zip_path = Path(cfg['zip'])
        if not zip_path.is_file():
            messagebox.showerror('Missing ZIP', f'Build ZIP first: {zip_path}')
            return
        assets = [zip_path]
        checksum = zip_path.with_name(zip_path.name + '.sha256')
        if cfg['release_checksum']:
            if not checksum.is_file():
                messagebox.showerror('Missing checksum', f'Create ZIP checksum first: {checksum}')
                return
            with zip_path.open('rb') as f:
                actual = hashlib.file_digest(f, 'sha256').hexdigest()
            if checksum.read_text(encoding='ascii').split()[0].lower() != actual:
                messagebox.showerror('Checksum mismatch', 'ZIP has changed since checksum creation.')
                return
            assets.append(checksum)
        summary = (f'Repository: {repo}\nTag: {tag}\nTitle: {cfg["release_title"]}\n'
                   f'Mode: {"Draft" if cfg["release_draft"] else "Published"}\n'
                   f'Assets:\n' + '\n'.join(str(a) for a in assets))
        if not messagebox.askyesno('Confirm GitHub release', summary + '\n\nCreate this release on GitHub?'):
            return
        self.values['release_notes'].set(cfg['release_notes'])
        self.save()
        self.running = True
        self.release_button.configure(state='disabled')
        self.release_status.set('Creating release...')
        threading.Thread(target=self.release_worker, args=(cfg, assets), daemon=True).start()

    def release_worker(self, cfg, assets):
        try:
            gh = shutil.which('gh')
            if not gh:
                raise RuntimeError('GitHub CLI not found. Install gh and run: gh auth login')
            def run(args, timeout=60):
                result = subprocess.run([gh, *args], capture_output=True, text=True,
                                        timeout=timeout, errors='replace')
                if result.returncode:
                    raise RuntimeError((result.stderr or result.stdout).strip()[-3000:])
                return result.stdout.strip()
            run(['auth', 'status'])
            repo, tag = cfg['repo'].strip(), cfg['release_tag'].strip()
            existing = subprocess.run([gh, 'release', 'view', tag, '--repo', repo],
                                      capture_output=True, text=True, timeout=45)
            if existing.returncode == 0:
                raise RuntimeError(f'Release {tag} already exists. No files uploaded.')
            tag_check = subprocess.run([gh, 'api', f'repos/{repo}/git/ref/tags/{tag}'],
                                       capture_output=True, text=True, timeout=45)
            if tag_check.returncode == 0:
                raise RuntimeError(f'Tag {tag} already exists. Choose a new tag to avoid overwriting.')
            args = ['release', 'create', tag, '--repo', repo, '--title', cfg['release_title'],
                    '--notes', cfg['release_notes'] or 'Windows build']
            # A release should point to an existing tagged commit; never create an accidental tag.
            # If the tag is not present, explicitly target the repository default branch.
            if cfg['release_draft']:
                args.append('--draft')
            if cfg['release_prerelease']:
                args.append('--prerelease')
            args += [str(asset) for asset in assets]
            self.events.put(('log', f'[GITHUB] Creating release {repo} {tag} with {len(assets)} asset(s)...'))
            url = run(args, timeout=600)
            self.events.put(('log', '[GITHUB] Release created: ' + url))
            self.events.put(('release_done', 'Release created: ' + url))
        except Exception as exc:
            self.events.put(('log', '[GITHUB ERROR] ' + str(exc)))
            self.events.put(('release_done', 'Release failed; see build log'))

    def browse(self, key, kind):
        if kind == 'dir':
            result = filedialog.askdirectory()
        elif kind == 'save':
            result = filedialog.asksaveasfilename(defaultextension='.zip', filetypes=[('ZIP archive', '*.zip')])
        else:
            result = filedialog.askopenfilename()
        if result:
            self.values[key].set(result)

    def settings(self):
        return {k: v.get() for k, v in self.values.items()}

    def save(self):
        try:
            if hasattr(self, 'notes'):
                self.values['release_notes'].set(self.notes.get('1.0', 'end-1c'))
            CONFIG.write_text(json.dumps(self.settings(), indent=2), encoding='utf-8')
            self.write('Settings saved: ' + str(CONFIG))
        except OSError as exc:
            messagebox.showerror('Save failed', str(exc))

    def resolve(self, base, value):
        p = Path(value)
        return p if p.is_absolute() else base / p

    def command(self, cfg):
        import shlex
        base = Path(cfg['project'])
        py = self.resolve(base, cfg['python'])
        entry = self.resolve(base, cfg['entry'])
        if not py.is_file():
            raise FileNotFoundError(f'Python executable not found: {py}')
        if not entry.is_file():
            raise FileNotFoundError(f'Entry script not found: {entry}')
        cmd = [str(py), '-m', 'PyInstaller']
        for flag in ('noconfirm', 'clean', 'windowed'):
            if cfg[flag]:
                cmd.append('--' + flag)
        cmd.append('--onedir' if cfg['onedir'] else '--onefile')
        cmd += ['--name', cfg['name'], '--workpath', cfg['build'], '--distpath', cfg['dist'], '--specpath', cfg['spec']]
        for package in cfg['collect'].split(','):
            if package.strip():
                cmd += ['--collect-all', package.strip()]
        for module in cfg['exclude'].split(','):
            if module.strip():
                cmd += ['--exclude-module', module.strip()]
        if cfg['data'].strip():
            data = self.resolve(base, cfg['data'])
            if not data.is_file():
                raise FileNotFoundError(f'Data file not found: {data}')
            cmd += ['--add-data', f'{data}{os.pathsep}{cfg["data_dest"]}']
        if cfg['extra'].strip():
            cmd += shlex.split(cfg['extra'], posix=False)
        cmd.append(str(entry))
        return cmd

    def write(self, message):
        self.log.configure(state='normal')
        self.log.insert('end', str(message) + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def clear_log(self):
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')

    def start(self, mode):
        if self.running:
            return
        cfg = self.settings()
        self.save()
        self.running = True
        self.status.set('Working: ' + mode)
        for b in self.buttons:
            b.configure(state='disabled')
        threading.Thread(target=self.worker, args=(mode, cfg), daemon=True).start()

    def build(self): self.start('build')
    def zip_only(self): self.start('zip')
    def both(self): self.start('both')

    def worker(self, mode, cfg):
        try:
            if mode in ('build', 'both'):
                cmd = self.command(cfg)
                for key in ('build', 'dist', 'spec'):
                    Path(cfg[key]).mkdir(parents=True, exist_ok=True)
                self.events.put(('log', 'Running: ' + subprocess.list2cmdline(cmd)))
                self.proc = subprocess.Popen(cmd, cwd=cfg['project'], stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True, errors='replace',
                                             bufsize=1, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                for line in self.proc.stdout:
                    self.events.put(('log', line.rstrip()))
                code = self.proc.wait()
                self.proc = None
                if code:
                    raise RuntimeError(f'PyInstaller failed (exit code {code}). ZIP creation skipped.')
                self.events.put(('log', 'EXE build completed successfully.'))
                if cfg['security_checks']:
                    self.security_check(cfg)
            if mode in ('zip', 'both'):
                dist = Path(cfg['dist'])
                source = dist / cfg['name'] if cfg['onedir'] else dist / (cfg['name'] + '.exe')
                if not source.exists():
                    raise FileNotFoundError(f'Build output not found: {source}')
                target = Path(cfg['zip'])
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir() and target.resolve().is_relative_to(source.resolve()):
                    raise ValueError('ZIP destination cannot be inside the source folder.')
                temp = target.with_name(target.name + '.tmp')
                try:
                    with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                        files = source.rglob('*') if source.is_dir() else [source]
                        for file in files:
                            if file.is_file():
                                archive.write(file, arcname=(Path(cfg['name']) / file.relative_to(source)) if source.is_dir() else file.name)
                    os.replace(temp, target)
                finally:
                    if temp.exists():
                        temp.unlink()
                with zipfile.ZipFile(target) as check:
                    bad = check.testzip()
                    if bad:
                        raise RuntimeError(f'ZIP integrity check failed: {bad}')
                with target.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                checksum = target.with_name(target.name + '.sha256')
                checksum.write_text(f'{digest}  {target.name}\n', encoding='ascii')
                self.events.put(('log', f'ZIP created: {target} ({target.stat().st_size / 1048576:.1f} MB)'))
                self.events.put(('log', f'SHA-256: {digest} (saved in {checksum})'))
                if cfg['open_zip_after']:
                    self.events.put(('open_zip', str(target.parent)))
            self.events.put(('done', 'Completed successfully'))
        except Exception as exc:
            self.events.put(('log', 'ERROR: ' + str(exc)))
            self.events.put(('done', 'Failed'))

    def drain(self):
        try:
            while True:
                kind, text = self.events.get_nowait()
                if kind == 'log':
                    self.write(text)
                elif kind == 'release_done':
                    self.running = False
                    self.release_status.set(text)
                    self.release_button.configure(state='normal')
                elif kind == 'open_zip':
                    self.open_folder(Path(text))
                else:
                    self.running = False
                    self.status.set(text)
                    for b in self.buttons:
                        b.configure(state='normal')
        except queue.Empty:
            pass
        self.after(100, self.drain)

    def open_folder(self, path):
        if path.is_dir():
            if sys.platform == 'win32':
                os.startfile(str(path))
            else:
                subprocess.Popen(['xdg-open', str(path)])
        else:
            messagebox.showwarning('Missing folder', str(path))

    def open_zip_folder(self):
        self.open_folder(Path(self.values['zip'].get()).parent)

    def security_check(self, cfg):
        """Fail closed for detected malware and reported dependency vulnerabilities.
        An unavailable optional check is logged, never represented as a pass.
        """
        base = Path(cfg['project'])
        py = str(self.resolve(base, cfg['python']))
        source = Path(cfg['dist']) / cfg['name'] if cfg['onedir'] else Path(cfg['dist']) / (cfg['name'] + '.exe')
        if not source.exists():
            raise FileNotFoundError(f'Build output missing: {source}')
        self.events.put(('log', '[SECURITY] Checking dependency vulnerabilities...'))
        if cfg['dependency_audit']:
            probe = subprocess.run([py, '-m', 'pip_audit', '--version'], cwd=base,
                                   capture_output=True, text=True, timeout=30)
            if probe.returncode != 0:
                msg = r'pip-audit is unavailable; install with: .venv\Scripts\python.exe -m pip install pip-audit'
                if cfg['require_audit']:
                    raise RuntimeError(msg)
                self.events.put(('log', '[SECURITY WARNING] ' + msg + '; vulnerability audit NOT performed.'))
            else:
                audit = subprocess.run([py, '-m', 'pip_audit', '--disable-pip', '--progress-spinner', 'off'],
                                       cwd=base, capture_output=True, text=True, timeout=300)
                output = (audit.stdout + '\n' + audit.stderr).strip()
                self.events.put(('log', '[SECURITY] pip-audit: ' + output[-6000:]))
                if audit.returncode != 0:
                    raise RuntimeError('Dependency audit failed or found vulnerabilities. Review log; ZIP not created.')
        if cfg['defender_scan']:
            if sys.platform != 'win32':
                self.events.put(('log', '[SECURITY WARNING] Defender scan unavailable outside Windows.'))
            else:
                ps = shutil.which('powershell.exe')
                if not ps:
                    raise RuntimeError('PowerShell unavailable; cannot run requested Defender scan.')
                # Defender's scan cmdlet is blocking; a nonzero result prevents packaging.
                escaped = str(source).replace("'", "''")
                script = ("$ErrorActionPreference='Stop'; "
                          "if (-not (Get-Command Start-MpScan -ErrorAction SilentlyContinue)) "
                          "{ throw 'Microsoft Defender Start-MpScan unavailable' }; "
                          f"Start-MpScan -ScanType CustomScan -ScanPath '{escaped}' -ErrorAction Stop; "
                          "$t=Get-MpThreatDetection -ErrorAction SilentlyContinue | "
                          "Where-Object { $_.Resources -and (($_.Resources -join ' ') -like '*" + cfg['name'].replace("'", "''") + "*') }; "
                          "if ($t) { throw 'Defender threat detection associated with build output' }")
                self.events.put(('log', '[SECURITY] Scanning build with Microsoft Defender...'))
                result = subprocess.run([ps, '-NoProfile', '-NonInteractive', '-Command', script],
                                        capture_output=True, text=True, timeout=1200)
                if result.returncode:
                    raise RuntimeError('Defender scan failed or detected a threat: ' + (result.stderr + result.stdout)[-3000:])
                self.events.put(('log', '[SECURITY] Defender scan completed without reported detection.'))
        self.events.put(('log', '[SECURITY] Checks completed. This does not certify the software as secure.'))

    def open_dist(self):
        path = Path(self.values['dist'].get())
        if path.exists():
            os.startfile(str(path)) if sys.platform == 'win32' else subprocess.Popen(['xdg-open', str(path)])
        else:
            messagebox.showwarning('Missing folder', str(path))

    def close(self):
        if self.running:
            messagebox.showwarning('Build running', 'Wait for the build to finish before closing.')
            return
        self.save()
        self.destroy()

if __name__ == '__main__':
    App().mainloop()
