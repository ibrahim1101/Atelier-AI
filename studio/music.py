"""Non-destructive local audio editing using FFmpeg."""
import math, shutil, subprocess, uuid
from pathlib import Path
from . import core
AUDIO={'.wav','.mp3','.flac','.ogg','.m4a'}
def edit(asset_id, start=0, duration=30, gain=0, fade_in=0, fade_out=0, format='wav'):
    a=core.find_asset(asset_id)
    if not a or Path(a['stored_path']).suffix.lower() not in AUDIO: raise ValueError('Select an audio asset')
    if not Path(a['stored_path']).is_file(): raise ValueError('Source audio file is missing on disk')
    vals=[start,duration,gain,fade_in,fade_out]
    if not all(math.isfinite(v) for v in vals) or not (0<=start<=86400 and 0<duration<=3600 and -60<=gain<=12 and 0<=fade_in<=duration and 0<=fade_out<=duration): raise ValueError('Invalid edit range')
    if format not in {'wav','mp3','flac','ogg'}: raise ValueError('Unsupported format')
    ff=shutil.which('ffmpeg'); probe=shutil.which('ffprobe')
    if not ff or not probe: raise ValueError('Install FFmpeg and FFprobe on PATH')
    no_win=getattr(subprocess,'CREATE_NO_WINDOW',0)
    length=float(subprocess.check_output([probe,'-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',a['stored_path']],timeout=20,creationflags=no_win))
    if start+duration>length+0.02: raise ValueError(f'Edit exceeds source duration ({length:.2f}s)')
    dst=core.DATA/'staging'/f'{uuid.uuid4()}.{format}'
    filters=[f'volume={gain}dB']
    if fade_in: filters.append(f'afade=t=in:st=0:d={fade_in}')
    if fade_out: filters.append(f'afade=t=out:st={duration-fade_out}:d={fade_out}')
    try:
        subprocess.run([ff,'-nostdin','-v','error','-ss',str(start),'-i',a['stored_path'],'-t',str(duration),'-vn','-af',','.join(filters),str(dst)],check=True,timeout=300,capture_output=True,creationflags=no_win)
        result,_=core.register(str(dst),Path(a['name']).stem+' - edit.'+format,'music',a['license'],source='ffmpeg-edit',metadata={'parent_asset':asset_id,'start':start,'duration':duration,'gain':gain,'fade_in':fade_in,'fade_out':fade_out})
        return result
    finally: dst.unlink(missing_ok=True)
