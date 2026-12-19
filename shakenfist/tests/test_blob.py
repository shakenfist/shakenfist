# Tests for Blob class and related functionality.
#
# This module tests:
# - BlobData Pydantic model
# - Blob class initialization and methods
# - upgrade_pydantic_data() in DatabaseBackedObject
# - _persist_pydantic_upgrade() override in Blob
# - mariadb blob functions

import os
import tempfile
from typing import Any
from unittest import mock
from uuid import UUID

from pydantic import ValidationError
import testtools

from shakenfist.config import BaseSettings
from shakenfist.exceptions import HashFailed
from shakenfist.schema.blob_data import BlobData
from shakenfist.schema.object_reference import ObjectReference
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.tests import base
from shakenfist import blob
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist import mariadb_hard_delete


class FakeConfig(BaseSettings):
    STORAGE_PATH: str = '/srv/shakenfist'
    NODE_NAME: str = 'sf-1'


class BlobDataTestCase(base.ShakenFistTestCase):
    """Tests for the BlobData Pydantic model."""

    def test_create_from_kwargs(self):
        """Test creating BlobData from keyword arguments."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )
        self.assertEqual(str(data.uuid), '12345678-1234-4321-8234-123456789012')
        self.assertEqual(data.modified, 1234567890.0)
        self.assertEqual(data.fetched_at, 1234567891.0)
        self.assertEqual(data.version, 10)

    def test_create_from_uuid_object(self):
        """Test creating BlobData with a UUID object."""
        uuid_obj = UUID('12345678-1234-4321-8234-123456789012')
        data = BlobData(
            uuid=uuid_obj,
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )
        self.assertEqual(data.uuid, uuid_obj)

    def test_immutable(self):
        """Test that BlobData is immutable (frozen)."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )
        with testtools.ExpectedException(ValidationError):
            data.modified = 9999999999.0

    def test_invalid_uuid(self):
        """Test that invalid UUID raises ValidationError."""
        with testtools.ExpectedException(ValidationError):
            BlobData(
                uuid='not-a-uuid',
                modified=1234567890.0,
                fetched_at=1234567891.0,
                version=10
            )

    def test_model_dump(self):
        """Test that model_dump() produces expected output."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )
        dumped = data.model_dump()
        self.assertEqual(dumped['modified'], 1234567890.0)
        self.assertEqual(dumped['fetched_at'], 1234567891.0)
        self.assertEqual(dumped['version'], 10)
        # UUID is a UUID object in the dump
        self.assertEqual(
            str(dumped['uuid']), '12345678-1234-4321-8234-123456789012')


class UpgradePydanticDataBlobTestCase(base.ShakenFistTestCase):
    """Tests for the upgrade_pydantic_data() method with Blob."""

    def test_no_upgrade_needed(self):
        """Test that data at current version is returned unchanged."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        )

        result = blob.Blob.upgrade_pydantic_data(data, BlobData)

        # Should be the same object (no upgrade needed)
        self.assertIs(result, data)

    @mock.patch('shakenfist.baseobject.get_minimum_object_version')
    def test_upgrade_applies_steps(self, mock_get_min_version):
        """Test that upgrade steps are applied sequentially."""
        # Set cluster not ready so we don't try to persist
        mock_get_min_version.return_value = 1

        # Create a test subclass with upgrade steps
        class TestBlobWithUpgrade(blob.Blob):
            initial_version = 1
            current_version = 3

            @classmethod
            def _upgrade_step_1_to_2(cls, values: dict[str, Any]) -> None:
                values['modified'] = values['modified'] + 100.0

            @classmethod
            def _upgrade_step_2_to_3(cls, values: dict[str, Any]) -> None:
                values['modified'] = values['modified'] + 200.0

        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=1
        )

        result = TestBlobWithUpgrade.upgrade_pydantic_data(data, BlobData)

        # Should be a new object
        self.assertIsNot(result, data)
        # Version should be updated
        self.assertEqual(result.version, 3)
        # Upgrade steps should have been applied (100 + 200 = 300)
        self.assertEqual(result.modified, 1234567890.0 + 300.0)

    @mock.patch('shakenfist.baseobject.get_minimum_object_version')
    @mock.patch('shakenfist.mariadb.update_blob')
    def test_upgrade_persists_when_cluster_ready(self, mock_update, mock_get_min):
        """Test that upgrade is persisted when cluster min == current version."""
        mock_get_min.return_value = blob.Blob.current_version
        mock_update.return_value = True

        # Create data at an older version
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version - 1
        )

        # Create a subclass with an upgrade step
        class TestBlob(blob.Blob):
            current_version = blob.Blob.current_version

            @classmethod
            def _upgrade_step_10_to_11(cls, values: dict[str, Any]) -> None:
                # No-op upgrade step
                pass

        TestBlob.initial_version = blob.Blob.current_version - 1

        TestBlob.upgrade_pydantic_data(data, BlobData)

        # Should have called update_blob with the upgraded data
        mock_update.assert_called_once()
        call_args = mock_update.call_args[0][0]
        self.assertEqual(call_args.version, blob.Blob.current_version)


