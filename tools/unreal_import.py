"""Run from Unreal Editor Python console or script menu only after reviewing manifest.
No overwrites. Requires Editor Scripting and Python Editor Script plugins.
AssetTools import supports formats recognized by the target Unreal install.
"""
import json
from pathlib import Path
import unreal

HERE=Path(__file__).resolve().parent
manifest=json.loads((HERE/'manifest.json').read_text(encoding='utf8'))
tools=unreal.AssetToolsHelpers.get_asset_tools()
registry=unreal.EditorAssetLibrary
for item in manifest['assets']:
    filename=str(HERE/item['filename'])
    if Path(filename).suffix.lower() in {'.npz','.bvh'}:
        unreal.log_warning('Export motion via Blender in Studio and stage the resulting FBX instead.')
        continue
    destination=manifest['destination'].rstrip('/')
    safe_stem=Path(filename).stem.replace('-','_').replace('.','_')
    path=f'{destination}/{safe_stem}'
    if registry.does_asset_exist(path):
        unreal.log_warning(f'Atelier AI: skipping existing asset {path}')
        continue
    task=unreal.AssetImportTask()
    task.set_editor_property('filename',filename)
    task.set_editor_property('destination_path',destination)
    task.set_editor_property('destination_name',safe_stem)
    task.set_editor_property('automated',Path(filename).suffix.lower()!='.fbx')
    task.set_editor_property('replace_existing',False)
    task.set_editor_property('save',False)
    tools.import_asset_tasks([task])
    paths=task.get_editor_property('imported_object_paths')
    if paths:
        unreal.log(f'Studio imported {filename} into {paths}')
    else:
        unreal.log_warning(f'No assets imported from {filename}. Check skeleton selection and the import log.')
unreal.log('Atelier AI: imports are unsaved. Inspect assets before saving.')
