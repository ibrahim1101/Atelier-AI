"""Offline local audio inference; invoked only using configured isolated Python."""
import json, sys, wave
from pathlib import Path
p=json.loads(Path(sys.argv[2]).read_text(encoding='utf8'));out=Path(p['output'])
if sys.argv[1]=='whisper':
    from faster_whisper import WhisperModel
    device=p.get('device','cpu')
    compute='float16' if device=='cuda' else 'int8'
    m=WhisperModel(p['model'],device=device,compute_type=compute,local_files_only=True)
    segments,info=m.transcribe(p['input'],language=p.get('language') or None,beam_size=5)
    def stamp(t):
        t=round(t*1000);return f'{t//3600000:02d}:{t//60000%60:02d}:{t//1000%60:02d},{t%1000:03d}'
    lines=[]
    for i,s in enumerate(segments,1):
        lines.append(f'{i}\n{stamp(s.start)} --> {stamp(s.end)}\n{s.text.strip()}\n');print(s.text,flush=True)
    if not lines:raise RuntimeError('No speech segments detected')
    out.write_text('\n'.join(lines),encoding='utf8')
elif sys.argv[1]=='kokoro':
    from kokoro import KModel,KPipeline
    import numpy as np
    m=Path(p['model']);model=KModel(config=str(m/'config.json'),model=str(m/'kokoro-v1_0.pth')).to('cpu').eval()
    pipeline=KPipeline(lang_code='a',model=model,device='cpu')
    chunks=[]
    for _,_,audio in pipeline(p['text'],voice=str(m/'voices'/'af_heart.pt'),speed=p['speed']):
        chunks.append(audio.detach().cpu().numpy() if hasattr(audio,'detach') else np.asarray(audio));print('Generated segment',flush=True)
    if not chunks:raise RuntimeError('No audio generated')
    data=(np.clip(np.concatenate(chunks),-1,1)*32767).astype('<i2')
    with wave.open(str(out),'wb') as w:
        w.setparams((1,2,24000,0,'NONE','not compressed'));w.writeframes(data.tobytes())
else:raise ValueError('Unknown audio backend')
