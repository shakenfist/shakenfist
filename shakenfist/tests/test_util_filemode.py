# Copyright 2026 Michael Still and contributors
"""Tests for the file mode parser the agent put path reads a mode with.

The reason this function exists is that a digit string used to be read
base ten, in two places, while the API published it as "numeric" and the
agent applied whatever number arrived -- so a caller who sent what chmod
takes got something else. The octal cases below are therefore the
contract, not an implementation detail, and the decimal st_mode spelling
which used to be accepted is asserted as refused.
"""

from shakenfist.tests import base
from shakenfist.util import filemode as util_filemode


class ParseModeTestCase(base.ShakenFistTestCase):
    def test_digits_are_octal(self):
        # The case the whole function is for. Base ten made this 0o1204,
        # which is the sticky bit plus permissions nobody asked for.
        self.assertEqual(0o644, util_filemode.parse_mode('644'))

    def test_digits_are_octal_for_every_common_spelling(self):
        for spelling, expected in (('755', 0o755), ('600', 0o600),
                                   ('777', 0o777), ('4755', 0o4755)):
            self.assertEqual(
                expected, util_filemode.parse_mode(spelling), spelling)

    def test_an_explicit_octal_prefix_is_accepted(self):
        # A caller writing Python or C reaches for the prefix, and the
        # shell spelling carries a bare leading zero.
        self.assertEqual(0o644, util_filemode.parse_mode('0o644'))
        self.assertEqual(0o644, util_filemode.parse_mode('0O644'))
        self.assertEqual(0o644, util_filemode.parse_mode('0644'))

    def test_surrounding_whitespace_is_ignored(self):
        # int() has always allowed it, so a caller who trimmed nothing
        # is not newly refused.
        self.assertEqual(0o644, util_filemode.parse_mode('  644  '))

    def test_zero_is_a_mode(self):
        # Both parses used to treat a resolved zero as a failure to
        # decode, so a caller who asked for no permissions at all was
        # told nothing and got no chmod.
        self.assertEqual(0, util_filemode.parse_mode('000'))
        self.assertEqual(0, util_filemode.parse_mode('0'))

    def test_symbolic_modes_still_parse(self):
        self.assertEqual(0o444, util_filemode.parse_mode('ugo+r'))
        self.assertEqual(0o555, util_filemode.parse_mode('ugo+rx'))
        self.assertEqual(0o644, util_filemode.parse_mode('u=rw,go=r'))

    def test_a_number_is_already_numeric(self):
        # Only reachable with API_VALIDATION_MODE at warn or off, where
        # the declaration's string type is not enforced. int() accepted
        # a number here before, so it still does.
        self.assertEqual(0o644, util_filemode.parse_mode(420))
        self.assertEqual(0o644, util_filemode.parse_mode(420.0))

    def test_a_decimal_st_mode_is_refused(self):
        # str(os.stat(path).st_mode) -- the spelling which reached this
        # code from the API client and happened to work while a digit
        # string meant base ten. It is not an octal mode, and it is
        # eight digits of something else, so say so rather than guess.
        self.assertRaises(ValueError, util_filemode.parse_mode, '33188')

    def test_non_octal_digits_are_refused(self):
        for spelling in ('999', '648', '-1', '12345', '100644'):
            self.assertRaises(
                ValueError, util_filemode.parse_mode, spelling)

    def test_a_mode_above_the_permission_bits_is_refused(self):
        # A twelve bit field, so there is nothing above 0o7777 to ask
        # for -- and the agent's mode field is an int32, which a long
        # digit string used to overflow on its way to the wire.
        self.assertRaises(ValueError, util_filemode.parse_mode, 33188)
        self.assertRaises(
            ValueError, util_filemode.parse_mode, 99999999999999)

    def test_nonsense_is_refused_rather_than_resolving_to_zero(self):
        # symbolicmode returns zero for a string it recognised nothing
        # in, which the dispatcher used to drop with an event and no
        # answer to the caller.
        for spelling in ('nonsense', '', 'a-rwx'):
            self.assertRaises(
                ValueError, util_filemode.parse_mode, spelling)

    def test_a_non_string_is_refused_rather_than_faulting(self):
        # An omitted mode arrives as None with validation rolled back,
        # and used to raise TypeError out of int() (issue 4195).
        for value in (None, [], {}, True):
            self.assertRaises(ValueError, util_filemode.parse_mode, value)