class BlobClassTestCase(base.ShakenFistTestCase):
    """Tests for the Blob class."""

    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='created', update_time=1234567890.0))
    def test_init_from_blob_data(self, mock_get_state, mock_get_min):
        """Test creating Blob from BlobData."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        )

        b = blob.Blob(data)

        self.assertEqual(str(b.uuid), '12345678-1234-4321-8234-123456789012')
        self.assertEqual(b.modified, 1234567890.0)
        self.assertEqual(b.fetched_at, 1234567891.0)
        self.assertEqual(b.version, blob.Blob.current_version)

    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    @mock.patch('shakenfist.mariadb.update_blob', return_value=True)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='created', update_time=1234567890.0))
    def test_persist_pydantic_upgrade_called(
            self, mock_get_state, mock_update, mock_get_min):
        """Test that _persist_pydantic_upgrade is called during upgrade."""
        # Create data at an older version
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version - 1
        )

        # Temporarily modify Blob to have a simple upgrade step
        original_version = blob.Blob.initial_version
        blob.Blob.initial_version = blob.Blob.current_version - 1

        try:
            # Define the missing upgrade step
            def upgrade_step(cls, values):
                pass
            step_name = '_upgrade_step_%d_to_%d' % (
                blob.Blob.current_version - 1,
                blob.Blob.current_version
            )
            setattr(blob.Blob, step_name, classmethod(upgrade_step))

            # Create the blob - this should trigger upgrade and persist
            blob.Blob(data)

            # Verify update_blob was called
            mock_update.assert_called_once()

        finally:
            blob.Blob.initial_version = original_version
            if hasattr(blob.Blob, step_name):
                delattr(blob.Blob, step_name)


class BlobPendingClusterOperationTestCase(base.ShakenFistTestCase):
    """A real Blob can be asked whether an operation targets it.

    The blob reapers' guard against deleting work in flight calls
    b.has_pending_cluster_operation() (issue 5182). That reader lives on
    DatabaseBackedObjectWithOperations, and Blob derived from the plain
    DatabaseBackedObject when the guard was written, so the guard raised
    AttributeError on a real Blob -- on the reap path, which is reached
    only for a blob which is unreferenced and past its grace period.

    The reaper tests cannot see that: they drive MagicMock blobs, which
    answer any method. So this one takes a real Blob and patches the
    mariadb call underneath instead of the object's own method.

    TargetsHaveAReaderTestCase in
    shakenfist/tests/schema/operations/test_target_fields.py pins the
    same thing for every declared target type.
    """

    def _blob(self):
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        )
        with mock.patch('shakenfist.baseobject.get_minimum_object_version',
                        return_value=blob.Blob.current_version):
            return blob.Blob(data)

    @mock.patch('shakenfist.mariadb.has_pending_cluster_operation_target',
                return_value=True)
    def test_a_real_blob_reports_an_operation_in_flight(self, mock_pending):
        b = self._blob()

        self.assertTrue(b.has_pending_cluster_operation())
        mock_pending.assert_called_once_with(
            ObjectType.BLOB, '12345678-1234-4321-8234-123456789012',
            raise_on_error=False)

    @mock.patch('shakenfist.mariadb.has_pending_cluster_operation_target',
                return_value=False)
    def test_a_real_blob_reports_nothing_in_flight(self, mock_pending):
        # The negative control. Without it the test above passes for a
        # reader which answers True unconditionally, and True is the
        # answer that stops a reap -- so a broken reader would look like
        # a working guard.
        b = self._blob()

        self.assertFalse(b.has_pending_cluster_operation())
        mock_pending.assert_called_once_with(
            ObjectType.BLOB, '12345678-1234-4321-8234-123456789012',
            raise_on_error=False)


class MariaDBBlobFunctionsTestCase(base.ShakenFistTestCase):
    """Tests for mariadb blob functions."""

    @mock.patch('shakenfist.mariadb._use_database_service', return_value=False)
    @mock.patch('shakenfist.mariadb._direct_update_blob', return_value=True)
    def test_update_blob_direct(self, mock_direct, mock_use_db):
        """Test update_blob routes to direct function."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )

        result = mariadb.update_blob(data)

        self.assertTrue(result)
        mock_direct.assert_called_once_with(data)

    @mock.patch('shakenfist.mariadb._use_database_service', return_value=True)
    @mock.patch('shakenfist.mariadb._grpc_update_blob', return_value=True)
    def test_update_blob_grpc(self, mock_grpc, mock_use_db):
        """Test update_blob routes to gRPC function."""
        data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )

        result = mariadb.update_blob(data)

        self.assertTrue(result)
        mock_grpc.assert_called_once_with(data)

    @mock.patch('shakenfist.mariadb._use_database_service', return_value=False)
    @mock.patch('shakenfist.mariadb._direct_get_blob')
    def test_get_blob_direct(self, mock_direct, mock_use_db):
        """Test get_blob routes to direct function."""
        expected_data = BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=10
        )
        mock_direct.return_value = expected_data

        result = mariadb.get_blob(
            UUID('12345678-1234-4321-8234-123456789012'))

        self.assertEqual(result, expected_data)
        mock_direct.assert_called_once()

    @mock.patch('shakenfist.mariadb._use_database_service', return_value=False)
    @mock.patch('shakenfist.mariadb._direct_delete_blob', return_value=True)
    def test_delete_blob_direct(self, mock_direct, mock_use_db):
        """Test delete_blob routes to direct function."""
        result = mariadb.delete_blob(
            UUID('12345678-1234-4321-8234-123456789012'))

        self.assertTrue(result)
        mock_direct.assert_called_once()


class GetActiveBlobUuidsTestCase(base.ShakenFistTestCase):
    """Tests for get_active_blob_uuids() function."""

    @mock.patch('shakenfist.mariadb._direct_get_objects_by_state')
    def test_get_active_blob_uuids(self, mock_get_by_state):
        """Test get_active_blob_uuids returns UUIDs in active states."""
        mock_get_by_state.return_value = [
            'uuid-1', 'uuid-2', 'uuid-3'
        ]

        result = mariadb.get_active_blob_uuids()

        self.assertEqual(result, ['uuid-1', 'uuid-2', 'uuid-3'])
        mock_get_by_state.assert_called_once_with(
            ObjectType.BLOB, ['initial', 'created'], updated_before=None)

    @mock.patch('shakenfist.mariadb._direct_get_objects_by_state')
    def test_failed_read_raises_rather_than_returning_empty(
            self, mock_get_by_state):
        """A failed read must not be indistinguishable from no blobs.

        The underlying accessor returns None when the read failed, which
        this function used to flatten with `or []`. Its callers include
        the cleaner, which deletes every blob file not named in the
        list, so "the read failed" arriving as "nothing is active" is an
        instruction to empty the node's blob store (#3638).
        """
        mock_get_by_state.return_value = None

        self.assertRaises(
            exceptions.DatabaseUnavailable, mariadb.get_active_blob_uuids)

    @mock.patch('shakenfist.mariadb._direct_get_objects_by_state')
    def test_genuinely_empty_is_not_an_error(self, mock_get_by_state):
        """[] still means what it says: there are no active blobs."""
        mock_get_by_state.return_value = []

        self.assertEqual([], mariadb.get_active_blob_uuids())


class ObserveLocalBlobsTestCase(base.ShakenFistTestCase):
    """observe_local_blobs() must only treat UUID-named files as blobs.

    The blob store also contains _version markers, .partial transfers,
    and the resource health _heartbeat sentinel; the sentinel wedged the
    cleaner's scheduler cluster-wide when it was parsed as a blob UUID
    (github issue 3490).
    """

    @mock.patch('shakenfist.mariadb.get_blob_uuids_with_info',
                return_value=[])
    @mock.patch('shakenfist.mariadb.get_node_blob_uuids', return_value=[])
    @mock.patch('shakenfist.blob.Blob.from_db', return_value=None)
    def test_non_uuid_names_are_skipped(self, mock_from_db, mock_node_blobs,
                                        mock_with_info):
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)

        blob_dir = os.path.join(tempdir.name, 'blobs')
        shard = os.path.join(blob_dir, 'ab')
        os.makedirs(shard)

        blob_uuid = '12345678-1234-4321-8234-123456789012'
        for path in [os.path.join(blob_dir, '_heartbeat'),
                     os.path.join(shard, '_version'),
                     os.path.join(shard, f'{blob_uuid}.partial'),
                     os.path.join(shard, blob_uuid)]:
            with open(path, 'w') as f:
                f.write('...')

        with mock.patch('shakenfist.blob.config',
                        FakeConfig(STORAGE_PATH=tempdir.name)):
            with mock.patch('shakenfist.mariadb.get_objects_by_state',
                            return_value=[blob_uuid]):
                blob.observe_local_blobs()

        mock_from_db.assert_called_once_with(
            blob_uuid, suppress_failure_audit=True)


