# Copyright 2026 Michael Still and contributors
#
# A negative max_versions is silently destructive rather than merely
# meaningless: delete_old_versions() tests len(indexes) > max, which a
# negative makes always true, and then slices [:-max], so every
# subsequent add_index() drops the oldest surviving version.
#
# The check used to live in ArtifactMaxVersionsEndpoint.post() alone,
# which closed one of three routes writing the attribute -- label
# create and instance snapshot both reach Artifact.new() and then the
# setter with whatever the caller sent. It now lives beside the setter,
# so every writer inherits it whether or not it ever sees a request
# body, and the endpoints translate the refusal into a 400.

from unittest import mock

from shakenfist import exceptions
from shakenfist.artifact import Artifact
from shakenfist.artifact import validated_max_versions
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


class ValidatedMaxVersionsTestCase(base.ShakenFistTestCase):
    def test_a_whole_number_of_versions_is_accepted(self):
        # Zero is legal and means "the configured default", which is
        # what the getter substitutes.
        for value in (0, 1, 2, '3', 100):
            with self.subTest(value=value):
                self.assertEqual(int(value), validated_max_versions(value))

    def test_a_negative_is_refused(self):
        for value in (-1, -100, '-1'):
            with self.subTest(value=value):
                self.assertRaises(
                    exceptions.InvalidMaxVersions,
                    validated_max_versions, value)

    def test_an_unparsable_value_is_refused(self):
        # int() raises TypeError rather than ValueError for a list or a
        # dict, and a body value reaches here unfiltered, so this path
        # used to serve a 500.
        for value in (['two'], {'two': 2}, 'two', None):
            with self.subTest(value=value):
                self.assertRaises(
                    exceptions.InvalidMaxVersions,
                    validated_max_versions, value)


class MaxVersionsSetterTestCase(base.ShakenFistTestCase):
    """The guard is inherited by every writer, not just the endpoints.

    Asserted against the setter rather than against a route because
    the setter is what all three routes reach, and because a fourth
    caller written later gets the same refusal without anybody having
    to remember to add a check to it.
    """

    @mock.patch('shakenfist.artifact.Artifact.delete_old_versions')
    @mock.patch('shakenfist.artifact.Artifact._update_attributes')
    def _set(self, value, mock_update, mock_delete):
        a = Artifact({
            'uuid': 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
            'version': Artifact.current_version,
            'artifact_type': Artifact.TYPE_LABEL,
            'source_url': 'sf://label/system/thing',
            'name': 'thing',
            'namespace': 'system'
            })
        a.max_versions = value
        return mock_update, mock_delete

    def test_a_negative_never_reaches_the_database(self):
        self.assertRaises(exceptions.InvalidMaxVersions, self._set, -1)

    def test_a_valid_value_is_written(self):
        # The control: without it the refusal above could be a setter
        # which no longer writes anything at all.
        mock_update, mock_delete = self._set(4)
        mock_update.assert_called_once_with(max_versions=4)
        mock_delete.assert_called_once_with()


class RetentionSparesVersionsAnInstanceUsesTestCase(base.ShakenFistTestCase):
    """Retention must not evict a version an instance still boots from.

    An instance's qcow2 disk chains to the blob of the image version it was
    created from. Deleting that blob changes nothing while qemu holds the
    file open, and makes the instance unbootable the next time its domain
    stops -- three CI nodes were lost this way on 2026-12-19 (issue 5352).
    """

    def _artifact(self, max_versions):
        a = Artifact({
            'uuid': 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
            'version': Artifact.current_version,
            'artifact_type': Artifact.TYPE_LABEL,
            'source_url': 'sf://label/system/thing',
            'name': 'thing',
            'namespace': 'system'
        })
        # The max_versions getter reads the attributes row from MariaDB.
        # What these tests are about is what retention does with the index
        # list, so supply the row rather than a database.
        a._Artifact__attributes = mock.Mock(max_versions=max_versions)
        a._Artifact__attributes_loaded = True
        return a

    def _indexes(self, count):
        return [
            {'index': i, 'blob_uuid': f'blob-{i}'}
            for i in range(1, count + 1)]

    def _refs(self, in_use):
        def get_references_to(target_type, target_uuid, relationship=None):
            if str(target_uuid) in in_use:
                return [mock.Mock(source_object_type=ObjectType.INSTANCE)]
            return []
        return get_references_to

    @mock.patch('shakenfist.artifact.mariadb.get_references_to')
    @mock.patch('shakenfist.artifact.Artifact.update_billing')
    @mock.patch('shakenfist.artifact.Artifact.del_index')
    @mock.patch('shakenfist.artifact.Artifact.get_all_indexes')
    def test_a_version_an_instance_uses_is_kept(
            self, mock_indexes, mock_del, mock_billing, mock_refs):
        mock_indexes.return_value = self._indexes(4)
        mock_refs.side_effect = self._refs({'blob-1'})

        self._artifact(3).delete_old_versions()

        # Version 1 is the only one outside the newest three, and an
        # instance still uses it, so nothing is evicted at all.
        mock_del.assert_not_called()
        mock_billing.assert_not_called()

    @mock.patch('shakenfist.artifact.mariadb.get_references_to')
    @mock.patch('shakenfist.artifact.Artifact.update_billing')
    @mock.patch('shakenfist.artifact.Artifact.del_index')
    @mock.patch('shakenfist.artifact.Artifact.get_all_indexes')
    def test_the_other_old_versions_are_still_evicted(
            self, mock_indexes, mock_del, mock_billing, mock_refs):
        mock_indexes.return_value = self._indexes(5)
        mock_refs.side_effect = self._refs({'blob-1'})

        self._artifact(3).delete_old_versions()

        # Versions 1 and 2 are outside the newest three; 1 is in use.
        self.assertEqual(
            [mock.call(2, update_billing=False)], mock_del.call_args_list)
        mock_billing.assert_called_once_with()

    @mock.patch('shakenfist.artifact.mariadb.get_references_to')
    @mock.patch('shakenfist.artifact.Artifact.update_billing')
    @mock.patch('shakenfist.artifact.Artifact.del_index')
    @mock.patch('shakenfist.artifact.Artifact.get_all_indexes')
    def test_the_control_an_unreferenced_version_is_evicted(
            self, mock_indexes, mock_del, mock_billing, mock_refs):
        mock_indexes.return_value = self._indexes(4)
        mock_refs.side_effect = self._refs(set())

        self._artifact(3).delete_old_versions()

        self.assertEqual(
            [mock.call(1, update_billing=False)], mock_del.call_args_list)
        mock_billing.assert_called_once_with()
