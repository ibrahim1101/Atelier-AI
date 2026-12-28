"""Runs approved manager actions in an isolated subprocess; no arbitrary shell."""
from __future__ import annotations
import json, os, shutil, subprocess, sys
from pathlib import Path
from . import core, engine_manager as em

def run(argv,cwd=None,env=None):
    print('> '+subprocess.list2cmdline([str(x) for x in argv]),flush=True)
    subprocess.run([str(x) for x in argv],cwd=cwd,env=env,check=True)

def download(p):
    hf=em._hub()
    cache=Path(p['cache_dir'])
    if cache.resolve()!=em.hub_cache().resolve(): raise ValueError('Model cache setting changed; prepare a new plan')
    cache.mkdir(parents=True,exist_ok=True)
    def is_cached_exact(f):
        cached=hf.try_to_load_from_cache(p['repo'],f['name'],revision=p['revision'],cache_dir=str(cache))
        return isinstance(cached,str) and Path(cached).is_file() and Path(cached).stat().st_size==f['bytes']
    need=sum(f['bytes'] for f in p['files'] if not is_cached_exact(f))
    if need and shutil.disk_usage(cache).free<need+max(512*1024**2,int(need*.15)):raise ValueError('Insufficient free disk')
    completed=[]
    for n,f in enumerate(p['files'],1):
        if not em._file_safe(f['name']):raise ValueError('Invalid repository filename')
        print(f'File {n}/{len(p["files"])}: {f["name"]} ({f["bytes"]:,} bytes)',flush=True)
        path=Path(hf.hf_hub_download(repo_id=p['repo'],filename=f['name'],revision=p['revision'],cache_dir=str(cache)))
        if path.stat().st_size!=f['bytes']:raise RuntimeError('Downloaded size differs from approved plan')
        completed.append(str(path))
    print('Verified file sizes; cached files: '+json.dumps(completed),flush=True)

def setup(p):
    key,action=p['key'],p['action'];em.validate_action(key,action)
    if action=='install_tool':
        winget=Path(os.environ.get('LOCALAPPDATA','')) / 'Microsoft' / 'WindowsApps' / 'winget.exe'
        if os.name!='nt' or not winget.is_absolute() or not winget.is_file():
            raise RuntimeError('Windows App Installer (winget) is required.')
        return run([winget,'install','--id',em.PACKAGES[key],'--exact','--source','winget','--silent','--disable-interactivity'])
    if key=='ace':
        exe=em.ace_executable()
        args={'version':['--version'],'download_plan':['download','--dry-run','--json'],'native_setup':['setup'],'native_download':['download'],'service_stop':['service','stop']}[action]
        return run([exe,*args],exe.parent)
    if action=='probe':
        base,py=em.engine_path(key)
        if not py.is_file():raise ValueError('Engine Python does not exist')
        script=core.ROOT/'tools'/'probe_runtime.py'
        return run([py,script,key],base if base.is_dir() else None)
    base=em.roots()[1]/key
    base.mkdir(parents=True,exist_ok=True)
    marker=base/'studio-managed.json'
    if marker.exists():
        if json.loads(marker.read_text())!={'engine':key,'owner':'Atelier AI'}:raise ValueError('Foreign engine directory; refusing to modify')
    else:
        if any(base.iterdir()):raise ValueError('Existing unmanaged engine folder; use existing path configuration instead')
        marker.write_text(json.dumps({'engine':key,'owner':'Atelier AI'}),encoding='utf8')
    repo=base/'repo'
    if action=='clone' or key=='kimodo':
        if not repo.exists():
            if not shutil.which('git'):raise RuntimeError('Git is not installed')
            run(['git','clone','--depth','1',em.SOURCES[key],repo],base)
        elif not (repo/'.git').is_dir():raise RuntimeError('Incomplete clone; move the partial repo yourself and retry')
        if action=='clone':
            core.save_settings({key+'_dir':str(repo)});return
    py=base/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not py.is_file():
        launcher=[sys.executable]
        if getattr(sys,'frozen',False):
            if shutil.which('py'):
                launcher=[shutil.which('py'),'-3.11']
            elif shutil.which('python'):
                launcher=[shutil.which('python')]
            else:
                raise RuntimeError('Install Python 3.11 with venv to set up this optional engine.')
        run([*launcher,'-m','venv',base/'.venv'])
    if not py.is_file():raise RuntimeError('Virtual environment did not initialize')
    # All commands target only this managed venv. No global or Unreal package changes.
    run([py,'-m','pip','install','--upgrade','pip'])
    if key=='kimodo':
        run([py,'-m','pip','install','torch==2.7.1','torchvision==0.22.1','torchaudio==2.7.1','--index-url','https://download.pytorch.org/whl/cu128'])
        run([py,'-m','pip','install','-e',repo])
        run([py,'-c','import torch; v=torch.version.cuda; assert v and float(v)>=12.8, f"Expected CUDA>=12.8 for RTX 5080 Blackwell, got {v}"; print("Verified torch", torch.__version__, "CUDA", v)'])
    elif key=='whisper':
        run([py,'-m','pip','install','faster-whisper==1.2.1'])
    elif key in {'kokoro','demucs'}:
        # CPU first for stable isolation and minimal impact on animation/video VRAM.
        run([py,'-m','pip','install','torch==2.7.1','torchaudio==2.7.1','--index-url','https://download.pytorch.org/whl/cpu'])
        packages={'kokoro':['kokoro==0.9.4','soundfile'],'demucs':['demucs==4.0.1','soundfile']}[key]
        run([py,'-m','pip','install',*packages])
    run([py,'-m','pip','check'])
    folder=repo if key=='kimodo' else base
    run([py,core.ROOT/'tools'/'probe_runtime.py',key],folder)
    core.save_settings({key+'_dir':str(folder),key+'_python':str(py)})

if __name__=='__main__':
    payload=json.loads(Path(sys.argv[2]).read_text(encoding='utf8'))
    if sys.argv[1]=='download':download(payload)
    elif sys.argv[1]=='setup':setup(payload)
    else:raise ValueError('Unknown worker command')