class ObserveLocalBlobsUsageTestCase(base.ShakenFistTestCase):
    """Presence on disk is not use (github issue 4440).

    observe_local_blobs() runs every five minutes on every node. If it
    refreshes last_used for every local blob, a blob with N copies is
    refreshed about every 300/N seconds and an unreferenced replicated
    blob never ages past the reaper's grace period.
    """

    RECORDED = '12345678-1234-4321-8234-123456789012'
    NEW = '87654321-4321-4123-8321-210987654321'

    def setUp(self):
        super().setUp()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.storage_path = tempdir.name

        for blob_uuid in [self.RECORDED, self.NEW]:
            shard = os.path.join(self.storage_path, 'blobs', blob_uuid[:2])
            os.makedirs(shard)
            with open(os.path.join(shard, blob_uuid), 'w') as f:
                f.write('...')

        self.blobs = {}
        for blob_uuid in [self.RECORDED, self.NEW]:
            b = mock.MagicMock()
            b.state.value = blob.Blob.STATE_CREATED
            self.blobs[blob_uuid] = b

        patcher = mock.patch(
            'shakenfist.blob.Blob.from_db',
            side_effect=lambda u, **kwargs: self.blobs[u])
        patcher.start()
        self.addCleanup(patcher.stop)

        # No blob carries image info, so each one is hydrated and these
        # tests are about which of them counts as used.
        patcher = mock.patch('shakenfist.mariadb.get_blob_uuids_with_info',
                             return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _observe(self):
        with mock.patch('shakenfist.blob.config',
                        FakeConfig(STORAGE_PATH=self.storage_path,
                                   NODE_NAME='sf-1')):
            with mock.patch('shakenfist.mariadb.get_objects_by_state',
                            return_value=[self.RECORDED, self.NEW]):
                self.assertEqual(2, blob.observe_local_blobs())

    @mock.patch('shakenfist.mariadb.get_node_blob_uuids')
    def test_only_new_locations_count_as_usage(self, mock_node_blobs):
        mock_node_blobs.return_value = [self.RECORDED]
        self._observe()

        mock_node_blobs.assert_called_once_with('sf-1')
        self.blobs[self.RECORDED].observe.assert_called_once_with(
            already_recorded=True, known_state=blob.Blob.STATE_CREATED)
        self.blobs[self.NEW].observe.assert_called_once_with(
            already_recorded=False, known_state=blob.Blob.STATE_CREATED)

    @mock.patch('shakenfist.mariadb.get_node_blob_uuids',
                side_effect=exceptions.DatabaseUnavailable('nope'))
    def test_unreadable_locations_count_as_usage(self, mock_node_blobs):
        """A failed read must only ever make blobs look newer."""
        self._observe()

        for b in self.blobs.values():
            b.observe.assert_called_once_with(
                already_recorded=False, known_state=blob.Blob.STATE_CREATED)


class ObserveLocalBlobsStateReadsTestCase(base.ShakenFistTestCase):
    """The pass reads state once, not twice per local blob (issue 4399).

    observe_local_blobs() runs every five minutes on every node and used
    to read each local blob's state individually -- once to decide
    whether to observe it, and once more inside observe() to decide
    whether to promote it from initial -- which made it the largest
    single source of GetObjectState on the cluster and grew with the
    node's blob store rather than with any workload.
    """

    UUIDS = ['12345678-1234-4321-8234-12345678901%d' % i for i in range(3)]

    def setUp(self):
        super().setUp()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.storage_path = tempdir.name

        for blob_uuid in self.UUIDS:
            shard = os.path.join(self.storage_path, 'blobs', blob_uuid[:2])
            os.makedirs(shard, exist_ok=True)
            with open(os.path.join(shard, blob_uuid), 'w') as f:
                f.write('...')

        self.blobs = {}
        for blob_uuid in self.UUIDS:
            self.blobs[blob_uuid] = mock.MagicMock()

        patcher = mock.patch(
            'shakenfist.blob.Blob.from_db',
            side_effect=lambda u, **kwargs: self.blobs[u])
        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch('shakenfist.mariadb.get_node_blob_uuids',
                             return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch('shakenfist.mariadb.get_state')
        self.get_state = patcher.start()
        self.addCleanup(patcher.stop)

        # No blob carries image info, so each one is still hydrated and
        # the state reads are the only thing under test here.
        patcher = mock.patch('shakenfist.mariadb.get_blob_uuids_with_info',
                             return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _observe(self, by_state):
        with mock.patch('shakenfist.blob.config',
                        FakeConfig(STORAGE_PATH=self.storage_path,
                                   NODE_NAME='sf-1')):
            with mock.patch('shakenfist.mariadb.get_objects_by_state',
                            return_value=by_state) as mock_by_state:
                observed = blob.observe_local_blobs()
        return observed, mock_by_state

    def test_one_bulk_state_query_for_the_whole_pass(self):
        observed, mock_by_state = self._observe(list(self.UUIDS))

        self.assertEqual(3, observed)
        mock_by_state.assert_called_once_with(
            ObjectType.BLOB, [blob.Blob.STATE_CREATED])
        # Not once per blob, and not once at all: the pass knows every
        # blob it observes is created, and tells observe() so.
        self.assertEqual(0, self.get_state.call_count)
        for b in self.blobs.values():
            b.observe.assert_called_once_with(
                already_recorded=False, known_state=blob.Blob.STATE_CREATED)

    def test_a_blob_which_is_not_created_is_not_observed(self):
        # The gate this replaced: a local file whose blob is in initial,
        # deleted or error is left alone, and is not even hydrated.
        observed, _ = self._observe([self.UUIDS[0]])

        self.assertEqual(1, observed)
        self.blobs[self.UUIDS[0]].observe.assert_called_once()
        for blob_uuid in self.UUIDS[1:]:
            self.blobs[blob_uuid].observe.assert_not_called()

    def test_a_failed_bulk_read_skips_the_pass(self):
        # Which is what the per-blob reads did under the same outage: a
        # state which could not be read did not equal created, so nothing
        # was observed. None is the read that did not happen, and is not
        # the same answer as [].
        observed, _ = self._observe(None)

        self.assertEqual(0, observed)
        for b in self.blobs.values():
            b.observe.assert_not_called()


class ObserveLocalBlobsHydrationTestCase(base.ShakenFistTestCase):
    """The pass does not hydrate a blob per local file (issue 4965).

    observe_local_blobs() runs every five minutes on every node. With
    the state supplied, the only thing observe() does which needs the
    hydrated object is the qemu-img info backfill, and that happened the
    first time the blob was seen -- so hydrating every local blob to ask
    "does it have info yet?" made the cleaner's GetBlob rate a function
    of how many blobs a node stores rather than of how much work the
    cluster is doing.
    """

    RECORDED = '12345678-1234-4321-8234-123456789012'
    NEW = '87654321-4321-4123-8321-210987654321'

    def setUp(self):
        super().setUp()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.storage_path = tempdir.name

        for blob_uuid in [self.RECORDED, self.NEW]:
            shard = os.path.join(self.storage_path, 'blobs', blob_uuid[:2])
            os.makedirs(shard, exist_ok=True)
            with open(os.path.join(shard, blob_uuid), 'w') as f:
                f.write('...')

        self.blobs = {}
        for blob_uuid in [self.RECORDED, self.NEW]:
            b = mock.MagicMock()
            b.state.value = blob.Blob.STATE_CREATED
            self.blobs[blob_uuid] = b

        patcher = mock.patch(
            'shakenfist.blob.Blob.from_db',
            side_effect=lambda u, **kwargs: self.blobs[u])
        self.from_db = patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch('shakenfist.blob.Blob.record_location')
        self.record_location = patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch('shakenfist.mariadb.get_node_blob_uuids',
                             return_value=[self.RECORDED])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _observe(self, with_info):
        with mock.patch('shakenfist.blob.config',
                        FakeConfig(STORAGE_PATH=self.storage_path,
                                   NODE_NAME='sf-1')):
            with mock.patch('shakenfist.mariadb.get_objects_by_state',
                            return_value=[self.RECORDED, self.NEW]):
                with mock.patch(
                        'shakenfist.mariadb.get_blob_uuids_with_info',
                        return_value=with_info) as mock_with_info:
                    observed = blob.observe_local_blobs()
        return observed, mock_with_info

    def test_a_recorded_blob_with_info_is_not_hydrated(self):
        observed, mock_with_info = self._observe([self.RECORDED, self.NEW])

        # Both blobs are still observed, and the one whose location was
        # already recorded cost no per-blob read at all.
        self.assertEqual(2, observed)
        mock_with_info.assert_called_once_with()
        self.record_location.assert_called_once_with('sf-1', self.RECORDED)
        self.from_db.assert_called_once_with(
            self.NEW, suppress_failure_audit=True)
        self.blobs[self.RECORDED].observe.assert_not_called()

    def test_a_new_location_is_still_hydrated(self):
        # The negative control for the test above: a location which is
        # not recorded yet counts as usage, and record_usage() needs the
        # object to stamp its attributes row (issue 4440).
        observed, _ = self._observe([self.RECORDED, self.NEW])

        self.assertEqual(2, observed)
        self.blobs[self.NEW].observe.assert_called_once_with(
            already_recorded=False, known_state=blob.Blob.STATE_CREATED)

    def test_a_blob_without_info_is_hydrated(self):
        # The backfill this pass does for a blob which has never been
        # identified has to keep happening, and it needs the object.
        observed, _ = self._observe([self.NEW])

        self.assertEqual(2, observed)
        self.record_location.assert_not_called()
        self.blobs[self.RECORDED].observe.assert_called_once_with(
            already_recorded=True, known_state=blob.Blob.STATE_CREATED)

    def test_a_failed_info_read_hydrates_everything(self):
        # None is the read that did not happen, and must not be read as
        # "every blob has info", which would skip the backfill for a
        # blob which needs it. Collapsing it to "no blob has info" costs
        # a pass of reads instead, which is what the pass did before.
        observed, _ = self._observe(None)

        self.assertEqual(2, observed)
        self.record_location.assert_not_called()
        for b in self.blobs.values():
            b.observe.assert_called_once()

    def test_a_raised_info_read_also_hydrates_everything(self):
        # The wrapper reports a failed read as None today, and raises
        # DatabaseUnavailable once its retry budget is spent. A pass must
        # not die on either: a blob which should have been backfilled
        # would be skipped until the next pass at best.
        with mock.patch('shakenfist.blob.config',
                        FakeConfig(STORAGE_PATH=self.storage_path,
                                   NODE_NAME='sf-1')):
            with mock.patch('shakenfist.mariadb.get_objects_by_state',
                            return_value=[self.RECORDED, self.NEW]):
                with mock.patch(
                        'shakenfist.mariadb.get_blob_uuids_with_info',
                        side_effect=exceptions.DatabaseUnavailable('gone')):
                    observed = blob.observe_local_blobs()

        self.assertEqual(2, observed)
        self.record_location.assert_not_called()
        for b in self.blobs.values():
            b.observe.assert_called_once()

    def test_one_bulk_info_query_for_the_whole_pass(self):
        observed, mock_with_info = self._observe([])

        self.assertEqual(2, observed)
        # Not once per blob: that is the regression this read replaced.
        mock_with_info.assert_called_once_with()


class BlobRecordLocationTestCase(base.ShakenFistTestCase):
    """record_location() writes the same row add_location() does."""

    @mock.patch('shakenfist.mariadb.record_relationship')
    def test_the_reference_is_keyed_by_uuid_alone(self, mock_record):
        blob.Blob.record_location(
            'sf-1', '12345678-1234-4321-8234-123456789012')

        mock_record.assert_called_once_with(
            ObjectType.NODE, 'sf-1',
            RelationshipType.BLOB_LOCATION, None,
            ObjectType.BLOB, '12345678-1234-4321-8234-123456789012')


class BlobObserveKnownStateTestCase(base.ShakenFistTestCase):
    """observe(known_state=...) must not read the state it was given."""

    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    def setUp(self, mock_get_min):
        super().setUp()
        self.blob = blob.Blob(BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        ))

    @mock.patch('shakenfist.blob.Blob.add_node_location')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_known_state_makes_no_state_read(self, mock_get_state, mock_add):
        with mock.patch.object(blob.Blob, 'info',
                               new_callable=mock.PropertyMock) as mock_info:
            mock_info.return_value = {'virtual size': 1}
            self.blob.observe(known_state=blob.Blob.STATE_CREATED)

        mock_add.assert_called_once_with(already_recorded=False)
        self.assertEqual(0, mock_get_state.call_count)

    @mock.patch('shakenfist.blob.Blob.add_node_location')
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='created', update_time=1.0))
    def test_without_known_state_the_state_is_read(self, mock_get_state,
                                                   mock_add):
        with mock.patch.object(blob.Blob, 'info',
                               new_callable=mock.PropertyMock) as mock_info:
            mock_info.return_value = {'virtual size': 1}
            self.blob.observe()

        self.assertEqual(1, mock_get_state.call_count)

    @mock.patch('shakenfist.blob.Blob.add_node_location')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_an_initial_blob_is_still_promoted(self, mock_get_state, mock_add):
        # The promotion is the only reason observe() needs the state, so
        # a caller which passes initial must still get it.
        with mock.patch.object(blob.Blob, 'info',
                               new_callable=mock.PropertyMock) as mock_info:
            mock_info.return_value = {'virtual size': 1}
            with mock.patch.object(
                    blob.Blob, 'state',
                    new_callable=mock.PropertyMock) as mock_state:
                self.blob.observe(known_state=blob.Blob.STATE_INITIAL)

        mock_state.assert_called_once_with(blob.Blob.STATE_CREATED)


