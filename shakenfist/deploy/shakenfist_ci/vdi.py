# Copyright 2026 Michael Still and contributors
"""What the VDI console tests share.

test_vdi_console_file.py, test_vdi_tokens.py,
test_vdi_kerbside_exchange.py and test_vdi_kerbside_scrape.py all create
a minimal SPICE instance, parse virt-viewer (.vv) files, decide whether a
Kerbside console proxy is there to test, or need to know what a Kerbside
scrape asks a cluster for. Those live here, once, on a base class the
test classes derive from. It has no test methods, and it is outside
cluster-ci.conf's test path, so stestr never runs it on its own.
"""

import configparser
import email.utils
import json
import os
import re
import urllib.parse

import jwt
import yaml
from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


# The collection task which mints the "kerbside" system key, relative to this
# suite. A suite running out of the checkout can read the scopes the deploy
# passes rather than keep a copy of them; see deploy_kerbside_scopes().
KERBSIDE_CREDENTIALS_TASKS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'collection', 'roles', 'node', 'tasks', 'kerbside_credentials.yml')


def deploy_kerbside_scopes(tasks_path=None):
    """The scopes the deploy mints the "kerbside" system key with.

    Read out of the ansible task which mints it, which is the only place
    that list exists: shakenfist/tests/test_kerbside_scopes.py reads the
    same file to pin it against what the scraped endpoints require, so
    neither this nor that is a copy of the other.

    Returns None when the role is not beside this suite, which is a
    suite running from an installed wheel rather than from a checkout,
    and an empty list when the task is there but passes no --scope --
    which records no scopes at all, the historical wildcard. A fallback
    copy of the scopes is deliberately not kept: a second copy is the
    drift this reads the file to avoid.
    """
    path = tasks_path or KERBSIDE_CREDENTIALS_TASKS
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        tasks = yaml.safe_load(f)
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        command = str(task.get('ansible.builtin.command') or '')
        if 'bootstrap-system-key' in command and 'kerbside' in command:
            return re.findall(r'--scope\s+(\S+)', command)
    return []


# The requests one Kerbside scrape of a Shaken Fist cluster makes, as
# (method, path, body). They are the whole of what kerbside/sources/
# shakenfist.py asks a cluster for: get_cluster_cacert(),
# get_vdi_token_public_keys(), get_nodes() and get_instances().
#
# This is the live half of the scope contract. shakenfist/tests/
# test_kerbside_scopes.py derives what the scrape credential must hold from
# the endpoint classes behind these paths, and
# shakenfist/tests/tools/test_ci_kerbside_scrape.py holds this list against that
# one, so the scrape this suite performs and the scrape that test models
# cannot name different endpoints.
KERBSIDE_SCRAPE_REQUESTS = (
    ('GET', '/admin/cacert', None),
    ('GET', '/admin/vditokenpubkey', None),
    ('GET', '/nodes', None),
    # Cluster wide, which is what makes every namespace's consoles reachable
    # through one source, and what cluster-admin plus instance.read has to
    # cover. "all" is a declared parameter of the listing, sent in the body
    # the way the shipped client sends a GET's parameters.
    ('GET', '/instances', {'all': True}),
)


# Shaken Fist allocates every console port of an instance from this range,
# inclusive (Instance._allocate_console_port() in shakenfist/instance.py). A
# port in it is a hypervisor's port, so a .vv which claims to name a proxy
# must not carry one.
CONSOLE_PORT_MIN = 30000
CONSOLE_PORT_MAX = 50000


# A line configparser reads as the password key, in any section: leading
# whitespace, which it strips, the key in any case, since it lowercases keys,
# and any horizontal whitespace before the '='. The rest of the line is the
# value, up to but not including the line ending, so CRLF input keeps its CR.
VV_PASSWORD_LINE = re.compile(r'(?mi)^([ \t]*)password[ \t]*=[^\r\n]*')
VV_WITHHELD = '<.vv file withheld: a password survived redaction>'


