# Copyright 2026 Michael Still and contributors
#
# An artifact deliberately sits above its max_versions while healthy
# instances use the surplus versions (issues 5326 and 5352), and the
# REST API said nothing about it. The field which looked like it
# should explain the discrepancy said the opposite: such a version is
# held by the artifact index alone, which eviction drops as soon as a
# newer version lands, so it reads reference_count: 0 while instances
# run on it -- and an operator reading that forces the cleanup, which
# is the one action that causes harm (issue 5379).
#
# There are three ways to be above the maximum, not two: instances
# need the surplus, or the usage answer could not be trusted, and
# those call for different responses.

from unittest import mock

from shakenfist import artifact
from shakenfist import exceptions
from shakenfist.artifact import Artifact
from shakenfist.tests import base


class VersionRetentionTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_usage = mock.patch(
            'shakenfist.instance.instance_blob_usage').start()
        self.mock_healthy = mock.patch(
            'shakenfist.artifact.mariadb.get_objects_by_state').start()
        self.addCleanup(mock.patch.stopall)

    def _artifact(self, max_versions, index_count):
        a = Artifact({
            'uuid': 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
            'version': Artifact.current_version,
            'artifact_type': Artifact.TYPE_LABEL,
            'source_url': 'sf://label/system/thing',
            'name': 'thing',
            'namespace': 'system'
        })
        # The max_versions getter reads the attributes row from MariaDB,
        # and these tests are about what retention does with the index
        # list, so supply the row rather than a database.
        a._Artifact__attributes = mock.Mock(max_versions=max_versions)
        a._Artifact__attributes_loaded = True

        mock.patch.object(
            Artifact, 'get_all_indexes',
            return_value=[{'index': i, 'blob_uuid': f'blob-{i}'}
                          for i in range(1, index_count + 1)]).start()
        return a

    def test_an_artifact_at_its_maximum_names_the_current_version(self):
        # The control. Nothing is surplus, so the only distinction drawn
        # is the one between the version resolve_to_blob() hands out and
        # the versions kept behind it -- and no instance walk is paid
        # for, which is what makes this cheap enough to render in a
        # listing.
        retention = self._artifact(3, 3).version_retention()

        self.assertEqual(
            {1: {'retention': artifact.RETENTION_WITHIN_LIMIT},
             2: {'retention': artifact.RETENTION_WITHIN_LIMIT},
             3: {'retention': artifact.RETENTION_CURRENT}},
            retention)
        self.mock_usage.assert_not_called()
        self.mock_healthy.assert_not_called()

    def test_a_version_an_instance_uses_is_named_as_such(self):
        # The incident shape: four versions against a maximum of three,
        # because instance-1 boots from the oldest.
        self.mock_usage.return_value = {'blob-1': ['instance-1']}

        retention = self._artifact(3, 4).version_retention()

        self.assertEqual(
            {'retention': artifact.RETENTION_IN_USE,
             'retained_by': ['instance-1']},
            retention[1])
        self.assertEqual(
            artifact.RETENTION_CURRENT, retention[4]['retention'])

    def test_a_surplus_version_nothing_uses_is_evictable(self):
        # Reachable because the previous eviction pass could not read
        # the usage map and this read can. It is not 'undetermined': we
        # know nothing needs it, and the next pass will take it.
        self.mock_usage.return_value = {'blob-4': ['instance-1']}

        retention = self._artifact(3, 4).version_retention()

        self.assertEqual(
            {'retention': artifact.RETENTION_EVICTABLE}, retention[1])

    def test_an_unreadable_usage_map_is_undetermined(self):
        # Over the maximum because the answer could not be trusted, not
        # because anything is known to need the version (issue 5181).
        self.mock_usage.side_effect = exceptions.DatabaseUnavailable('nope')

        retention = self._artifact(3, 4).version_retention()

        self.assertEqual(
            artifact.RETENTION_UNDETERMINED, retention[1]['retention'])
        self.assertIn('nope', retention[1]['reason'])

    def test_an_empty_usage_map_with_healthy_instances_is_undetermined(self):
        # A failed query through a direct connection comes back as an
        # empty walk rather than an exception, so an empty map is only
        # believable when there is no healthy instance to have missed.
        self.mock_usage.return_value = {}
        self.mock_healthy.return_value = ['instance-1']

        retention = self._artifact(3, 4).version_retention()

        self.assertEqual(
            artifact.RETENTION_UNDETERMINED, retention[1]['retention'])

    def test_an_unreadable_instance_list_is_undetermined(self):
        # get_objects_by_state() returns None for a query which failed,
        # as distinct from [] for one which matched nothing, so the
        # empty map cannot be believed either.
        self.mock_usage.return_value = {}
        self.mock_healthy.return_value = None

        retention = self._artifact(3, 4).version_retention()

        self.assertEqual(
            artifact.RETENTION_UNDETERMINED, retention[1]['retention'])

    def test_an_empty_usage_map_without_healthy_instances_is_believed(self):
        self.mock_usage.return_value = {}
        self.mock_healthy.return_value = []

        retention = self._artifact(3, 4).version_retention()

        self.assertEqual(
            {'retention': artifact.RETENTION_EVICTABLE}, retention[1])

    def test_a_caller_supplied_usage_map_is_not_re_read(self):
        # The listing endpoint walks the instances once for every
        # artifact it renders, so a per-artifact walk here would undo
        # issue 3876's fix.
        retention = self._artifact(3, 4).version_retention(
            usage={'blob-1': ['instance-1']})

        self.assertEqual(
            artifact.RETENTION_IN_USE, retention[1]['retention'])
        self.mock_usage.assert_not_called()

    def test_an_artifact_with_no_versions_classifies_nothing(self):
        self.assertEqual({}, self._artifact(3, 0).version_retention())