class BlobAddLocationTestCase(base.ShakenFistTestCase):
    """add_location() stamps last_used only for a new location (issue 4440)."""

    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='created', update_time=1234567890.0))
    def setUp(self, mock_get_state, mock_get_min):
        super().setUp()
        self.blob = blob.Blob(BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        ))

    @mock.patch('shakenfist.mariadb.record_relationship')
    @mock.patch('shakenfist.blob.Blob.record_usage')
    def test_new_location_counts_as_usage(self, mock_usage, mock_record):
        self.blob.add_location('sf-1')

        mock_usage.assert_called_once_with()
        mock_record.assert_called_once_with(
            ObjectType.NODE, 'sf-1', RelationshipType.BLOB_LOCATION, None,
            ObjectType.BLOB, self.blob.uuid)

    @mock.patch('shakenfist.mariadb.record_relationship')
    @mock.patch('shakenfist.blob.Blob.record_usage')
    def test_recorded_location_is_not_usage(self, mock_usage, mock_record):
        self.blob.add_location('sf-1', already_recorded=True)

        mock_usage.assert_not_called()
        mock_record.assert_called_once_with(
            ObjectType.NODE, 'sf-1', RelationshipType.BLOB_LOCATION, None,
            ObjectType.BLOB, self.blob.uuid)