def _vv_parser():
    """The parser a .vv file is read with, here and in _parse_vv.

    Values are taken literally: no interpolation, and only '=' delimits,
    since the ca and host-subject values carry ':' and ','.
    """
    return configparser.ConfigParser(delimiters=('=',), interpolation=None)


def redact_vv(vv_text):
    """A .vv file with its password removed, for the test log.

    The password is a live console credential: Kerbside's for a minute, a
    hypervisor's for as long as the instance keeps it, and the logs are
    public. Every line configparser would read as the password key is
    replaced, in any section, and then the result is read back with the
    parser _parse_vv uses to prove it: if any section still carries a
    password other than the marker, or the result does not parse, the
    whole file is withheld rather than attached. That is what covers a
    password whose value continues on an indented line, which no line
    match can see. An indented line which merely continues another value
    and happens to look like a password line is redacted too, which costs
    nothing.
    """
    redacted = VV_PASSWORD_LINE.sub(r'\1password=<redacted>', vv_text)
    cp = _vv_parser()
    try:
        cp.read_string(redacted)
    except configparser.Error:
        return VV_WITHHELD
    for section in [cp.default_section] + cp.sections():
        if cp[section].get('password', '<redacted>') != '<redacted>':
            return VV_WITHHELD
    return redacted


# The query parameter the exchange URL carries the console token in
# (instance.py's vdiconsoleproxy endpoint builds
# <KERBSIDE_URL>/sf-console.vv?token=<jwt>).
EXCHANGE_TOKEN_PARAM = 'token'


def _http_date_epoch(value):
    """An HTTP Date header as epoch seconds, or None if unreadable."""
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed.timestamp()


def exchange_token(url):
    """The console token carried by an exchange URL, or None."""
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    values = query.get(EXCHANGE_TOKEN_PARAM) or []
    return values[0] if values else None


def exchange_diagnostics(url, response, material, now):
    """What a refused console token exchange needs on the record.

    Kerbside answers a key set which does not yet contain the minting
    key, a key set which contains the wrong one, and a clock it does not
    share with the minting host all with the same 401 "invalid token
    signature", so its status and body cannot tell them apart (issue
    4706, and #4598 where they could not be). This collects the evidence
    which can, as a JSON-ready dict:

    * the token's unverified header and claims -- the kid it was signed
      with, and the instants the minting host stamped on it. Read
      without verifying, which is the point, and never alongside the
      token itself: the token is a live credential and these logs are
      public.
    * the kids the cluster publishes at /admin/vditokenpubkey and which
      of them is active, so a token signed with a kid Kerbside cannot
      have fetched is visible as exactly that.
    * Kerbside's Date header against the token's own ``iat`` and
      ``exp``, which are the minting host's clock, and against the
      caller's. Clock skew then reads as a number of seconds rather
      than an inference.

    material is the published key document, or any non-dict (a reason
    string, or None) when it could not be fetched. Every parse failure
    is recorded as a value instead of raised: this runs on the way to a
    test failure and must not displace it with its own.
    """
    diagnostics = {
        'status': response.status_code,
        'exchange_url_host': urllib.parse.urlsplit(url).hostname,
        'caller_clock': int(now),
    }

    claims = {}
    kid = None
    token = exchange_token(url)
    if not token:
        diagnostics['token'] = 'the exchange URL carries no token parameter'
    else:
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get('kid')
        except jwt.PyJWTError as e:
            header = 'unreadable: %s' % e
        diagnostics['token_header'] = header
        try:
            claims = jwt.decode(token, options={'verify_signature': False})
            diagnostics['token_claims'] = claims
        except jwt.PyJWTError as e:
            diagnostics['token_claims'] = 'unreadable: %s' % e

    if isinstance(material, dict):
        kids = [key.get('kid') for key in material.get('keys') or []]
        diagnostics['published_kids'] = kids
        diagnostics['published_active_kid'] = material.get('active_kid')
        diagnostics['token_kid_published'] = kid in kids
    else:
        diagnostics['published_kids'] = material or 'not fetched'

    date = response.headers.get('Date')
    diagnostics['kerbside_date'] = date
    kerbside_clock = _http_date_epoch(date)
    if kerbside_clock is None:
        diagnostics['kerbside_clock'] = 'no readable Date header'
    else:
        diagnostics['kerbside_clock'] = int(kerbside_clock)
        diagnostics['kerbside_clock_minus_caller_seconds'] = int(
            kerbside_clock - now)
        for claim in ('iat', 'exp'):
            # A claim which is absent, or which is not a number, has
            # nothing to compare: a token may carry anything here.
            value = claims.get(claim)
            if isinstance(value, (int, float)):
                diagnostics['kerbside_clock_minus_%s_seconds' % claim] = int(
                    kerbside_clock - value)
    return diagnostics


