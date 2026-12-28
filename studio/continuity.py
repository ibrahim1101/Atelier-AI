"""Opt-in H3 takes. Keep sidecars on the ComfyUI host for later refinement."""
import copy
import json
import math
import re
import subprocess
from pathlib import Path
from . import core, comfyui
from .character_bridge import snap_minimax_h3_frames as snap


def node(kind, **inputs):
    return {'class_type': kind, 'inputs': inputs}


def plan(seconds, mode):
    if not 1 <= seconds <= 120 or mode not in ('preview', 'bridge', 'motion'):
        raise ValueError('H3 duration must be between 1 and 120 seconds.')
    total = round(seconds * 24)
    if mode == 'preview' and seconds <= 40:
        return [(0, snap(total), [])]
    if mode == 'bridge' and seconds >= 15:
        # Anchor + Bridge: odd anchors share identical duration & seed so initial noise aligns
        # and backgrounds do not shift; frame counts stay strictly matched to requested duration.
        count = max(3, round((seconds / 6 - 1) / 2) * 2 + 1)
        anchor = snap(math.ceil(total / count))
        gap = math.ceil((total - anchor * (count//2+1)) / (count//2))
        bridge_len = snap(max(45, gap) + 78)
        return ([(i, anchor, []) for i in range(0, count, 2)] +
                [(i, bridge_len, [i-1, i+1]) for i in range(1, count, 2)])
    count = math.ceil(seconds / 7)
    sizes = []
    left = total
    for i in range(count):
        pad = 39 if i else 0
        length = snap(math.ceil(left / (count-i)) + pad)
        sizes.append((i, length, [i-1] if i else []))
        left -= length - pad
    return sizes


def take(base, folder, index, length, sources, low, retry=0):
    g = copy.deepcopy(base)
    g.pop('15', None)
    g.pop('16', None)
    target = g['7']['inputs']
    target['length'] = length
    # Anchors share the exact same seed (retry only bumps explicit repairs) to align initial noise
    if sources or retry:
        g['8']['inputs']['noise_seed'] += retry
    if index and not sources:
        target['prompt'] += ' Same subject, camera axis, direction of movement and lighting. Preserve the established shot.'
    if low:
        target.update(width=608, height=352)
        g.pop('5', None)
        g['9']['inputs']['model'] = g['11']['inputs']['model'] = ['1', 0]
        g['11']['inputs']['steps'] = 8
    save = dict(samples=['12',0], images=['13',0], audio=['14',0], base_folder=folder,
                filename_prefix=f'take_{index:02d}', crf=16, save_conditioning=True, conditioning=['7',0])
    if sources:
        target.pop('first_frame', None)
        g.pop('6', None)
        if len(sources) == 2:
            # Keep bridge prompt minimal so H3 blends motion smoothly instead of hard-cutting
            target['prompt'] = 'One continuous uninterrupted shot with no cuts. Smoothly continue movement, camera position, subject identity and lighting into the next moment.'
        else:
            target['prompt'] += ' Continue the existing motion and camera trajectory in one uninterrupted shot.'
        for j, clip in enumerate(sources):
            load, pin = str(20+j*2), str(21+j*2)
            g[load] = node('H3LoadMCtx', clip=clip, create_pins='none', pin_window='39')
            g[pin] = node('H3MCtxPinSpec', mctx=[load,0], window='39',
                          take_from='head' if j else 'tail', take_from_frame=0,
                          place='after' if j else 'before', place_at_frame=0, audio_window=0,
                          mode='masked', mask_ramp_frames=0, mask_ramp_edge=0., mask_hold=0.)
            if j:
                g[pin]['inputs']['pin_specs'] = ['21',0]
        g['24'] = node('H3MCtxApplyPins', conditioning=['7',0], latent=['7',1],
                       video_vae=['3',0], audio_vae=['4',0], pin_specs=[pin,0],
                       snap_window_down_to_available=False, freeze_audio=False)
        g['9']['inputs']['conditioning'] = ['24',0]
        g['12']['inputs']['latent_image'] = ['24',1]
        save.update(pins=['24',2], conditioning=['24',0])
    g['30'] = node('H3TrimAndSaveVideoWithMCtx' if sources else 'H3SaveVideoWithMCtx', **save)
    g['31'] = node('H3ResultPreview', path=['30',0])
    return g


def refine(base, clips, folder, width, refine_amount=0.35):
    if width not in (1280,1920):
        raise ValueError('Choose 720p or 1080p.')
    denoise = max(0.15, min(0.65, float(refine_amount)))
    g = {k:copy.deepcopy(base[k]) for k in ('1','3','4','8','10')}
    g['20'] = node('H3JointLatent', sequence='\n'.join(clips))
    g['21'] = node('H3JointConditioning', layout=['20',1])
    g['22'] = node('LTXVSeparateAVLatent', av_latent=['20',0])
    g['23'] = node('MinimaxH3LatentUpscaler3D', latent=['22',0],
                   model_name='minimax_h3_latent_upscaler_3d_v1_bf16.safetensors',
                   mode='target dimensions', align=32, enable_temporal_chunking=True,
                   force_unload=True, device='cuda', precision='bf16',
                   **{'mode.width':width, 'mode.height':736 if width==1280 else 1088})
    g['24'] = node('LTXVConcatAVLatent', video_latent=['23',0], audio_latent=['22',1])
    g['25'] = node('H3JointAudioMask', latent=['24',0], audio_denoise=0.)
    g['26'] = node('H3ContextWindows', model=['1',0], window_seconds=5.0, overlap_seconds=1.3)
    g['27'] = node('BasicGuider', model=['26',0], conditioning=['21',0])
    g['28'] = node('BasicScheduler', model=['26',0], scheduler='simple', steps=8, denoise=denoise)
    g['29'] = node('SamplerCustomAdvanced', noise=['8',0], sampler=['10',0],
                   guider=['27',0], sigmas=['28',0], latent_image=['25',0])
    g['30'] = node('H3JointRender', samples=['29',0], vae=['3',0], audio_vae=['4',0],
                   base_folder=folder, filename_prefix='refined', crf=16, window_seconds=3.,
                   conditioning=['21',0], source_audio=['20',0], layout=['20',1])
    g['31'] = node('H3ResultPreview', path=['30',0])
    return g


def previous(jid):
    if not re.fullmatch(r'[a-f0-9-]{36}',jid):
        raise ValueError('Invalid video job.')
    job = core.job(jid)
    if not job or job['engine']!='comfyui':
        raise ValueError('Video job unavailable.')
    payload = json.loads(job['payload'])
    if not payload.get('h3_mode'):
        raise ValueError('No H3 timeline saved for this job.')
    return payload, json.loads((core.DATA/'jobs'/jid/'timeline.json').read_text('utf8'))


def render(payload, dest, cancel, log):
    mode = payload['h3_mode']
    seconds = float(payload['h3_seconds'])
    steps = plan(seconds,mode)
    check = 'MinimaxH3LatentUpscaler3D' if payload.get('refine_width') else 'H3ResultPreview'
    if not comfyui._request_json('/object_info/'+check,timeout=20).get(check):
        raise ValueError('H3 extension missing. Restart ComfyUI from Studio or select Classic.')
    folder = 'StudioH3/' + dest.name
    width = payload.get('refine_width')
    state = {'takes':{}, 'mode':mode, 'seconds':seconds}
    if payload.get('from_timeline'):
        _, state = previous(payload['from_timeline'])
    takes = state['takes']
    repair = payload.get('repair')
    if repair is not None:
        if repair not in range(len(steps)):
            raise ValueError('Invalid section.')
        stale = {repair}
        for i,_,deps in steps:
            if stale.intersection(deps):
                stale.add(i)
        for i in stale:
            takes.pop(str(i),None)
    indexfile = dest/'timeline.json'
    if not width:
        indexfile.write_text(json.dumps(state),encoding='utf8')
    def run(graph, key):
        if cancel():
            raise InterruptedError('Cancelled')
        part = dest/('part_'+key)
        part.mkdir(exist_ok=True)
        sub = {'workflow':graph,'params':{},'_progress_parent':dest.name}
        if '6' in graph and payload.get('asset_id'):
            sub['asset_id']=payload['asset_id']
        outputs = comfyui.execute_job(sub,part,cancel,log,timeout=14400)
        rel = (part/'h3.txt').read_text('utf8')
        return {'clip':rel,'file':str(outputs[0])}

    if not width:
        for i,length,deps in steps:
            if str(i) in takes:
                continue
            log(f'H3 section {i+1}/{len(steps)}, {length} frames, {len(deps)} motion guides')
            graph = take(payload['workflow'],folder,i,length,[takes[str(k)]['clip'] for k in deps],
                         mode=='preview', payload.get('variation',0) if i==repair else 0)
            takes[str(i)] = run(graph,str(i))
            indexfile.write_text(json.dumps(state),encoding='utf8')
    ordered = [takes[str(i)] for i in range(len(steps))]
    if width:
        log('Refining saved H3 latents with overlapping windows')
        ordered = [run(refine(payload['workflow'],[t['clip'] for t in ordered],folder,width,payload.get('refine_amount', 0.35)),'refine')]
    if cancel():
        raise InterruptedError('Cancelled')
    listing = dest/'sections.txt'
    listing.write_text(''.join("file '"+Path(t['file']).as_posix().replace("'", "'\\''")+"'\n" for t in ordered),encoding='utf8')
    out = dest/'generated'/'continuous.mp4'
    out.parent.mkdir(exist_ok=True)
    vf = 'fps=24' + (f',crop={width}:{width*9//16}' if width else '')
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-y','-safe','0','-f','concat','-i',str(listing),
                    '-vf',vf,'-t',str(seconds),'-c:v','libx264','-crf','16','-c:a','aac','-movflags','+faststart',str(out)],
                   check=True,timeout=600, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of',
        'default=nw=1:nk=1',str(out)],timeout=30,creationflags=flags))
    if abs(duration-seconds) > .2:
        raise ValueError(f'Unexpected duration {duration:.2f}s. Check section timing before resuming.')
    if cancel():
        raise InterruptedError()
    scan=subprocess.run(['ffmpeg','-nostdin','-hide_banner','-i',str(out),'-an','-vf',
        "scale=256:-2,freezedetect=n=-50dB:d=1.0,select='gt(scene,0.38)',showinfo",'-f','null','-'],capture_output=True,timeout=180,creationflags=flags)
    cuts=re.findall(r'pts_time:([0-9.]+)',scan.stderr.decode('utf8','replace'))
    log('Possible hard cuts (seconds): '+(', '.join(cuts[:20]) or 'none detected') if not scan.returncode else 'Scene scan unavailable')
    for line in scan.stderr.decode('utf8','replace').splitlines():
        if 'freeze_start:' in line:
            log('Possible freeze at '+line.split('freeze_start:')[-1].strip()+'s')
    return [out]