class BlobDeleteReferencesTestCase(base.ShakenFistTestCase):
    """A deleted blob holds no references, however it was deleted (issue 4558).

    The cluster pass, the per-blob task, expiry, the transcode race and the
    snapshot abort paths all delete a blob by assigning STATE_DELETED, so
    the transition itself must remove what the blob points at. Otherwise
    the targets' ref_count never reaches zero and they are never reaped.
    """

    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    def setUp(self, mock_get_min):
        super().setUp()
        self.blob = blob.Blob(BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        ))

        self.db = mock.MagicMock()
        self.db.set_state.return_value = True
        self.db.get_state.return_value = State(
            value='created', update_time=1234567890.0)
        for name in ('get_state', 'set_state', 'remove_all_references_from'):
            patcher = mock.patch(
                f'shakenfist.mariadb.{name}', getattr(self.db, name))
            patcher.start()
            self.addCleanup(patcher.stop)

        patcher = mock.patch('shakenfist.blob.Blob._log_attribute_mutation')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_delete_removes_every_reference_held(self):
        self.blob.state = blob.Blob.STATE_DELETED

        # Unfiltered by relationship: a filter would leave whichever
        # blob to blob relationship it did not name behind.
        self.db.remove_all_references_from.assert_called_once_with(
            ObjectType.BLOB, self.blob.uuid)

    def test_references_are_removed_after_the_state_is_written(self):
        self.blob.state = blob.Blob.STATE_DELETED

        names = [c[0] for c in self.db.mock_calls
                 if c[0] in ('set_state', 'remove_all_references_from')]
        self.assertEqual(['set_state', 'remove_all_references_from'], names)

    def test_failed_state_write_keeps_references(self):
        # A blob whose deletion was not recorded is still live, and still
        # needs the blob it depends on.
        self.db.set_state.return_value = False

        self.assertRaises(
            exceptions.StateWriteFailed,
            setattr, self.blob, 'state', blob.Blob.STATE_DELETED)
        self.db.remove_all_references_from.assert_not_called()

    def test_other_transitions_keep_references(self):
        self.blob.state = blob.Blob.STATE_ERROR

        self.db.remove_all_references_from.assert_not_called()

    def test_delete_from_error_removes_references_held(self):
        # The transition the per-blob sweep performs on an errored blob
        # (issue 5001). Error is not a resting place precisely because
        # the blob still holds its references while it is in it: a thin
        # snapshot which failed keeps the blob it was taken from above a
        # reference count of zero until this transition happens.
        self.db.get_state.return_value = State(
            value='error', update_time=1234567890.0)

        self.blob.state = blob.Blob.STATE_DELETED

        self.db.remove_all_references_from.assert_called_once_with(
            ObjectType.BLOB, self.blob.uuid)

    def test_deleting_again_retries_the_removal(self):
        # remove_all_references_from() returns 0 rather than raising on a
        # database error, so a repeated delete is a free, idempotent retry.
        self.db.get_state.return_value = State(
            value='deleted', update_time=1234567890.0)

        self.blob.state = blob.Blob.STATE_DELETED

        self.db.set_state.assert_not_called()
        self.db.remove_all_references_from.assert_called_once_with(
            ObjectType.BLOB, self.blob.uuid)

    def test_hard_delete_batch_removes_references_held(self):
        # The backstop for blobs deleted before the transition removed
        # references, which the deleted-object sweep reaches eventually.
        # The sweep batches blobs through hard_delete_objects() without
        # calling Blob.hard_delete(), so the backstop has to be one of
        # the batch's deletes rather than a Blob override.
        self.assertIn(
            'remove_all_references_from',
            mariadb_hard_delete.HARD_DELETE_BATCH_FUNCTIONS[ObjectType.BLOB])

    @mock.patch(
        'shakenfist.mariadb.delete_cluster_operation_targets_for_object')
    @mock.patch('shakenfist.blob.Blob.add_event')
    @mock.patch('shakenfist.mariadb.delete_object_events')
    @mock.patch('shakenfist.mariadb.delete_object_metadata')
    @mock.patch('shakenfist.mariadb.delete_state')
    @mock.patch('shakenfist.mariadb.delete_blob')
    @mock.patch('shakenfist.mariadb.delete_blob_attributes')
    @mock.patch('shakenfist.mariadb.delete_blob_transfers_for_blob')
    @mock.patch('shakenfist.mariadb.delete_blob_hashes')
    @mock.patch('shakenfist.mariadb_hard_delete.hard_delete_objects',
                side_effect=exceptions.HardDeleteBatchUnavailable('too old'))
    def test_hard_delete_per_call_removes_references_held(
            self, mock_batch, mock_hashes, mock_transfers, mock_attributes,
            mock_delete, mock_delete_state, mock_metadata, mock_events,
            mock_add_event, mock_targets):
        # Against an sf-database without the batch, the per-call fallback
        # makes the same removal, and the targets delete Blob gained with
        # DatabaseBackedObjectWithOperations runs here too.
        self.blob.hard_delete()

        self.db.remove_all_references_from.assert_called_once_with(
            ObjectType.BLOB, str(self.blob.uuid))
        mock_delete.assert_called_once_with(self.blob.uuid)
        mock_targets.assert_called_once_with(
            ObjectType.BLOB, str(self.blob.uuid))


