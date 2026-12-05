"""Retention must protect rollback links, NAS pins and unsuccessful preparation."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'Worker'))
from core import Context,Failure,Cancelled,atomic
import recovery

TITLE='0100000000010000'

class BuildRetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();base=Path(self.tmp.name).resolve()
        self.c=Context(dict(operation='build',privateRoot=str(base/'private'),library=str(base/'library'),gameId=TITLE))
        self.c.emit=lambda *a,**kw:None
        self.slot=self.c.library/'games'/TITLE
        self.old=self.release('a',1);self.new=self.release('b',2)
        (self.slot/'current').symlink_to(self.old.relative_to(self.slot))
        self.game=dict(id=TITLE,packages=[])
        self.c.save_catalog(dict(schema=1,games=[self.game]))
    def tearDown(self):self.tmp.cleanup()
    def release(self,key,created):
        root=self.slot/'releases'/(key*24+'-'+str(created));root.mkdir(parents=True)
        atomic(root/'manifest.json',dict(gameId=TITLE,created=created,version='fixture'))
        (root/'asset').write_bytes(b'verified fixture')
        return root
    def install(self,c,target):
        (self.slot/'current').unlink();(self.slot/'current').symlink_to(self.new.relative_to(self.slot))
        return dict(path=str(self.new))
    def test_nas_publication_pin_is_retained(self):
        self.game['nasRuntime']=dict(localRelease=self.old.name)
        self.c.save_catalog(dict(schema=1,games=[self.game]))
        result=recovery.after_build(self.install)(self.c)
        self.assertEqual(result['oldBuildsRemoved'],0)
        self.assertTrue((self.old/'asset').is_file())
    def test_partial_results_failure_cancellation_and_ios_never_prune(self):
        with patch.object(recovery,'prune_old_releases',side_effect=AssertionError('unsafe prune')):
            self.c.job['diagnostics']=[dict(code='shader_partial')]
            recovery.after_build(self.install)(self.c)
            self.c.job['diagnostics']=[]
            recovery.after_build(lambda c,target:dict(path='export.ipa'))(self.c,'ios')
            for error in (Failure('failed producer'),Cancelled()):
                def fail(c,target):raise error
                with self.assertRaises(type(error)):recovery.after_build(fail)(self.c)
        self.assertTrue((self.old/'asset').is_file())
    def test_cleanup_rejects_a_runtime_outside_registered_slots(self):
        outside=self.c.library/'unrelated/releases'/('c'*24+'-3');outside.mkdir(parents=True)
        with self.assertRaises(Failure):recovery.prune_old_releases(self.c,TITLE,outside)
        self.assertTrue(self.old.is_dir());self.assertTrue(self.new.is_dir())
    def test_missing_active_runtime_keeps_the_rollback_copy(self):
        self.install(self.c,'macos')
        self.new.rename(self.new.with_name('moved-away'))
        with self.assertRaises(Failure):recovery.prune_old_releases(self.c,TITLE,self.new)
        self.assertTrue(self.old.is_dir())
