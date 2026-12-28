"""Bounded local chat inputs. Never run an attachment as a program."""
import base64
import json
import subprocess
from pathlib import Path

from . import core, documents

IMAGE = {'.png','.jpg','.jpeg','.webp','.gif','.bmp'}
MEDIA = {'.mp4','.mov','.webm','.avi','.mkv','.wav','.mp3','.m4a','.flac','.aac','.ogg','.opus','.wma','.m4v'}
DOCS = {'.pdf','.docx','.pptx','.xlsx','.xls'}
TEXT = set('.txt .md .csv .tsv .html .htm .xml .json .jsonl .yaml .yml .toml .ini .log .srt .vtt .py .js .ts .tsx .jsx .cpp .h .cs .java .rs .css .sql .sh .ps1 .bat .svg .lua .kt .go .rtf'.split())


def resolve(ids):
    result = []
    for aid in dict.fromkeys(ids):
        asset = core.find_asset(aid)
        if not asset or not Path(asset['stored_path']).is_file():
            raise ValueError('An attachment is no longer available. Remove it and try again.')
        result.append(asset)
    return result


def suffix(asset):
    return Path(asset['stored_path']).suffix.lower()


def context(files):
    parts, images, notes = [], [], []
    limit = 16000 // max(len(files), 1)
    for a in files:
        path = Path(a['stored_path'])
        ext = suffix(a)
        name = a['name']
        if ext in IMAGE:
            if len(images) >= 4 or path.stat().st_size > 12 * 1024**2:
                raise ValueError('Vision supports up to four images of 12 MB each.')
            images.append(base64.b64encode(path.read_bytes()).decode('ascii'))
            continue
        if ext in DOCS:
            if path.stat().st_size > 64 * 1024**2:
                raise ValueError('Document is stored. For text extraction use a file below 64 MB.')
            text = documents.extract_document(str(path), save_to_memory=False, max_chars=limit+1)['markdown']
            if not text.strip():
                raise ValueError(f'No readable text in {name}. Scanned pages may need OCR.')
        elif ext in TEXT:
            with path.open(encoding='utf-8-sig', errors='replace') as handle:
                text = handle.read(limit+1)
        elif ext in MEDIA:
            probe = subprocess.run(['ffprobe','-v','error','-protocol_whitelist','file,pipe',
                '-show_entries','stream=codec_name,codec_type,width,height,sample_rate,channels:format=duration,size',
                '-of','json',str(path)],capture_output=True,timeout=15,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if probe.returncode:
                raise ValueError(f'Cannot read media information from {name}.')
            text = 'Technical metadata only. No footage or sound was analyzed.\n'+probe.stdout.decode()
            notes.append('Media metadata only')
        else:
            notes.append(f'{name}: stored only')
            continue
        if len(text) > limit:
            notes.append(f'{name}: first {limit} characters')
        parts.append(json.dumps({'filename': name, 'content': text[:limit]}, ensure_ascii=False))
    return parts, images, notes