class BlobFromDbMalformedUuidTestCase(base.ShakenFistTestCase):
    """A lookup by a non-UUID name is a miss, not a ValueError.

    from_db() has a not-found contract and storage scanners pass raw
    filenames to it; an unexpected name must not raise (github issue
    3490).
    """

    def test_from_db_malformed_uuid_returns_none(self):
        self.assertIsNone(
            blob.Blob.from_db('_heartbeat', suppress_failure_audit=True))


class VerifyChecksumHashFailedTestCase(base.ShakenFistTestCase):
    """A hash failure during checksum verification must not be invisible.

    verify_checksum() previously let a bare HashFailed escape to the
    background task wrapper, so a replica whose checksum could not be
    verified failed with no blob uuid, no cause, and no consequence for
    the replica (github issue 3744).
    """

    class FakeNodeConfig(BaseSettings):
        STORAGE_PATH: str = '/srv/shakenfist'
        NODE_NAME: str = 'sf-test-node'

    def setUp(self):
        super().setUp()

        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        mock_config = mock.patch(
            'shakenfist.blob.config',
            self.FakeNodeConfig(STORAGE_PATH=tempdir.name))
        mock_config.start()
        self.addCleanup(mock_config.stop)

        mock_get_min = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version',
            return_value=blob.Blob.current_version)
        mock_get_min.start()
        self.addCleanup(mock_get_min.stop)

        mock_get_state = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value='created', update_time=1234567890.0))
        mock_get_state.start()
        self.addCleanup(mock_get_state.stop)

        self.b = blob.Blob(BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version
        ))

        self.mock_add_event = mock.patch.object(blob.Blob, 'add_event')
        self.add_event = self.mock_add_event.start()
        self.addCleanup(self.mock_add_event.stop)

        self.mock_remove = mock.patch.object(blob.Blob, '_remove_corrupt_blob')
        self.remove_corrupt = self.mock_remove.start()
        self.addCleanup(self.mock_remove.stop)

    def test_file_not_found_drops_replica(self):
        # The replica this node claims to hold is not on disk, so the
        # location record is wrong and must be dropped.
        with mock.patch(
                'shakenfist.blob.util_concurrency.hash_file',
                side_effect=HashFailed(
                    'FILE_NOT_FOUND', '', '/some/blob', 'sha512')):
            self.assertFalse(self.b.verify_checksum())

        self.remove_corrupt.assert_called_once_with()
        self.add_event.assert_called_once()
        event_args = self.add_event.call_args
        self.assertEqual('blob checksum verification error', event_args[0][1])
        self.assertEqual('FILE_NOT_FOUND', event_args[1]['extra']['error'])

    @mock.patch('shakenfist.mariadb.get_blob_hashes', return_value=[])
    def test_transient_failure_keeps_replica(self, mock_get_hashes):
        # A hasher failure (I/O error, missing hasher) might be transient:
        # the replica must be kept and the exception re-raised so the
        # operation errors visibly and the periodic sweep retries. This
        # exercises the extra-algorithms loop, the call site observed in
        # production.
        with mock.patch(
                'shakenfist.blob.util_concurrency.hash_file',
                side_effect=HashFailed(
                    'ALGORITHM_FAILED', 'Input/output error',
                    '/some/blob', 'xxh128')):
            exc = self.assertRaises(
                HashFailed, self.b.verify_checksum,
                hash='cafebeef', urgent=False)

        self.assertEqual('ALGORITHM_FAILED', exc.error)
        self.remove_corrupt.assert_not_called()
        self.add_event.assert_called_once()
        event_args = self.add_event.call_args
        self.assertEqual('blob checksum verification error', event_args[0][1])
        self.assertEqual('Input/output error',
                         event_args[1]['extra']['error_text'])


