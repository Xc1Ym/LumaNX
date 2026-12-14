import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Worker'))
from offline_engine import runtime_status


class OfflineEngineStatusTests(unittest.TestCase):
    def setUp(self):
        self.built = dict(revision='a'*40, launcherVersion='0.4.7', launcherBuild='31')
        self.available = dict(revision='b'*40, launcherVersion='0.4.7', launcherBuild='32')
        self.current = dict(fingerprint='bundled-current')

    def test_older_runtime_revision_requires_an_exact_fingerprint(self):
        same = runtime_status(dict(engine='bundled-current'), self.current, self.available)
        self.assertEqual(same, dict(builtRevision='b'*40, selectedRevision='b'*40))
        other = runtime_status(dict(engine='bundled-other'), self.current, self.available)
        self.assertEqual(other, dict(builtRevision=None, selectedRevision='b'*40))

    def test_a_downgrade_has_no_upgrade_badge(self):
        status = runtime_status(dict(offlineEngine=self.available), self.current, self.built)
        self.assertEqual(status['change'], 'different')

    def test_exact_release_note_and_update_badge_for_newer_snapshot(self):
        before, after = self.built['revision'], self.available['revision']
        notes = (
            f'- Unrelated. [Compare](https://github.com/seedds/nxnative/compare/{"c"*40}...{after})\n'
            f'- **Graphics.** New Metal fixes. [Compare](https://github.com/seedds/nxnative/compare/{before}...{after})\n'
        )
        status = runtime_status(dict(offlineEngine=self.built), self.current, self.available, notes)
        self.assertEqual(status, dict(builtRevision=before, selectedRevision=after, change='update',
                                      highlight='Graphics. New Metal fixes.'))

    def test_launcher_only_change_keeps_the_same_engine_revision(self):
        available = self.available | {'revision': self.built['revision']}
        status = runtime_status(dict(offlineEngine=self.built), self.current, available)
        self.assertNotIn('change', status)

    def test_same_revision_can_ship_new_bundled_patches(self):
        built = self.built | {'sourceHash': 'old'}
        available = self.available | {'revision': built['revision'], 'sourceHash': 'new'}
        status = runtime_status(dict(offlineEngine=built), self.current, available)
        self.assertEqual(status['change'], 'update')
