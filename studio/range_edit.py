"""Nondestructive edits of a selected interval of an existing library asset."""
import math
from pathlib import Path
from . import core


def command(p, out):
    asset=core.find_asset(p['asset_id'])
    if not asset:
        raise ValueError('Source unavailable')
    path=Path(asset['stored_path'])
    video=path.suffix.lower() in {'.mp4','.mov','.webm','.mkv','.m4v'}
    if not path.is_file() or (not video and path.suffix.lower() not in {'.wav','.mp3','.flac','.ogg','.m4a','.aac'}):
        raise ValueError('Select a video or audio file.')
    start,end=float(p['start']),float(p['end'])
    if not 0 <= start < end <= 86400 or not math.isfinite(end):
        raise ValueError('Choose a valid time interval.')
    args=['ffmpeg','-nostdin','-loglevel','error','-y','-protocol_whitelist','file,pipe','-i',str(path)]
    effect=p['effect']
    enable=f"enable='between(t,{start},{end})'"
    if effect=='extract':
        args+=['-ss',str(start),'-t',str(end-start)]
    elif effect in ('mute','quieter','louder'):
        gain={'mute':0,'quieter':.5,'louder':1.4}[effect]
        args+=['-map','0:a:0','-af',f'volume={gain}:{enable}']
        if video:
            args+=['-map','0:v:0']
    elif effect=='blur' and video:
        x,y,w,h=[float(k) for k in p['box']]
        if not (0<=x<x+w<=1.001 and 0<=y<y+h<=1.001 and min(w,h)>=.03):
            raise ValueError('Draw a larger rectangle on the video.')
        args+=['-filter_complex',
               f"[0:v]split[base][part];[part]crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},gblur=sigma=18[blur];"
               f"[base][blur]overlay=main_w*{x}:main_h*{y}:{enable}[v]",'-map','[v]','-map','0:a?']
    else:
        raise ValueError('Unsupported edit.')
    if video:
        return args+['-c:v','libx264','-crf','16','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(out/'edit.mp4')]
    return args+['-vn','-c:a','pcm_s24le',str(out/'edit.wav')]
