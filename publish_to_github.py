"""Publish DXFtoQET project to its existing GitHub repository.
Run from the project root using: python publish_to_github.py
Requires Git installed and authenticated. Never force-pushes.
"""
from pathlib import Path
import subprocess, sys

REMOTE='https://github.com/rdsivd/DXFtoQET-2026-27.git'
ROOT=Path(__file__).resolve().parent

def git(*args, check=True):
    result=subprocess.run(['git',*args],cwd=ROOT,text=True,capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{result.stderr or result.stdout}")
    return result.stdout.strip()

def main():
    if not (ROOT/'run.py').is_file() or not (ROOT/'dxfqet').is_dir():
        raise RuntimeError('Place this script beside run.py and the dxfqet folder.')
    if not (ROOT/'.git').exists():
        print('This folder is not a Git repository. Initializing locally.')
        git('init')
    remotes=git('remote').splitlines()
    if 'origin' not in remotes:
        git('remote','add','origin',REMOTE)
    elif git('remote','get-url','origin').rstrip('/') != REMOTE:
        raise RuntimeError('Existing origin differs from expected repository. No changes made.')
    ignore=ROOT/'.gitignore'
    required=['.venv/','venv/','__pycache__/','*.py[cod]','.env','.env.*','!.env.example','archief/','*.backup*','*.log','dist/','build/','.idea/','.vscode/','*.zip','*.qet','*.dxf','*.elmt']
    current=ignore.read_text(encoding='utf-8') if ignore.exists() else ''
    missing=[line for line in required if line not in current.splitlines()]
    if missing:
        ignore.write_text(current.rstrip()+'\n\n# Local/generated files (Copilot publish script)\n'+'\n'.join(missing)+'\n',encoding='utf-8')
    print('\nRepository:',REMOTE)
    print('Branch:',git('branch','--show-current') or '(unborn)')
    print('Ignored local backups, virtual environments, secrets and generated drawings.')
    print('\nWorking tree:\n',git('status','--short','--untracked-files=normal'))
    answer=input('\nStage project source files and review staged names? [y/N]: ').strip().lower()
    if answer!='y':print('Cancelled.');return
    git('add','-A')
    files=git('diff','--cached','--name-only').splitlines()
    if not files:print('Nothing to publish.');return
    print('\nFiles staged for publication:\n'+'\n'.join(files))
    if any(x.lower().endswith(('.pem','.key','.pfx','.p12','.env')) for x in files):
        raise RuntimeError('Possible secret file staged. Aborting before commit.')
    if input('\nCommit these files? [y/N]: ').strip().lower()!='y':
        git('reset');print('Cancelled; staging cleared.');return
    msg=input('Commit message [Update DXFtoQET project]: ').strip() or 'Update DXFtoQET project'
    git('commit','-m',msg)
    branch=git('branch','--show-current')
    if not branch:raise RuntimeError('No current branch after commit.')
    print('Fetching remote branch information...')
    git('fetch','origin')
    remote_exists=subprocess.run(['git','show-ref','--verify','--quiet',f'refs/remotes/origin/{branch}'],cwd=ROOT).returncode==0
    if remote_exists:
        behind=int(git('rev-list','--count',f'HEAD..origin/{branch}'))
        if behind:
            raise RuntimeError(f'Remote has {behind} commits not in local history. Reconcile manually; no push attempted.')
    tracked=git('ls-files').splitlines()
    risky=[x for x in tracked if x.startswith(('archief/','.venv/','venv/')) or x.endswith(('.dxf','.qet','.elmt','.zip'))]
    if risky:
        raise RuntimeError('Previously tracked local/generated files need review before pushing: '+', '.join(risky[:15]))
    if input(f'Push branch {branch} to GitHub? [y/N]: ').strip().lower()!='y':
        print('Committed locally only.');return
    git('push','-u','origin',branch)
    print('Published successfully:',REMOTE,'branch',branch)

if __name__=='__main__':
    try:main()
    except (RuntimeError,FileNotFoundError) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