class BlobExternalViewReferencesTestCase(base.ShakenFistTestCase):
    """Tests for the reference reads Blob.external_view() performs."""

    BLOB_UUID = '12345678-1234-4321-8234-123456789012'
    DEPENDS_ON_UUID = '22345678-1234-4321-8234-123456789012'
    TRANSCODE_UUID = '32345678-1234-4321-8234-123456789012'

    def _references_from(self):
        return [
            ObjectReference(
                source_object_type=ObjectType.BLOB,
                source_uuid=self.BLOB_UUID,
                relationship=RelationshipType.DEPENDS_ON,
                target_object_type=ObjectType.BLOB,
                target_uuid=self.DEPENDS_ON_UUID,
                created=1234567890.0,
                last_active=1234567890.0),
            ObjectReference(
                source_object_type=ObjectType.BLOB,
                source_uuid=self.BLOB_UUID,
                relationship=RelationshipType.TRANSCODE,
                relationship_value='qcow2',
                target_object_type=ObjectType.BLOB,
                target_uuid=self.TRANSCODE_UUID,
                created=1234567890.0,
                last_active=1234567890.0),
        ]

    @mock.patch('shakenfist.schema.object_reference.request_namespace',
                return_value='testns')
    @mock.patch('shakenfist.blob.request_namespace', return_value='testns')
    @mock.patch('shakenfist.mariadb.get_references_to', return_value=[])
    @mock.patch('shakenfist.mariadb.get_references_from')
    @mock.patch('shakenfist.mariadb.count_references_to', return_value=1)
    @mock.patch('shakenfist.mariadb.get_blob_attributes', return_value=None)
    @mock.patch('shakenfist.mariadb.get_valid_checksums',
                return_value={'sha512': 'cafebeef'})
    @mock.patch('shakenfist.mariadb.get_object_metadata', return_value=None)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='created', update_time=1234567890.0))
    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    def test_external_view_reads_references_from_once(
            self, mock_get_min, mock_get_state, mock_get_metadata,
            mock_get_checksums, mock_get_blob_attrs, mock_count_refs,
            mock_refs_from, mock_refs_to, mock_req_ns, mock_req_ns_schema):
        # depends_on and transcodes are derived fields over the same
        # object_references rows external_view() already reads unfiltered
        # for references_from. Issue 3876: fetching them via the filtered
        # depends_on and transcoded properties cost two extra
        # get_references_from RPCs per blob view.
        mock_refs_from.return_value = self._references_from()

        data = BlobData(
            uuid=self.BLOB_UUID,
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version)
        b = blob.Blob(data)
        out = b.external_view()

        mock_refs_from.assert_called_once_with(ObjectType.BLOB, b.uuid)
        self.assertEqual(self.DEPENDS_ON_UUID, out['depends_on'])
        self.assertEqual({'qcow2': self.TRANSCODE_UUID}, out['transcodes'])
        self.assertEqual(
            {
                'depends_on': [
                    self._references_from()[0].external_view()],
                'transcode': [
                    self._references_from()[1].external_view()],
            },
            out['references_from'])

    @mock.patch('shakenfist.schema.object_reference.request_namespace',
                return_value='testns')
    @mock.patch('shakenfist.blob.request_namespace', return_value='testns')
    @mock.patch('shakenfist.mariadb.get_references_to', return_value=[])
    @mock.patch('shakenfist.mariadb.get_references_from', return_value=[])
    @mock.patch('shakenfist.mariadb.count_references_to')
    @mock.patch('shakenfist.mariadb.get_blob_attributes', return_value=None)
    @mock.patch('shakenfist.mariadb.get_valid_checksums',
                return_value={'sha512': 'cafebeef'})
    @mock.patch('shakenfist.mariadb.get_object_metadata', return_value=None)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='created', update_time=1234567890.0))
    @mock.patch('shakenfist.baseobject.get_minimum_object_version',
                return_value=blob.Blob.current_version)
    def test_external_view_raises_on_an_unreadable_count(
            self, mock_get_min, mock_get_state, mock_get_metadata,
            mock_get_checksums, mock_get_blob_attrs, mock_count_refs,
            mock_refs_from, mock_refs_to, mock_req_ns, mock_req_ns_schema):
        # Deliberate, and pinned so it stays deliberate: the view does
        # not catch the failed count, so a blob or artifact show or
        # listing answers 503 during a database outage rather than
        # reporting reference_count: 0 (issue 5181).
        #
        # Zero is the one value a reader acts on -- it is what "this
        # blob is unused" looks like -- so a fabricated zero in an API
        # response is the same defect as a fabricated zero in the
        # reaper, and the reaper is not the only consumer. An absent or
        # null field would also be honest, but it moves the problem to
        # every client which reads the field; a 503 is a failure every
        # client already handles.
        mock_count_refs.side_effect = exceptions.DatabaseUnavailable(
            'lock wait timeout')

        data = BlobData(
            uuid=self.BLOB_UUID,
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version)
        b = blob.Blob(data)

        self.assertRaises(
            exceptions.DatabaseUnavailable, b.external_view)

    def test_artifact_external_view_raises_on_an_unreadable_count(self):
        # The second consumer of the same count, pinned for the same
        # reason: an artifact show or listing reads every index's blob,
        # and a try around that loop would quietly bring the fabricated
        # zero back for one blob in an otherwise good answer.
        from shakenfist.artifact import Artifact

        b = mock.MagicMock()
        type(b).ref_count = mock.PropertyMock(
            side_effect=exceptions.DatabaseUnavailable('lock wait timeout'))

        a = Artifact.__new__(Artifact)
        with mock.patch.object(
                Artifact, 'external_view_without_index', return_value={}), \
                mock.patch.object(
                    Artifact, 'most_recent_index',
                    new_callable=mock.PropertyMock, return_value={}), \
                mock.patch.object(
                    Artifact, 'get_all_indexes',
                    return_value=[{'blob_uuid': self.BLOB_UUID,
                                   'index': 1}]), \
                mock.patch('shakenfist.artifact.blob.Blob.from_db',
                           return_value=b):
            self.assertRaises(
                exceptions.DatabaseUnavailable, a.external_view)

    def test_depends_on_from_references_ignores_other_relationships(self):
        refs = self._references_from()
        self.assertEqual(
            self.DEPENDS_ON_UUID,
            blob.Blob._depends_on_from_references(refs))
        self.assertIsNone(blob.Blob._depends_on_from_references(refs[1:]))
        self.assertIsNone(blob.Blob._depends_on_from_references([]))

    def test_transcodes_from_references_ignores_other_relationships(self):
        refs = self._references_from()
        self.assertEqual(
            {'qcow2': self.TRANSCODE_UUID},
            blob.Blob._transcodes_from_references(refs))
        self.assertEqual(
            {}, blob.Blob._transcodes_from_references(refs[:1]))
        self.assertEqual({}, blob.Blob._transcodes_from_references([]))


class EnsureLocalReportsReplicationTestCase(base.ShakenFistTestCase):
    """ensure_local() says whether it moved the blob.

    The image fetch's usage event tells a blob already on the node from
    one replicated here, and takes that answer from ensure_local() rather
    than re-deriving it, so each of its exits has to give the right one.
    """

    def _blob(self, state=blob.Blob.STATE_CREATED):
        b = mock.MagicMock()
        b.STATE_CREATED = blob.Blob.STATE_CREATED
        b.state.value = state
        b.depends_on = None
        return b

    def _ensure_local(self, b, exists):
        with mock.patch.object(blob.Blob, 'filepath',
                               return_value='/nonexistent/blob'), \
                mock.patch('shakenfist.blob.os.path.exists',
                           side_effect=exists), \
                mock.patch('shakenfist.blob.add_event_multi'), \
                mock.patch('shakenfist.blob.util_concurrency.NodeLock'):
            return blob.Blob.ensure_local(b)

    def test_a_blob_already_here_was_not_replicated(self):
        b = self._blob()
        self.assertIs(False, self._ensure_local(b, lambda p: True))
        b._attempt_transfer.assert_not_called()

    def test_a_transferred_blob_was_replicated(self):
        b = self._blob()
        self.assertIs(True, self._ensure_local(b, lambda p: False))
        b._attempt_transfer.assert_called_once()

    def test_a_blob_which_arrived_under_the_lock_was_not_replicated(self):
        # Absent on both checks before the lock, present inside it:
        # another caller's transfer moved it, not this one.
        answers = iter([False, False, False, True])
        b = self._blob()
        self.assertIs(
            False, self._ensure_local(b, lambda p: next(answers)))
        b._attempt_transfer.assert_not_called()

    def test_a_blob_not_yet_created_was_not_replicated(self):
        b = self._blob(state='initial')
        self.assertIs(False, self._ensure_local(b, lambda p: False))
        b._attempt_transfer.assert_not_called()