class BaseVDIConsoleTestCase(base.BaseNamespacedTestCase):
    def _require_vdi_console_proxy(self):
        """Skip unless the cluster advertises a VDI console proxy.

        A cluster without Kerbside legitimately runs the feature off, so the
        test skips there -- unless the deploy profile said Kerbside was
        expected (SF_CI_EXPECT_VDI_CONSOLE_PROXY=1, see
        base.kerbside_expected()), in which case a missing capability is a
        broken deploy and the test fails.
        """
        if self.test_client.check_capability('vdi-console-proxy'):
            return
        if base.kerbside_expected():
            self.fail(
                'SF_CI_EXPECT_VDI_CONSOLE_PROXY=1 says this cluster was '
                'deployed with Kerbside, but it does not advertise the '
                'vdi-console-proxy capability')
        self.skipTest(
            'The cluster does not advertise the vdi-console-proxy '
            'capability (Kerbside is not configured); skipping')

    def _create_spice_instance(self, client, namespace):
        """Create a minimal SPICE instance and wait for it to be created.

        A minimal diskless instance: no base image is downloaded so nothing
        boots to an OS, but the VM still reaches the created state, which is
        all the mint endpoint requires and the only state Kerbside scrapes.
        video is left unset so the server applies its default SPICE console.
        """
        minimal_disk = [{'size': 1, 'type': 'disk'}]
        inst = self.create_instance(
            'vdi-%s' % self._uniquifier(), 1, 128, None, minimal_disk,
            None, None, client=client, namespace=namespace)
        self.addDetail(
            'instance',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))
        self._await_instance_create(inst['uuid'])
        return inst['uuid']

    def _mint_vdi_console_proxy(self, instance_uuid):
        """Mint a console token, failing the test if the mint is refused.

        Only for a cluster which advertises the capability: there the
        feature is on and the mint must work, so a 404 means the endpoint is
        not there despite the advertisement, and a 500 means no signing key
        is provisioned. Both are failures.
        """
        try:
            return self.test_client.get_vdi_console_proxy(instance_uuid)
        except apiclient.ResourceNotFoundException:
            self.fail(
                'vdiconsoleproxy returned 404 although the vdi-console-proxy '
                'capability is advertised: the endpoint is not configured '
                '(KERBSIDE_URL unset?) or the instance was not found')
        except apiclient.InternalServerError:
            self.fail(
                'vdiconsoleproxy returned 500 although the vdi-console-proxy '
                'capability is advertised: no signing key is provisioned '
                '(sf-ctl ensure-kerbside-signing-key has not run?)')

    def _parse_vv(self, vv_text):
        """Parse a .vv file and return its [virt-viewer] section.

        The file must parse as an INI with a [virt-viewer] section.
        """
        cp = _vv_parser()
        cp.read_string(vv_text)
        self.assertIn('virt-viewer', cp.sections())
        return cp['virt-viewer']

    def _fetch_direct_vv(self, instance_uuid, detail_name='vv_file'):
        """Fetch and parse an instance's direct-to-hypervisor .vv file."""
        vv_text = self.test_client._request_url(
            'GET', '/instances/%s/vdiconsolehelper' % instance_uuid).text
        self.addDetail(detail_name, content.text_content(redact_vv(vv_text)))
        return self._parse_vv(vv_text)
