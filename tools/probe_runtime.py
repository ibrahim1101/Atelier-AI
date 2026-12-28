"""Tests actual imports, Windows helper binaries, and (when available) a small CUDA tensor operation."""
import importlib, json, shutil, sys
key=sys.argv[1]
module={'kimodo':'kimodo','flowhmr':'torch','gemx':'torch','whisper':'faster_whisper','kokoro':'kokoro','demucs':'demucs'}[key]
m=importlib.import_module(module)
print(json.dumps({'python':sys.version,'module':module,'location':getattr(m,'__file__',None)},indent=2),flush=True)
if key=='kokoro' and not shutil.which('espeak-ng'):
    print('WARNING: espeak-ng not found on PATH; Kokoro English G2P/phonemizer on Windows may require installing eSpeak NG.',flush=True)
if key=='demucs' and not shutil.which('ffmpeg'):
    print('WARNING: ffmpeg not found on PATH; Demucs MP3/codec loading may fail without FFmpeg.',flush=True)
try:import torch
except ImportError:
    print('No PyTorch runtime (normal for Faster Whisper CPU). Import passed. Not an inference test.');sys.exit(0)
print('torch:',torch.__version__,'CUDA build:',torch.version.cuda,flush=True)
if torch.cuda.is_available():
    cap=torch.cuda.get_device_capability(0)
    print('device:',torch.cuda.get_device_name(0),'capability:',cap,'architectures:',torch.cuda.get_arch_list(),flush=True)
    if cap[0]>=12 and torch.version.cuda and float(torch.version.cuda)<12.8:
        print(f'WARNING: Blackwell SM {cap[0]}.{cap[1]} GPU detected with CUDA {torch.version.cuda}; cu128+ is recommended.',flush=True)
    x=torch.arange(128,device='cuda');assert int(x.sum().cpu())==8128
    print('CUDA tensor kernel PASS',flush=True)
elif key in {'kimodo','flowhmr','gemx'}:
    raise RuntimeError('Required CUDA runtime not available')
print('Import probe passed. Model inference still unverified.',flush=True)
