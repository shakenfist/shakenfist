from shakenfist import constants
from shakenfist import exceptions
from shakenfist.namespace import Namespace
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class NamespaceNameGuardTestCase(base.ShakenFistTestCase):
    """A name which is not safe to render cannot enter the database.

    The create handler has refused one since issue #4250, but it is one
    route and the renderer has to cope with whatever the database holds,
    including a name written before that guard existed (issue 5481). So
    the writer refuses as well, and these pin which side of the line
    each case falls on.
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def test_a_conformant_name_is_created(self):
        ns = Namespace.new('a-conformant_Name9')
        self.assertEqual('a-conformant_Name9', ns.uuid)

    def test_the_longest_conformant_name_is_created(self):
        name = 'n' * constants.NAMESPACE_NAME_MAX_LENGTH
        self.assertEqual(name, Namespace.new(name).uuid)

    def test_a_name_which_could_inject_configuration_is_refused(self):
        for name in ('inject\nlog-queries', 'has space', 'has,comma',
                     'has/slash', 'has#hash', 'has.dot',
                     'n' * (constants.NAMESPACE_NAME_MAX_LENGTH + 1), ''):
            self.assertRaises(
                exceptions.InvalidNamespaceName, Namespace.new, name)
            self.assertIsNone(
                Namespace.from_db(name, suppress_failure_audit=True),
                'a refused namespace name reached the database: %r' % name)

    def test_a_name_which_is_not_a_string_is_refused(self):
        self.assertRaises(exceptions.InvalidNamespaceName, Namespace.new, 7)

    def test_a_namespace_which_already_has_such_a_name_still_loads(self):
        # The guard sits after the lookup deliberately: a cluster which
        # already holds one of these has to be able to read it, or the
        # namespace could never be deleted. Written past Namespace.new()
        # because that is the only way such a row can exist now.
        Namespace._db_create(
            'legacy\nname',
            {'uuid': 'legacy\nname', 'version': Namespace.current_version})

        ns = Namespace.from_db('legacy\nname')
        self.assertIsNotNone(ns)
        self.assertEqual('legacy\nname', ns.uuid)
        self.assertEqual('legacy\nname', Namespace.new('legacy\nname').uuid)
