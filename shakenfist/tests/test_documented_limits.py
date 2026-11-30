# Copyright 2026 Michael Still and contributors

"""Pin the documented trusted issuer field lengths to the columns.

Issue #5144, from the push audit of PLAN-oidc-authentication: the
operator guide and the API reference each restated a length limit the
code can answer for, and both went stale when the columns were widened
to 1024 characters. The widening landed with the fix to issue 4901 --
outside the merges either page belonged to -- so nobody went back to
them, and the operator guide said "255 characters, which is what their
columns hold" of three fields holding 1024.

A number copied into prose cannot be kept right by review, because the
change that falsifies it is somewhere else entirely. So derive it: for
every field whose limit either page states, the stated number must
equal stored_max_length() of that field's column, which is the same
helper _stored_limit() validates request bodies against.

Every pair in DOCUMENTED_LIMITS must be found. A regex that stops
matching -- the phrase reworded, the row deleted, the table restructured
-- would otherwise make this test quietly vacuous, which is the worst
outcome a consistency check can have.
"""

import os
import re

from shakenfist.schema.sqlalchemy import stored_max_length
from shakenfist.schema.trusted_issuer_attributes import (
    TrustedIssuerAttributesData)
from shakenfist.schema.trusted_issuer_data import TrustedIssuerData
from shakenfist.tests import base


#: Which model owns each field. The issuer's name is on the object
#: itself because rules reference an issuer by it; everything else an
#: operator configures is a mutable attribute.
FIELD_MODELS = {
    'name': TrustedIssuerData,
    'issuer_url': TrustedIssuerAttributesData,
    'jwks_uri': TrustedIssuerAttributesData,
    'audience': TrustedIssuerAttributesData,
    'client_id': TrustedIssuerAttributesData,
    'oidc_scopes': TrustedIssuerAttributesData,
}

#: Documentation file to the fields whose limit it states. A file is
#: not required to state every field's limit -- the API reference's
#: issuer name row says only that it is unique -- but a field listed
#: here must be found with a limit, or the assertion is vacuous.
DOCUMENTED_LIMITS = {
    os.path.join('operator_guide', 'authentication.md'): (
        'name', 'issuer_url', 'jwks_uri', 'audience', 'client_id',
        'oidc_scopes'),
    os.path.join('developer_guide', 'api_reference',
                 'authentication.md'): (
        'issuer_url', 'jwks_uri', 'audience', 'client_id', 'oidc_scopes'),
}

#: The documented limit, in a markdown table row for one field. Both
#: pages write it as "Up to N characters" in the row's notes cell.
_LIMIT = re.compile(r'\bUp to (\d+) characters\b')


def _docs_root():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    return os.path.join(root, 'docs')


def _row_limits(path, field):
    """Every limit stated in a table row for this field, in order."""
    prefix = f'| `{field}` |'
    out = []
    with open(path) as f:
        for line in f:
            if line.startswith(prefix):
                out.extend(int(m) for m in _LIMIT.findall(line))
    return out


class DocumentedLimitTestCase(base.ShakenFistTestCase):
    def test_documented_issuer_limits_match_the_columns(self):
        for relative, fields in DOCUMENTED_LIMITS.items():
            path = os.path.join(_docs_root(), relative)
            self.assertTrue(
                os.path.exists(path),
                f'{relative} has moved; this test no longer reads it')

            for field in fields:
                stated = _row_limits(path, field)
                self.assertEqual(
                    1, len(stated),
                    f'{relative} should state {field}\'s length limit '
                    f'exactly once in its table row, found {stated}. '
                    'Either the row or the phrasing this test looks for '
                    'has changed.')
                self.assertEqual(
                    stored_max_length(FIELD_MODELS[field], field),
                    stated[0],
                    f'{relative} documents {field} as {stated[0]} '
                    'characters, which is not what its column holds')

    def test_every_documented_field_has_a_column_limit(self):
        # A field whose column has no limit at all cannot be checked
        # above, and would pass vacuously if stored_max_length() started
        # returning None for it.
        for field, model in FIELD_MODELS.items():
            self.assertIsNotNone(
                stored_max_length(model, field),
                f'{field} no longer has a stored length limit')
