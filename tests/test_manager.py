"""Offline integration tests. No fake artifacts are exposed in Studio."""
import json, os, shutil, sys, tempfile, time, unittest, wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from studio import core, api, engine_manager as em

class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.old=core.DATA;core.DATA=self.root/'data';core.init()
        self.client=TestClient(api.app)
    def tearDown(self):
        if core.runner.thread:core.runner.thread.join(timeout=10)
        core.DATA=self.old;self.temp.cleanup()
    def wait(self,jid):
        for _ in range(200):
            j=core.job(jid)
            if j['status'] in {'completed','failed','cancelled'}:return j
            time.sleep(.05)
        self.fail('Job did not finish')
    def fake_hub(self):
        return SimpleNamespace(HfApi=lambda:SimpleNamespace(model_info=lambda *a,**kw:SimpleNamespace(sha='a'*40,card_data=SimpleNamespace(license='mit'),gated=False,siblings=[SimpleNamespace(rfilename='config.json',size=1024),SimpleNamespace(rfilename='model.bin',size=2048),SimpleNamespace(rfilename='../bad',size=5),SimpleNamespace(rfilename='unknown.bin',size=None)])),try_to_load_from_cache=lambda *a,**kw:None)
    def test_inventory_detects_files_not_directories(self):
        models=self.root/'models';models.mkdir();(models/'empty').mkdir();(models/'model.gguf').write_bytes(b'a'*10)
        core.save_settings({'model_dir':str(models)})
        result=self.client.get('/api/manager/inventory').json()
        self.assertEqual(result['weight_count'],1)
        self.assertEqual(result['weight_bytes'],10)
    def test_download_plan_pin_sizes_consent(self):
        with patch.object(em,'_hub',return_value=self.fake_hub()):
            r=self.client.post('/api/manager/download/plan',json={'key':'whisper','files':['config.json','model.bin']})
            self.assertEqual(r.status_code,200,r.text)
            p=r.json();self.assertEqual(p['download_bytes'],3072);self.assertEqual(p['revision'],'a'*40)
            self.assertEqual(self.client.post('/api/manager/download/start',json={'token':p['token']}).status_code,400)
            self.assertEqual(em.accept_plan(p['token'])['repo'],'Systran/faster-whisper-small')
            with self.assertRaises(ValueError):em.accept_plan(p['token'])
            self.assertEqual(self.client.post('/api/manager/download/plan',json={'key':'whisper','files':['../bad']}).status_code,400)
            self.assertEqual(self.client.post('/api/manager/download/plan',json={'key':'whisper','files':['unknown.bin']}).status_code,400)
    def test_manager_cannot_be_bypassed(self):
        self.assertEqual(self.client.post('/api/jobs',json={'engine':'model_download','payload':{}}).status_code,400)
        self.assertEqual(self.client.post('/api/manager/action',json={'key':'kimodo','action':'setup'}).status_code,400)
        self.assertEqual(self.client.post('/api/manager/action',json={'key':'ltx','action':'setup','confirmed':True}).status_code,400)
    def test_origin_guard(self):
        self.assertEqual(self.client.get('/api/manager',headers={'Origin':'https://evil.example'}).status_code,403)
    def test_ace_command(self):
        exe=self.root/'ACE Music'/'acemusic.exe';exe.parent.mkdir();exe.touch();core.save_settings({'ace_exe':str(exe)})
        j={'id':'ace-test','engine':'ace','payload':json.dumps({'prompt':'original instrumental','lyrics':'original words','duration':30,'seed':42})}
        args,cwd,env=core.runner.command(j)
        self.assertEqual(os.path.normcase(args[0]), os.path.normcase(str(exe)))
        self.assertEqual(args[1:3], ['run', 'original instrumental'])
        self.assertIn('--lyrics-file',args);self.assertTrue(args[args.index('-o')+1].endswith('track.wav'))
    def test_kimodo_positional_prompt(self):
        repo=self.root/'kimodo';repo.mkdir();py=repo/'python.exe';py.touch()
        cli=repo/('kimodo_gen.exe' if os.name=='nt' else 'kimodo_gen');cli.touch()
        core.save_settings({'kimodo_dir':str(repo),'kimodo_python':str(py)})
        args,cwd,env=core.runner.command({'id':'kimodo-test','engine':'kimodo','payload':json.dumps({'prompt':'walk','duration':3,'variations':2})})
        self.assertEqual(args[1],'walk');self.assertNotIn('--prompt',args);self.assertEqual(env['TEXT_ENCODER_DEVICE'],'cpu')
        self.assertEqual(env['HF_HUB_OFFLINE'],'1')
    def test_missing_output_fails(self):
        with self.assertRaises(RuntimeError):core.runner.collect({'id':'no-output','engine':'ace','payload':'{}'},self.root)
    def test_generated_asset_registration(self):
        dest=self.root/'job';out=dest/'generated';out.mkdir(parents=True)
        p=out/'track.wav'
        with wave.open(str(p),'wb') as f:f.setparams((1,2,8000,0,'NONE',''));f.writeframes(b'\0\0'*8000)
        ids=core.runner.collect({'id':'music-test','engine':'ace','payload':'{"prompt":"test fixture"}'},dest)
        asset=core.find_asset(ids[0]);self.assertEqual(asset['kind'],'music');self.assertEqual(asset['commercial_status'],'unknown')
        self.assertEqual(json.loads(asset['metadata'])['job_id'],'music-test')
    def test_silent_process_cancellation(self):
        with patch.object(core.runner,'command',return_value=([sys.executable,'-c','import time; time.sleep(30)'],str(self.root),os.environ.copy())):
            j=core.runner.enqueue('external',{'args':['ignored']})
            for _ in range(100):
                if core.runner.process:break
                time.sleep(.03)
            core.runner.cancel(j['id'])
            self.assertEqual(self.wait(j['id'])['status'],'cancelled')
    def test_queue_exec_and_logs(self):
        with patch.object(core.runner,'command',return_value=([sys.executable,'-c','print("real process output")'],str(self.root),os.environ.copy())):
            j=core.runner.enqueue('external',{'args':['ignored']})
            r=self.wait(j['id']);self.assertEqual(r['status'],'completed')
            self.assertIn('real process output',Path(r['output']).read_text())
    def test_research_asset_gate(self):
        p=self.root/'clip.npz';p.write_bytes(b'fixture')
        a,_=core.register(str(p),source='flowhmr',kind='animation')
        core.amend_asset(a['id'],{'commercial_status':'approved'})
        self.assertEqual(self.client.post('/api/unreal/stage',json={'asset_ids':[a['id']]}).status_code,409)
    def test_music_edit_real(self):
        if not shutil.which('ffmpeg'):self.skipTest('ffmpeg unavailable')
        from studio.music import edit
        p=self.root/'tone.wav'
        with wave.open(str(p),'wb') as f:f.setparams((1,2,8000,0,'NONE',''));f.writeframes(b'\1\0'*16000)
        a,_=core.register(str(p),kind='music')
        b=edit(a['id'],start=.2,duration=1,gain=-3,fade_in=.1,fade_out=.1)
        with wave.open(b['stored_path']) as f:self.assertEqual(f.getnframes(),8000)
        self.assertEqual(b['commercial_status'],'unknown')
    def test_asset_upload_and_stage_preserved(self):
        r=self.client.post('/api/upload',files={'file':('example.png',b'fixture','image/png')})
        self.assertEqual(r.status_code,200,r.text)
        a=r.json()['asset']
        self.assertEqual(self.client.post('/api/unreal/stage',json={'asset_ids':[a['id']]}).status_code,409)
        self.client.patch('/api/assets/'+a['id'],json={'commercial_status':'approved'})
        self.assertEqual(self.client.post('/api/unreal/stage',json={'asset_ids':[a['id']]}).status_code,200)

class DownloadWorkerTests(unittest.TestCase):
    def test_download_worker_calls_pinned_file_and_checks_size(self):
        from studio.engine_worker import download
        with tempfile.TemporaryDirectory() as td:
            path=Path(td);cached=path/'blob';cached.write_bytes(b'abc')
            calls=[]
            def fetch(**kwargs):
                calls.append(kwargs);return str(cached)
            hf=SimpleNamespace(try_to_load_from_cache=lambda *a,**kw:None,hf_hub_download=fetch)
            payload={'repo':'Systran/faster-whisper-small','revision':'b'*40,'cache_dir':str(path),'files':[{'name':'model.bin','bytes':3}]}
            with patch.object(em,'hub_cache',return_value=path),patch.object(em,'_hub',return_value=hf):
                download(payload)
                self.assertEqual(calls[0]['revision'],'b'*40)
                self.assertEqual(calls[0]['filename'],'model.bin')
                payload['files'][0]['bytes']=4
                with self.assertRaises(RuntimeError):download(payload)

if __name__=='__main__':unittest.main()
