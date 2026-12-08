import datetime
import importlib.util
import os
import pathlib
import sys
import unittest
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

# Import production module with all external clients replaced; no network or secrets.
sdk = {name: MagicMock() for name in (
    'firebase_admin', 'google', 'google.oauth2',
    'googleapiclient', 'googleapiclient.discovery')}
with patch.dict(sys.modules, sdk), patch.dict(os.environ, {'FIREBASE_SA_JSON': '{}'}):
    spec = importlib.util.spec_from_file_location(
        'sync_gcal', pathlib.Path(__file__).resolve().parents[1] / 'scripts/sync_gcal.py')
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.api = MagicMock()
        self.events = self.api.events.return_value
        sync.db, sync.svc = self.db, self.api
        self.today = datetime.datetime.now(ZoneInfo(sync.TZ)).date()
        self.data = dict(id='testid', date=self.today.isoformat(), title='test', time='10:00')
        self.doc = MagicMock(id='testid')
        self.doc.to_dict.return_value = {k:v for k,v in self.data.items() if k != 'id'}
        self.db.collection.return_value.stream.return_value = [self.doc]
        self.events.list.return_value.execute.return_value = {'items': []}

    def current(self, data=None):
        body = sync.build_body(data or self.data)
        body['id'] = 'existingevent'
        self.events.list.return_value.execute.return_value = {'items':[body]}

    def run_sync(self, **env):
        with patch.dict(os.environ, {'GCAL_DRY_RUN':'false', 'GCAL_ALLOW_DELETE':'false', **env}):
            sync.main()

    def test_unchanged_event(self):
        self.current()
        self.run_sync()
        self.events.patch.assert_not_called()
        self.events.insert.assert_not_called()

    def test_dry_run(self):
        self.run_sync(GCAL_DRY_RUN='true')
        self.events.insert.assert_not_called()
        self.events.delete.assert_not_called()
        self.db.collection.return_value.document.assert_not_called()

    def test_stable_id(self):
        self.run_sync()
        first = self.events.insert.call_args.kwargs['body']['id']
        self.run_sync()
        self.assertEqual(first, self.events.insert.call_args.kwargs['body']['id'])

    def test_history_not_deleted(self):
        old = dict(self.data, date=(self.today-datetime.timedelta(days=45)).isoformat())
        self.doc.to_dict.return_value = old
        self.current(old)
        self.run_sync(GCAL_ALLOW_DELETE='true')
        self.events.delete.assert_not_called()

    def test_no_default_delete(self):
        self.current()
        self.db.collection.return_value.stream.return_value = []
        self.run_sync()
        self.events.delete.assert_not_called()

    def test_partial_failure(self):
        self.events.insert.return_value.execute.side_effect = RuntimeError('simulated')
        with self.assertRaises(RuntimeError):
            self.run_sync()
        self.db.collection.return_value.document.assert_not_called()
        self.events.delete.assert_not_called()

    def test_duplicate_mapping_fails(self):
        body = sync.build_body(self.data)
        self.events.list.return_value.execute.return_value = {'items':[body, body]}
        with self.assertRaises(RuntimeError):
            self.run_sync()
        self.events.insert.assert_not_called()
        self.events.delete.assert_not_called()


# Verify the lease logic without a live Firestore client.
with patch.dict(sys.modules, {'sync_gcal': sync}):
    lock_spec = importlib.util.spec_from_file_location(
        'run_gcal_locked', pathlib.Path(__file__).resolve().parents[1] / 'scripts/run_gcal_locked.py')
    locked = importlib.util.module_from_spec(lock_spec)
    lock_spec.loader.exec_module(locked)


class LeaseTest(unittest.TestCase):
    def setUp(self):
        self.ref = MagicMock()
        self.tx = MagicMock()
        sync.db = MagicMock()
        sync.db.transaction.return_value = self.tx
        self.decorator = patch.object(sync.firestore, 'transactional', lambda fn: fn)
        self.decorator.start()
        self.addCleanup(self.decorator.stop)

    def test_acquire_empty(self):
        self.ref.get.return_value.to_dict.return_value = None
        self.assertTrue(locked.acquire(self.ref, 'a'))
        self.tx.set.assert_called_once()

    def test_active_lease_blocks_other_writer(self):
        self.ref.get.return_value.to_dict.return_value = {
            'owner': 'a', 'lease_until': datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(minutes=5)}
        self.assertFalse(locked.acquire(self.ref, 'b'))
        self.tx.set.assert_not_called()

    def test_expired_lease_can_be_taken(self):
        self.ref.get.return_value.to_dict.return_value = {
            'owner': 'a', 'lease_until': datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(minutes=1)}
        self.assertTrue(locked.acquire(self.ref, 'b'))

    def test_release_checks_owner(self):
        self.ref.get.return_value.to_dict.return_value = {'owner': 'a'}
        locked.release(self.ref, 'b')
        self.tx.delete.assert_not_called()
        locked.release(self.ref, 'a')
        self.tx.delete.assert_called_once_with(self.ref)

    def test_dry_run_does_not_take_lease(self):
        with patch.dict(os.environ, {'GCAL_DRY_RUN': 'true'}), patch.object(sync, 'main') as main:
            locked.main()
            main.assert_called_once()
            sync.db.collection.assert_not_called()


if __name__ == '__main__':
    unittest.main()