class RetentionInTheExternalViewTestCase(base.ShakenFistTestCase):
    """The reason travels with the version it explains.

    Rendered beside reference_count rather than anywhere else, because
    the pair is the whole point: a retained version reads zero there
    while healthy instances run on it.
    """

    def setUp(self):
        super().setUp()
        self.mock_usage = mock.patch(
            'shakenfist.instance.instance_blob_usage').start()
        mock.patch(
            'shakenfist.artifact.mariadb.get_objects_by_state').start()
        mock.patch.object(
            Artifact, 'external_view_without_index', return_value={}).start()
        mock.patch.object(
            Artifact, 'most_recent_index', new_callable=mock.PropertyMock,
            return_value={'index': 4, 'blob_uuid': 'blob-4'}).start()
        mock.patch.object(
            Artifact, 'get_all_indexes',
            return_value=[{'index': i, 'blob_uuid': f'blob-{i}'}
                          for i in range(1, 5)]).start()
        mock.patch(
            'shakenfist.artifact.blob.Blob.from_db',
            side_effect=self._blob).start()
        mock.patch(
            'shakenfist.artifact.mariadb.get_references_to',
            return_value=[]).start()
        mock.patch(
            'shakenfist.artifact.mariadb.get_references_from',
            return_value=[]).start()
        mock.patch(
            'shakenfist.schema.object_reference.request_namespace',
            return_value='system').start()
        self.addCleanup(mock.patch.stopall)

    def _blob(self, blob_uuid, **kwargs):
        # ref_count zero throughout: the version an instance pins is
        # referenced by nothing once a newer version lands.
        return mock.Mock(size=100, ref_count=0, depends_on=None)

    def _artifact(self):
        a = Artifact({
            'uuid': 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
            'version': Artifact.current_version,
            'artifact_type': Artifact.TYPE_IMAGE,
            'source_url': 'debian:11',
            'name': None,
            'namespace': 'system'
        })
        a._Artifact__attributes = mock.Mock(max_versions=3)
        a._Artifact__attributes_loaded = True
        return a

    def test_every_version_says_why_it_is_here(self):
        self.mock_usage.return_value = {'blob-1': ['instance-1']}

        blobs = self._artifact().external_view()['blobs']

        self.assertEqual(
            [artifact.RETENTION_IN_USE, artifact.RETENTION_WITHIN_LIMIT,
             artifact.RETENTION_WITHIN_LIMIT, artifact.RETENTION_CURRENT],
            [blobs[i]['retention'] for i in (1, 2, 3, 4)])
        self.assertEqual(['instance-1'], blobs[1]['retained_by'])
        # The field which used to be the only answer, and which still
        # says the opposite of what is true for this version.
        self.assertEqual(0, blobs[1]['reference_count'])

    def test_an_unreadable_answer_is_not_rendered_as_in_use(self):
        self.mock_usage.side_effect = exceptions.DatabaseUnavailable('nope')

        blobs = self._artifact().external_view()['blobs']

        self.assertEqual(
            artifact.RETENTION_UNDETERMINED, blobs[1]['retention'])
        self.assertNotIn('retained_by', blobs[1])

    def test_a_caller_supplied_usage_map_is_used(self):
        blobs = self._artifact().external_view(
            usage={'blob-1': ['instance-1']})['blobs']

        self.assertEqual(artifact.RETENTION_IN_USE, blobs[1]['retention'])
        self.mock_usage.assert_not_called()