class BlobPathHelpersTestCase(base.ShakenFistTestCase):
    """Asking where a blob lives must not create anything.

    filedir() used to run os.makedirs() as it computed the path, so every
    caller which only wanted to know whether a blob was present left a
    shard directory behind -- including for a uuid which was never a uuid,
    because str(None)[0:2] is 'No' and the cleaner's recovery loop asked
    for one. The empty /srv/shakenfist/blobs/No that produced is what
    tripped the nightly layout check (issue 5295).
    """

    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        patch = mock.patch.object(
            blob, 'config', FakeConfig(STORAGE_PATH=self.tempdir.name))
        patch.start()
        self.addCleanup(patch.stop)

    def _shards(self):
        blobs = os.path.join(self.tempdir.name, 'blobs')
        if not os.path.exists(blobs):
            return []
        return sorted(os.listdir(blobs))

    def test_filedir_creates_nothing(self):
        expected = os.path.join(self.tempdir.name, 'blobs', 'ab')
        self.assertEqual(
            expected, blob.Blob.filedir('abcdef01-2345-4678-89ab-cdef01234567'))
        self.assertEqual([], self._shards())

    def test_filepath_creates_nothing(self):
        blob.Blob.filepath('abcdef01-2345-4678-89ab-cdef01234567')
        self.assertEqual([], self._shards())

    def test_a_uuid_which_is_not_a_uuid_leaves_no_mark(self):
        # The None here is what instance_blob_usage() used to hand the
        # cleaner for a blank data disk.
        self.assertEqual(
            os.path.join(self.tempdir.name, 'blobs', 'No', 'None'),
            blob.Blob.filepath(None))
        self.assertEqual([], self._shards())

    def test_ensure_filedir_provisions(self):
        expected = os.path.join(self.tempdir.name, 'blobs', 'ab')
        self.assertEqual(
            expected,
            blob.Blob.ensure_filedir('abcdef01-2345-4678-89ab-cdef01234567'))
        self.assertTrue(os.path.isdir(expected))
        self.assertEqual(['ab'], self._shards())

    def test_ensure_filedir_is_idempotent(self):
        blob.Blob.ensure_filedir('abcdef01-2345-4678-89ab-cdef01234567')
        blob.Blob.ensure_filedir('abcdef01-2345-4678-89ab-cdef01234567')
        self.assertEqual(['ab'], self._shards())

    def test_ensure_filepath_provisions_and_names_the_file(self):
        path = blob.Blob.ensure_filepath(
            'abcdef01-2345-4678-89ab-cdef01234567')
        self.assertEqual(
            os.path.join(self.tempdir.name, 'blobs', 'ab',
                         'abcdef01-2345-4678-89ab-cdef01234567'),
            path)
        self.assertTrue(os.path.isdir(os.path.dirname(path)))
        self.assertFalse(os.path.exists(path))

    def test_the_two_agree_on_the_path(self):
        """The provisioning pair must name what the pure pair names.

        Two spellings of the same path is how a writer and a reader come
        to disagree about where a blob is.
        """
        blob_uuid = 'abcdef01-2345-4678-89ab-cdef01234567'
        self.assertEqual(
            blob.Blob.filedir(blob_uuid), blob.Blob.ensure_filedir(blob_uuid))
        self.assertEqual(
            blob.Blob.filepath(blob_uuid),
            blob.Blob.ensure_filepath(blob_uuid))


class _TransferAttempted(Exception):
    """Raised where a transfer row would be written, to stop the test."""


class AttemptTransferSourceTestCase(base.ShakenFistTestCase):
    """A blob is fetched only from a node whose transfers daemon is running.

    A stopped node keeps its BLOB_LOCATION rows and has no daemon to answer
    on the transfer socket, and 'stopping' and 'stopped' are in neither
    Node.ACTIVE_STATES nor Node.INACTIVE_STATES, so neither set says which
    locations are usable.
    """

    BLOB_UUID = '3f1c8b7e-5a2d-4c9e-8b61-2d7e4f9a0c33'

    def _blob(self):
        return blob.Blob(BlobData(
            uuid=self.BLOB_UUID,
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version))

    def _node(self, fqdn, node_state, transfers_state):
        n = mock.MagicMock()
        n.fqdn = fqdn
        n.state = mock.MagicMock(value=node_state)
        n.get_daemon_state.return_value = mock.MagicMock(
            value=transfers_state)
        return n

    def _run(self, locations, nodes):
        """nodes maps an fqdn to the node the database would return."""
        b = self._blob()
        written = []

        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        partial = os.path.join(tempdir.name, 'blob.partial')

        def record_transfer(transfer):
            written.append(transfer)
            raise _TransferAttempted()

        def fake_from_db(node_name, suppress_failure_audit=False):
            return nodes.get(node_name)

        def fake_nodes(filters, prefilter=None, namespace=None):
            # Answered from the node states, the way the iterator answers,
            # so an unknown prefilter is refused rather than treated as a
            # wildcard.
            if prefilter == 'active':
                wanted = blob.Node.ACTIVE_STATES
            elif prefilter == 'inactive':
                wanted = blob.Node.INACTIVE_STATES
            else:
                raise exceptions.InvalidObjectPrefilter(prefilter)
            return [n for n in nodes.values()
                    if n is not None and n.state.value in wanted]

        with mock.patch.object(
                blob.Blob, 'locations', new_callable=mock.PropertyMock,
                return_value=list(locations)), \
                mock.patch.object(blob.Node, 'from_db',
                                  side_effect=fake_from_db), \
                mock.patch('shakenfist.blob.Nodes',
                           side_effect=fake_nodes), \
                mock.patch.object(blob.Blob, 'ensure_filedir'), \
                mock.patch('shakenfist.blob.random.shuffle'), \
                mock.patch('shakenfist.blob.add_event_multi') as events, \
                mock.patch('shakenfist.blob.mariadb.create_blob_transfer',
                           side_effect=record_transfer):
            try:
                b._attempt_transfer([], partial, partial + '.full')
            except Exception as e:
                return e, events, written, partial
            return None, events, written, partial

    def test_a_stopped_source_is_not_a_source(self):
        raised, events, written, partial = self._run(
            ['sf-4'], {'sf-4': self._node('sf-4', 'stopped', None)})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertIn('no online sources', str(raised))
        self.assertEqual([], written)
        self.assertIn(
            'there are no online sources for this blob',
            [c[0][2] for c in events.call_args_list])

        # The refusal happens before the file is created, so it does not
        # leave a zero byte .partial behind for ensure_local() to read as
        # a download in progress.
        self.assertFalse(os.path.exists(partial))

    def test_a_degraded_node_whose_transfers_daemon_runs_is_used(self):
        raised, events, written, partial = self._run(
            ['sf-7'], {'sf-7': self._node('sf-7', 'degraded', 'daemon-running')})
        self.assertIsInstance(raised, _TransferAttempted)
        self.assertEqual('sf-7', written[0].source_node)

    def test_an_online_source_beside_a_stopped_one_is_used(self):
        raised, events, written, partial = self._run(
            ['sf-4', 'sf-6'], {
                'sf-4': self._node('sf-4', 'stopped', None),
                'sf-6': self._node('sf-6', 'created', 'daemon-running')})
        self.assertIsInstance(raised, _TransferAttempted)
        self.assertEqual('sf-6', written[0].source_node)

    def test_a_node_which_has_not_checked_in_is_not_a_source(self):
        raised, events, written, partial = self._run(
            ['sf-9'], {'sf-9': self._node('sf-9', 'initial', None)})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertEqual([], written)

    def test_a_location_naming_a_node_which_is_gone_is_not_a_source(self):
        raised, events, written, partial = self._run(['sf-2'], {})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertEqual([], written)
