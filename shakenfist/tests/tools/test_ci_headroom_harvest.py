# Copyright 2019 Michael Still and contributors
"""The harvest must never quietly produce a smaller window than it claims.

``tools/ci_headroom_harvest.py`` turns the banked CI bundles from many merge
runs into the dataset the CI cloud sizing baseline is argued from, and every
later re-measure argues from after that. Almost every way it can be wrong
makes the output look *better* rather than obviously broken: a job dropped
because its artifact name was not recognised, a bundle recorded as having
no probe because the nested zip was not opened, a run's traces read from
the previous bundle's leftovers. None of those raise, and none of them are
visible in the resulting file.

So the coverage here is deliberately weighted towards the silent failures:

* An unrecognised **bundle** raises ``UnknownBundleError`` by name. A new row
  in the merge matrix must stop the harvest so a human says which topology it
  is, because the alternatives are a fabricated label on a real measurement
  or a job missing from the dataset with nothing to say it is missing.
* The known-uninstrumented bundle is skipped *by name*, and skipping it is
  not the same code path as failing on an unknown one -- a test pins that it
  produces no record and no exception. A separate test pins the two tables'
  *shape*: no bundle name is in both, every ``BundleKind`` is fully filled
  in, and every topology it names is one that actually exists -- so a bundle
  moved between the tables (as the Ansible modules one was) cannot end up in
  neither, or in both.
* The bundle is a nested zip. The traces live inside ``bundle.zip`` inside
  the artifact zip, and a tool which looked only at the outer namelist would
  report every run in the window as having no probe.
* A bundle with no series is recorded with a reason, not dropped, because the
  n the dataset reports against has to include it.
* Two bundles in the same run must not read each other's trace files.
* The output is compact JSONL, because the record is 3.7 KB rather than
  the few hundred bytes first guessed.

GitHub is faked throughout: the real thing is ``gh`` on a subprocess, and a
test which shelled out would need network, credentials and a live window.
The fake implements the three calls the tool makes -- the run listing, a
run's artifacts, and a run's jobs -- plus the artifact download, which copies
a fixture zip built in setUp.

The tool is loaded by path for the same reason its own tests load the report
that way: ``tools/`` is not a package.
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
from unittest import mock
import zipfile

from shakenfist.tests import base


TOOLS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    'tools')
HARVEST_PATH = os.path.join(TOOLS, 'ci_headroom_harvest.py')
REPORT_PATH = os.path.join(TOOLS, 'ci_headroom_report.py')

NODE_ONE = '11111111-1111-1111-1111-111111111111'
NODE_TWO = '22222222-2222-2222-2222-222222222222'

PRIMARY_BUNDLE = 'bundle-shakenfist-full-debian-13-slim-primary'
TIER_BUNDLE = 'bundle-shakenfist-full-debian-13-slim-tier'
ANSIBLE_BUNDLE = 'bundle-shakenfist-full-ansible-modules'
LIFECYCLE_BUNDLE = 'bundle-functional-node-lifecycle-collection'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harvest = _load('ci_headroom_harvest_under_test', HARVEST_PATH)
report = _load('ci_headroom_report_for_harvest', REPORT_PATH)


def node_payload(cpu_committed=6, cpu_limit=10):
    """One node's slice of a /admin/resources per_node payload."""
    return {
        'cpu_max_per_instance': 4,
        'cpu_schedulable': 8,
        'cpu_committed_row_present': True,
        'cpu_hard_max': 12,
        'cpu_measured': 4,
        'cpu_committed': cpu_committed,
        'cpu_limit': cpu_limit,
        'cpu_available': 12 - cpu_committed,
        'cpu_load_1': 1.0,
        'cpu_load_5': 1.0,
        'cpu_load_15': 1.0,
        'memory_reserved_mb': 2048,
        'ram_max_per_instance': 12000,
        'ram_max': 32000,
        'ram_available': 24000,
        'disk_available': 100,
        'instances_total': 2,
        'instances_active': 1,
    }


def series_body(samples=3, cpu_committed=6):
    """A tiny but real JSONL series, of the shape the probe writes."""
    lines = []
    for index in range(samples):
        per_node = {
            NODE_ONE: node_payload(cpu_committed=cpu_committed),
            NODE_TWO: node_payload(cpu_committed=cpu_committed),
        }
        lines.append(json.dumps({
            'sampled_at': 1756000000.0 + (index * 15),
            'resources': {
                'total': {
                    'cpu_available': sum(
                        n['cpu_available'] for n in per_node.values()),
                    'ram_available': sum(
                        n['ram_available'] for n in per_node.values()),
                },
                'per_node': per_node,
            },
            'nodes': [
                {'uuid': NODE_ONE, 'fqdn': 'sf1', 'is_hypervisor': True,
                 'is_network_node': True, 'is_database_node': True},
                {'uuid': NODE_TWO, 'fqdn': 'sf2', 'is_hypervisor': True,
                 'is_network_node': False, 'is_database_node': False},
            ],
        }))
    return '\n'.join(lines) + '\n'


def census_body():
    """A Loki query_range response with one stage event in it."""
    event = json.dumps({
        'message': 'schedule at stage sufficient_idle_cpu',
        'extra': {'candidates': ['x']},
    })
    return json.dumps({
        'status': 'success',
        'data': {
            'resultType': 'streams',
            'result': [{
                'stream': {'job': 'shakenfist'},
                'values': [['1756000000000000000', event]],
            }],
        },
    })


def make_bundle(path, members, nested=True):
    """Write a bundle artifact zip.

    ``members`` maps a path relative to the archive root to its body. With
    ``nested`` true -- which is what GitHub actually hands back -- the whole
    thing is wrapped in an outer zip holding a single ``bundle.zip``.
    """
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, 'w') as f:
        for name, body in members.items():
            f.writestr(name, body)
    if not nested:
        with open(path, 'wb') as f:
            f.write(inner.getvalue())
        return path
    with zipfile.ZipFile(path, 'w') as outer:
        outer.writestr('bundle.zip', inner.getvalue())
    return path


def instrumented_members(label=None):
    members = {
        'bundle/traces/headroom.jsonl': series_body(),
        'bundle/traces/headroom-census.json': census_body(),
        'bundle/logs/syslog': 'unrelated\n',
    }
    if label is not None:
        members['bundle/traces/headroom-label'] = label + '\n'
    return members


class FakeGitHub:
    """The three listings and one download the tool asks gh for.

    Keyed the same way the real API is: a run listing, then artifacts and
    jobs per run. Anything the tool asks for which was not seeded raises,
    rather than returning an empty list, so a test cannot pass because the
    tool asked the wrong question.
    """

    def __init__(self, runs, artifacts, jobs, zips, repo='shakenfist/shakenfist'):
        self.repo = repo
        self.calls = 0
        self.verbose = False
        self.runs = runs
        self.artifacts = artifacts
        self.jobs = jobs
        self.zips = zips
        self.downloaded = []
        self.paths = []

    def json(self, path):
        self.calls += 1
        raise AssertionError('unexpected direct json() call for %s' % path)

    def paginate(self, path, key, per_page=100, pages=None):
        self.calls += 1
        self.paths.append(path)
        if path.startswith('actions/workflows/'):
            yield list(self.runs)
            return
        run_id = int(path.split('/')[2])
        if key == 'artifacts':
            yield list(self.artifacts[run_id])
            return
        if key == 'jobs':
            yield list(self.jobs[run_id])
            return
        raise AssertionError('unexpected listing %s/%s' % (path, key))

    def download(self, path, dest):
        self.calls += 1
        artifact_id = int(path.split('/')[2])
        self.downloaded.append(artifact_id)
        shutil.copyfile(self.zips[artifact_id], dest)
        return dest


class Args:
    """Just enough of an argparse namespace for harvest()."""

    def __init__(self, output, cache_dir, **kwargs):
        self.output = output
        self.cache_dir = cache_dir
        self.workflow = 'functional-tests.yml'
        self.since = None
        self.until = None
        self.limit = None
        self.census_limit = report.DEFAULT_CENSUS_LIMIT
        self.quiet = True
        for key, value in kwargs.items():
            setattr(self, key, value)


class HarvestTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.cache = os.path.join(self.tempdir, 'cache')
        self.output = os.path.join(self.tempdir, 'harvest.jsonl')

    def _zip(self, name, members, nested=True):
        return make_bundle(
            os.path.join(self.tempdir, name + '.zip'), members, nested=nested)

    def _run_payload(self, run_id=1000, conclusion='success'):
        return {
            'id': run_id,
            'run_attempt': 1,
            'html_url': 'https://github.com/shakenfist/shakenfist/actions/runs/%d' % run_id,
            'head_sha': 'a' * 40,
            'created_at': '2026-09-01T00:00:00Z',
            'conclusion': conclusion,
        }

    def _harvest(self, github, **kwargs):
        args = Args(self.output, self.cache, **kwargs)
        count, _ = harvest.harvest(github, args, report)
        with open(self.output) as f:
            lines = [line for line in f.read().split('\n') if line]
        return count, lines


class ClassificationTestCase(HarvestTestCase):
    def test_an_unknown_bundle_fails_loudly(self):
        # The whole point of the table. A new merge matrix row must stop the
        # harvest, because a guessed topology is a fabricated label on a real
        # measurement and a silent skip is a job missing from the dataset
        # with nothing to say so.
        self.assertRaises(
            harvest.UnknownBundleError, harvest.classify_artifact,
            'bundle-shakenfist-full-debian-13-fat-primary')

    def test_the_unknown_bundle_error_names_the_bundle(self):
        try:
            harvest.classify_artifact('bundle-shakenfist-full-something-new')
        except harvest.UnknownBundleError as e:
            self.assertIn('bundle-shakenfist-full-something-new', str(e))
            self.assertIn('BUNDLE_TOPOLOGIES', str(e))
        else:
            self.fail('an unrecognised bundle did not raise')

    def test_the_uninstrumented_bundles_are_skipped_not_raised(self):
        # Skipping these is a different code path from failing on an unknown
        # bundle, and it has to stay that way: they are known to carry no
        # traces/ directory, and treating them as missing data would put a
        # bogus probe-absent record in every window. Iterates the table
        # itself rather than a hardcoded tuple, so this does not go stale the
        # next time a bundle moves between the two tables.
        for name in harvest.UNINSTRUMENTED_BUNDLES:
            action, reason = harvest.classify_artifact(name)
            self.assertEqual('skip', action)
            self.assertTrue(reason)

    def test_a_non_bundle_artifact_is_ignored(self):
        action, _ = harvest.classify_artifact('coverage')
        self.assertEqual('ignore', action)

    def test_the_instrumented_bundles_map_to_their_topologies(self):
        self.assertEqual('slim-primary', harvest.classify_artifact(PRIMARY_BUNDLE)[1].topology)
        self.assertEqual('slim-tier', harvest.classify_artifact(TIER_BUNDLE)[1].topology)
        self.assertEqual(
            'Guests', harvest.classify_artifact('bundle-shakenfist-full-guests')[1].job)

    def test_a_renamed_lanes_old_bundle_name_still_classifies(self):
        # The Debian under-cloud lanes were renamed from Debian 12 to
        # Debian 13 on 2026-09-29, and the rename replaced these two entries
        # instead of adding to them. Artifacts live ninety days and this
        # tool's whole purpose is reading them retrospectively, so that
        # removal made every window older than the rename unharvestable: a
        # harvest of one dies on UnknownBundleError at the first run it
        # reaches. It was found five days later, when the window the band
        # gate was armed against was harvested for commit. A renamed lane
        # keeps its old entry until the last bundle carrying the old name
        # has expired.
        for name, job, topology in (
                ('bundle-shakenfist-full-debian-12-slim-primary',
                 'Debian 12 cluster', 'slim-primary'),
                ('bundle-shakenfist-full-debian-12-slim-tier',
                 'Debian 12 tier', 'slim-tier')):
            action, kind = harvest.classify_artifact(name)
            self.assertEqual('harvest', action, name)
            self.assertEqual(job, kind.job)
            self.assertEqual(topology, kind.topology)
            # The prefix the jobs API actually returned for these lanes,
            # read from the committed warn-window dataset's github_job_name
            # rather than derived from the matrix name.
            self.assertEqual('%s (collection)' % job, kind.job_prefix)

    def test_the_ansible_modules_bundle_is_now_instrumented(self):
        # This bundle moved out of UNINSTRUMENTED_BUNDLES once the matching
        # shakenfist/actions change widened the probe-step gate onto that
        # job. job_prefix is read from two real runs (36343591915,
        # 36316642104), not derived, because the derivation broke once
        # before -- see the comment above BUNDLE_TOPOLOGIES.
        action, kind = harvest.classify_artifact(ANSIBLE_BUNDLE)
        self.assertEqual('harvest', action)
        self.assertEqual('slim-primary', kind.topology)
        self.assertEqual('Ansible modules', kind.job)
        self.assertEqual('Ansible modules (collection)', kind.job_prefix)

    def test_the_ansible_modules_bundle_cannot_carry_a_wait_trace(self):
        # It banks a headroom series and can never bank a capacity-wait
        # trace: the suite is six Ansible playbooks with no Python test
        # harness, so BaseTestCase.setUp(), where
        # ensure_capacity_wait_trace() runs, never executes. Empirically 25
        # of 25 such bundles read absent and none empty, on both sides of
        # #4337. Counting them as unknowns instead put one real window's
        # unknown fraction at 28.4% rather than 2.1% -- past the
        # readability ceiling its decision rule had pre-registered
        # (#4403, #4438).
        _, kind = harvest.classify_artifact(ANSIBLE_BUNDLE)
        self.assertFalse(kind.wait_capable)

    def test_every_other_instrumented_bundle_is_wait_capable(self):
        for name, kind in harvest.BUNDLE_TOPOLOGIES.items():
            if name == ANSIBLE_BUNDLE:
                continue
            self.assertTrue(
                kind.wait_capable,
                '%s is marked as unable to carry a capacity-wait trace. If '
                'that is right it needs a WAIT_INCAPABLE_BUNDLES entry '
                'saying why; if not, it is a measurement being discarded.'
                % name)

    def test_every_wait_incapable_bundle_says_why(self):
        # Both directions, because either half going stale is silent: a
        # bundle marked incapable with no reason leaves a reading unable to
        # say what it excluded, and a reason naming a bundle which is gone
        # or has become capable is a stale exclusion nothing would catch.
        for name, kind in harvest.BUNDLE_TOPOLOGIES.items():
            if not kind.wait_capable:
                self.assertIn(
                    name, harvest.WAIT_INCAPABLE_BUNDLES,
                    '%s is marked wait_capable False with no reason' % name)
        for name in harvest.WAIT_INCAPABLE_BUNDLES:
            self.assertIn(
                name, harvest.BUNDLE_TOPOLOGIES,
                'WAIT_INCAPABLE_BUNDLES names %s, which is not a bundle '
                'this tool harvests' % name)
            self.assertFalse(
                harvest.BUNDLE_TOPOLOGIES[name].wait_capable,
                'WAIT_INCAPABLE_BUNDLES explains %s, which is marked '
                'wait_capable True' % name)
            self.assertTrue(
                harvest.WAIT_INCAPABLE_BUNDLES[name].strip(),
                '%s has an empty reason' % name)

    def test_a_bundle_kind_must_state_whether_it_is_wait_capable(self):
        # No default on the field, deliberately: a new lane added to
        # BUNDLE_TOPOLOGIES has to decide, which is the half of #4403 that
        # was about silence rather than about one bundle.
        self.assertRaises(
            TypeError, harvest.BundleKind, 'A job', 'slim-primary', 'A job (x)')

    def test_the_ansible_modules_prefix_finds_both_reported_job_names(self):
        # Real runs have reported this job both as the caller alone and as
        # '<caller> / <called job>'. The prefix comes from the table rather
        # than a literal, so a table edit which breaks either shape fails
        # here rather than as a harvest that silently finds no job.
        _, kind = harvest.classify_artifact(ANSIBLE_BUNDLE)
        prefix = kind.job_prefix
        for name in (prefix, prefix + ' / Smoke tests (collection)'):
            jobs = [('Ansible modules (collection)-extra', 'failure'),
                    (name, 'success')]
            self.assertEqual((name, 'success'), harvest.find_job(jobs, prefix))
        self.assertEqual(
            (None, None),
            harvest.find_job([('Ansible modules (collection)-extra', 'success')], prefix))

    def test_a_lane_is_found_under_the_shared_lanes_workflow(self):
        # Since the lanes moved into functional-lanes.yml, the API reports a
        # lane one level deeper. The same table entry has to find both, since
        # a window can straddle the move.
        _, kind = harvest.classify_artifact(PRIMARY_BUNDLE)
        prefix = kind.job_prefix
        for name in (prefix + ' / Smoke tests (collection)',
                     'Functional lanes / ' + prefix + ' / Smoke tests (collection)'):
            jobs = [('Functional lanes / Guests (collection) / Smoke tests (collection)', 'failure'),
                    (name, 'success')]
            self.assertEqual((name, 'success'), harvest.find_job(jobs, prefix))

    def test_a_lane_prefix_matches_only_the_lane_segment(self):
        # Matching the prefix anywhere in a name would let a lane named
        # inside another job's name claim that job's conclusion.
        jobs = [('Functional lanes / Other / Debian 13 cluster (collection)', 'failure'),
                ('Debian 13 cluster (collection) extra / Smoke tests (collection)', 'failure')]
        self.assertEqual(
            (None, None), harvest.find_job(jobs, 'Debian 13 cluster (collection)'))


class BundleReadingTestCase(HarvestTestCase):
    def test_the_traces_are_found_inside_the_nested_zip(self):
        # Verified against artifact 9964055153 of merge run 33944911413: the
        # artifact download's namelist is exactly ['bundle.zip']. A tool
        # which read only the outer zip would report every bundle in the
        # window as having no probe.
        path = self._zip('nested', instrumented_members())
        with zipfile.ZipFile(path) as outer:
            self.assertEqual(['bundle.zip'], outer.namelist())
        dest = os.path.join(self.tempdir, 'unpacked')
        os.makedirs(dest)
        found = harvest.extract_traces(path, dest)
        self.assertEqual(
            sorted(['headroom.jsonl', 'headroom-census.json']), sorted(found))

    def test_an_unwrapped_bundle_still_reads(self):
        # Degrading into reading the right file, rather than into "the probe
        # never ran", if the archive step ever stops double-zipping.
        path = self._zip('flat', instrumented_members(), nested=False)
        dest = os.path.join(self.tempdir, 'unpacked-flat')
        os.makedirs(dest)
        found = harvest.extract_traces(path, dest)
        self.assertIn('headroom.jsonl', found)

    def test_a_bundle_without_traces_yields_nothing_rather_than_raising(self):
        path = self._zip('bare', {'bundle/logs/syslog': 'nothing here\n'})
        dest = os.path.join(self.tempdir, 'unpacked-bare')
        os.makedirs(dest)
        self.assertEqual({}, harvest.extract_traces(path, dest))

    def test_the_label_file_is_read_when_present(self):
        path = self._zip('labelled', instrumented_members(label='slim-tier cluster-ci.conf'))
        dest = os.path.join(self.tempdir, 'unpacked-labelled')
        os.makedirs(dest)
        found = harvest.extract_traces(path, dest)
        self.assertEqual(
            'slim-tier cluster-ci.conf', harvest.read_label(found['headroom-label']))
        self.assertEqual(
            'slim-tier', harvest.topology_from_label('slim-tier cluster-ci.conf'))


class RecordTestCase(HarvestTestCase):
    def _github(self, members_by_artifact, jobs=None, run_conclusion='success'):
        run = self._run_payload(conclusion=run_conclusion)
        artifacts = []
        zips = {}
        for index, (name, members) in enumerate(members_by_artifact.items()):
            artifact_id = 9000 + index
            artifacts.append({'id': artifact_id, 'name': name, 'expired': False})
            if members is not None:
                zips[artifact_id] = self._zip(str(artifact_id), members)
        if jobs is None:
            jobs = [
                {'name': 'Debian 13 cluster (collection) / Smoke tests (collection)',
                 'conclusion': 'success'},
                {'name': 'Debian 13 tier (collection) / Smoke tests (collection)',
                 'conclusion': 'failure'},
            ]
        return FakeGitHub([run], {run['id']: artifacts}, {run['id']: jobs}, zips)

    def test_a_full_record_carries_the_run_the_job_and_the_summary(self):
        github = self._github({PRIMARY_BUNDLE: instrumented_members()})
        count, lines = self._harvest(github)
        self.assertEqual(1, count)
        record = json.loads(lines[0])
        self.assertEqual(1000, record['run_id'])
        self.assertEqual('a' * 40, record['head_sha'])
        self.assertEqual('2026-09-01T00:00:00Z', record['run_created_at'])
        self.assertEqual('success', record['run_conclusion'])
        self.assertEqual('Debian 13 cluster', record['job'])
        self.assertEqual(
            'Debian 13 cluster (collection) / Smoke tests (collection)',
            record['github_job_name'])
        self.assertEqual('success', record['job_conclusion'])
        self.assertEqual('slim-primary', record['topology'])
        self.assertEqual('artifact-name-table', record['topology_source'])
        self.assertTrue(record['series_present'])
        self.assertTrue(record['census_present'])
        self.assertIsNone(record['absent_reason'])
        self.assertEqual(report.RECORD_VERSION, record['summary']['record_version'])
        self.assertEqual(3, record['summary']['series']['samples_usable'])
        self.assertTrue(record['wait_capable'])
        self.assertIsNone(record['wait_incapable_reason'])

    def test_a_wait_incapable_record_carries_the_reason(self):
        # The exclusion a capacity-wait reading has to make, made by the
        # tool rather than by hand in a scratchpad gather script. The
        # record says the bundle is not a unit of such a reading at all,
        # which is a different fact from its wait trace being absent
        # (#4403, #4438).
        github = self._github({ANSIBLE_BUNDLE: instrumented_members()}, jobs=[
            {'name': 'Ansible modules (collection) / Smoke tests (collection)',
             'conclusion': 'success'}])
        _, lines = self._harvest(github)
        record = json.loads(lines[0])
        self.assertFalse(record['wait_capable'])
        self.assertIn(
            'ensure_capacity_wait_trace', record['wait_incapable_reason'])
        # Still a harvested record with a real headroom series: the two
        # questions are independent, which is the point.
        self.assertTrue(record['series_present'])

    def test_the_job_conclusion_is_the_jobs_not_the_runs(self):
        # The claim this dataset exists to test is that utilisation explains
        # the pass rate spread, and it is per job. A run's conclusion is the
        # logical AND of six jobs, so recording only that would make every
        # job of a run in which any job failed look like a failure.
        github = self._github({TIER_BUNDLE: instrumented_members()},
                              run_conclusion='failure')
        _, lines = self._harvest(github)
        record = json.loads(lines[0])
        self.assertEqual('failure', record['run_conclusion'])
        self.assertEqual('failure', record['job_conclusion'])
        self.assertEqual('Debian 13 tier', record['job'])

    def test_a_job_which_cannot_be_matched_is_null_not_guessed(self):
        github = self._github({PRIMARY_BUNDLE: instrumented_members()}, jobs=[
            {'name': 'Something else entirely', 'conclusion': 'success'}])
        _, lines = self._harvest(github)
        record = json.loads(lines[0])
        self.assertIsNone(record['github_job_name'])
        self.assertIsNone(record['job_conclusion'])

    def test_a_bundle_with_no_series_is_recorded_not_dropped(self):
        # A run from before the probe existed, or one whose probe never
        # started, is part of the window: the n the dataset reports against
        # has to include it, and a silently dropped record makes the window
        # look both smaller and healthier than it was.
        github = self._github({PRIMARY_BUNDLE: {'bundle/logs/syslog': 'x\n'}})
        count, lines = self._harvest(github)
        self.assertEqual(1, count)
        record = json.loads(lines[0])
        self.assertFalse(record['series_present'])
        self.assertIsNone(record['summary'])
        self.assertIn('headroom.jsonl', record['absent_reason'])
        # The framing is still complete, so the record can be counted.
        self.assertEqual('slim-primary', record['topology'])
        self.assertEqual(1000, record['run_id'])

    def test_an_absent_census_is_not_collected_rather_than_zero(self):
        # The retrospective window's census filter could not match the
        # capacity guard messages, and a record saying zero refusals would be
        # read as a cluster which never refused.
        members = instrumented_members()
        del members['bundle/traces/headroom-census.json']
        github = self._github({PRIMARY_BUNDLE: members})
        _, lines = self._harvest(github)
        record = json.loads(lines[0])
        self.assertFalse(record['census_present'])
        self.assertIsNotNone(record['summary'])
        self.assertFalse(record['summary']['census']['available'])
        self.assertIsNone(record['summary']['census']['stage_events'])

    def test_the_label_file_overrides_the_artifact_name_table(self):
        # The collect script writes the topology into the bundle so a later
        # harvest need not infer it. Once it is there it wins, which is what
        # keeps this tool working as topologies are added after it was
        # written.
        members = instrumented_members(label='slim-fat-experiment cluster-ci.conf')
        github = self._github({PRIMARY_BUNDLE: members})
        _, lines = self._harvest(github)
        record = json.loads(lines[0])
        self.assertEqual('slim-fat-experiment', record['topology'])
        self.assertEqual('headroom-label', record['topology_source'])
        # The table's answer is kept beside it, so a disagreement is visible
        # rather than silently resolved.
        self.assertEqual('slim-primary', record['topology_table_says'])
        self.assertEqual('slim-fat-experiment cluster-ci.conf', record['label'])

    def test_an_expired_artifact_is_recorded_as_expired(self):
        run = self._run_payload()
        artifacts = [{'id': 9500, 'name': PRIMARY_BUNDLE, 'expired': True}]
        github = FakeGitHub([run], {run['id']: artifacts}, {run['id']: []}, {})
        count, lines = self._harvest(github)
        self.assertEqual(1, count)
        record = json.loads(lines[0])
        self.assertIn('expired', record['absent_reason'])
        self.assertEqual([], github.downloaded)

    def test_the_uninstrumented_bundle_produces_no_record(self):
        github = self._github({
            PRIMARY_BUNDLE: instrumented_members(),
            LIFECYCLE_BUNDLE: {'bundle/logs/syslog': 'x\n'},
            'coverage': {'x': 'y'},
        })
        count, lines = self._harvest(github)
        self.assertEqual(1, count)
        self.assertEqual(PRIMARY_BUNDLE, json.loads(lines[0])['artifact_name'])

    def test_an_ansible_modules_bundle_with_no_traces_yet_is_recorded_absent(self):
        # The bundle-table half of instrumenting a job can land before the
        # matching shakenfist/actions change is pushed. Until then a real
        # 'Ansible modules' bundle still uploads (the job already produced one;
        # only its contents change), so a harvest run in that window must not
        # raise and must not silently drop it: it is now classified 'harvest',
        # so it goes through the same no-series path as any other instrumented
        # bundle whose probe did not run, and is recorded with a reason rather
        # than dropped.
        github = self._github({
            PRIMARY_BUNDLE: instrumented_members(),
            ANSIBLE_BUNDLE: {'bundle/logs/syslog': 'x\n'},
        })
        count, lines = self._harvest(github)
        self.assertEqual(2, count)
        by_name = {json.loads(line)['artifact_name']: json.loads(line) for line in lines}
        self.assertFalse(by_name[ANSIBLE_BUNDLE]['series_present'])
        self.assertIsNone(by_name[ANSIBLE_BUNDLE]['summary'])
        self.assertIn('headroom.jsonl', by_name[ANSIBLE_BUNDLE]['absent_reason'])
        self.assertEqual('slim-primary', by_name[ANSIBLE_BUNDLE]['topology'])

    def test_an_unknown_bundle_stops_the_whole_harvest(self):
        github = self._github({
            PRIMARY_BUNDLE: instrumented_members(),
            'bundle-shakenfist-full-brand-new-shape': instrumented_members(),
        })
        self.assertRaises(
            harvest.UnknownBundleError, self._harvest, github)

    def test_two_bundles_in_one_run_do_not_read_each_others_traces(self):
        # The three trace files have the same basenames in every bundle. A
        # shared unpack directory would leave the second bundle reading the
        # first's series whenever it was missing one -- which is precisely
        # the case this tool exists to report accurately.
        github = self._github({
            PRIMARY_BUNDLE: instrumented_members(),
            TIER_BUNDLE: {'bundle/logs/syslog': 'x\n'},
        })
        count, lines = self._harvest(github)
        self.assertEqual(2, count)
        by_name = {json.loads(line)['artifact_name']: json.loads(line) for line in lines}
        self.assertTrue(by_name[PRIMARY_BUNDLE]['series_present'])
        self.assertFalse(by_name[TIER_BUNDLE]['series_present'])
        self.assertIsNone(by_name[TIER_BUNDLE]['summary'])


class PagedGitHub(harvest.GitHubCLI):
    """GitHubCLI with gh replaced by canned pages.

    ``paginate()`` is the one part of that class reachable without a
    subprocess, and it is also where the window is actually assembled, so
    the fake replaces ``json()`` and leaves the walk under test.
    """

    def __init__(self, pages, key='workflow_runs'):
        super().__init__()
        self.pages = pages
        self.key = key
        self.asked = []

    def json(self, path):
        # Refetching a page is the one way this loop can go wrong that a
        # canned-pages fake would otherwise hang on rather than fail: a walk
        # which never advances asks for page one until the heat death of the
        # test suite. Raising turns that into a failure.
        if path in self.asked:
            raise AssertionError('page refetched, so the walk is not advancing: %s' % path)
        self.asked.append(path)
        page = int(path.split('&page=')[1])
        items = self.pages[page - 1] if page <= len(self.pages) else []
        return {self.key: items}


class PaginationTestCase(base.ShakenFistTestCase):
    """The page walk itself, which the rest of this module cannot reach.

    Every other test here fakes ``paginate()`` wholesale and so exercises
    what callers do with a listing rather than how the listing is gathered.
    That left the walk untested, and the walk is half of the 2026-09-08 fix:
    the other half is the client-side sort, which ``RunListingTestCase``
    covers in both orderings. GitHub does not surface the newest
    ``merge_group`` runs on page one -- that was checked against the live
    API -- so a run reachable only on a later page is the ordinary case, not
    an edge one, and an early ``return`` reintroduced into this loop would
    silently shorten every window.
    """

    def _runs(self, count, first_id=1):
        return [{'id': first_id + n,
                 'created_at': '2026-09-%02dT00:00:00Z' % ((n % 28) + 1)}
                for n in range(count)]

    def test_every_page_is_walked(self):
        pages = [self._runs(100, 1), self._runs(100, 101), self._runs(7, 201)]
        github = PagedGitHub(pages)
        got = [item for page in github.paginate('p', 'workflow_runs')
               for item in page]
        self.assertEqual(207, len(got))
        self.assertEqual([1, 207], [got[0]['id'], got[-1]['id']])
        self.assertEqual(3, len(github.asked))

    def test_a_short_page_ends_the_walk(self):
        # A page holding fewer than per_page items is the last one, so the
        # walk stops without spending a call to be told the next is empty.
        github = PagedGitHub([self._runs(100, 1), self._runs(3, 101)])
        list(github.paginate('p', 'workflow_runs'))
        self.assertEqual(2, len(github.asked))

    def test_an_empty_first_page_yields_nothing_rather_than_hanging(self):
        github = PagedGitHub([[]])
        self.assertEqual([], list(github.paginate('p', 'workflow_runs')))
        self.assertEqual(1, len(github.asked))

    def test_the_page_number_advances(self):
        # The defect this guards is a loop which refetches page one forever,
        # which looks like a working walk until the window never ends.
        github = PagedGitHub([self._runs(100, 1), self._runs(100, 101),
                              self._runs(1, 201)])
        list(github.paginate('p', 'workflow_runs', per_page=100))
        self.assertEqual(['p?per_page=100&page=1', 'p?per_page=100&page=2',
                          'p?per_page=100&page=3'], github.asked)

    def test_a_run_reachable_only_on_a_later_page_is_in_the_window(self):
        # The shape of the 2026-09-08 incident, end to end through list_runs:
        # the newest run is not on page one, and nothing may stop before it.
        newest = {'id': 9999, 'created_at': '2026-09-30T00:00:00Z'}
        github = PagedGitHub([self._runs(100, 1), [newest]])
        runs = harvest.list_runs(github, workflow='functional-tests.yml')
        self.assertEqual(101, len(runs))
        self.assertEqual(9999, runs[0]['id'])


class UsableSeriesAccountingTestCase(RecordTestCase):
    """How many records carry a series anyone can compute over.

    An all-absent window is not an error -- a bundle with no series is a
    record and not a gap, and a one-run harvest of an expired artifact is a
    legitimate question whose answer is the reason in the record. But the
    count written is not the count measured, and reporting only the first
    lets a window in which the probe never started read as a window of N
    records. So the harvest returns both.
    """

    def test_the_usable_count_counts_only_records_with_samples(self):
        github = self._github({
            PRIMARY_BUNDLE: instrumented_members(),
            TIER_BUNDLE: {'bundle/logs/syslog': 'x\n'},
        })
        args = Args(self.output, self.cache)
        written, usable = harvest.harvest(github, args, report)
        self.assertEqual(2, written)
        self.assertEqual(
            1, usable,
            'Two records were written and only one carries a series, so a '
            'caller told "2" has been told the size of the file rather than '
            'the size of the population it can measure.')

    def test_a_window_which_measured_nothing_reports_zero_usable(self):
        github = self._github({TIER_BUNDLE: {'bundle/logs/syslog': 'x\n'}})
        args = Args(self.output, self.cache)
        written, usable = harvest.harvest(github, args, report)
        self.assertEqual(1, written)
        self.assertEqual(
            0, usable,
            'A window in which no bundle carried a series reported a '
            'non-zero usable count, which is the shape that lets a dead '
            'probe read as a measured window.')

    def _stderr(self, members):
        """Harvest with the warning enabled, and return what it printed.

        The second count is only half the fix. The half an operator actually
        meets is the line on stderr, so these go through harvest() with
        quiet off rather than reading the tuple.
        """
        github = self._github(members)
        args = Args(self.output, self.cache, quiet=False)
        captured = io.StringIO()
        with contextlib.redirect_stderr(captured):
            written, usable = harvest.harvest(github, args, report)
        return written, usable, captured.getvalue()

    def test_a_window_which_measured_nothing_says_so_on_stderr(self):
        written, usable, printed = self._stderr(
            {TIER_BUNDLE: {'bundle/logs/syslog': 'x\n'}})
        self.assertEqual((1, 0), (written, usable))
        self.assertIn(
            'WARNING: not one of the 1 record written carries a usable '
            'series', printed,
            'The harvest wrote a record, measured nothing, and said nothing '
            'about it. The returned count is not what an operator reads; '
            'this line is.')
        self.assertIn('measured nothing', printed)

    def test_a_window_which_measured_something_prints_no_warning(self):
        written, usable, printed = self._stderr(
            {PRIMARY_BUNDLE: instrumented_members(),
             TIER_BUNDLE: {'bundle/logs/syslog': 'x\n'}})
        self.assertEqual((2, 1), (written, usable))
        self.assertNotIn(
            'WARNING', printed,
            'One of the two records carries a series, so this window did '
            'measure something. Warning about it would train an operator to '
            'ignore the line that matters.')

    def test_main_reports_the_usable_count_beside_the_written_one(self):
        # main() builds its own client, so the fake is substituted for the
        # class rather than passed in. This is the only test which goes
        # through main(): the summary line is printed there and nowhere
        # else, so nothing below main() can pin it.
        github = self._github({PRIMARY_BUNDLE: instrumented_members(),
                               TIER_BUNDLE: {'bundle/logs/syslog': 'x\n'}})
        original = harvest.GitHubCLI
        harvest.GitHubCLI = lambda **kwargs: github
        self.addCleanup(setattr, harvest, 'GitHubCLI', original)
        captured = io.StringIO()
        with contextlib.redirect_stderr(captured):
            code = harvest.main(
                ['--output', self.output, '--cache-dir', self.cache,
                 '--since', '2026-08-30'])
        self.assertEqual(0, code)
        printed = captured.getvalue()
        self.assertIn(
            'Wrote 2 records', printed)
        self.assertIn(
            '(1 with a usable series)', printed,
            'main() printed the file size without the measured size, so a '
            'window of two records in which one probe ran reads as two '
            'measurements.')


class LoudFailureTestCase(HarvestTestCase):
    """An empty harvest is an error, whatever emptied it.

    The ordering defect was one road to a harvest which wrote an empty file
    over the dataset and exited zero. Fixing it closes that road and not the
    symptom: a renamed workflow file, a changed event name, a created=
    filter the API stops honouring or a token whose scope has lapsed all
    arrive at the same place. The module docstring promises this tool fails
    loudly instead.
    """

    def test_an_empty_enumeration_is_an_error(self):
        github = FakeGitHub([], {}, {}, {})
        self.assertRaises(harvest.HarvestError, self._harvest, github)

    def test_an_empty_enumeration_does_not_truncate_the_dataset(self):
        # The output is opened for writing before anything is downloaded, so
        # the check has to come first. Re-running a harvest whose window has
        # gone wrong must not be the thing that destroys the last good copy.
        with open(self.output, 'w') as f:
            f.write('{"run_id":1}\n')
        github = FakeGitHub([], {}, {}, {})
        self.assertRaises(harvest.HarvestError, self._harvest, github)
        with open(self.output) as f:
            self.assertEqual('{"run_id":1}\n', f.read())

    def test_runs_which_carry_no_bundle_are_an_error_too(self):
        # Distinct from the case above: the window had runs in it, and every
        # one of them yielded nothing. A bundle naming change reads this
        # way, and so does a workflow which stopped uploading them.
        run = self._run_payload()
        github = FakeGitHub(
            [run], {run['id']: [{'id': 9800, 'name': 'coverage',
                                 'expired': False}]},
            {run['id']: []}, {})
        self.assertRaises(harvest.HarvestError, self._harvest, github)

    def test_runs_which_carry_no_bundle_say_the_output_was_truncated(self):
        # The other half of the contract, and the half the error message
        # makes a claim about: by the time this raises the output has
        # already been opened for writing, so the previous dataset is
        # gone and the message has to say so rather than leave an
        # operator believing their file survived. The case above asserts
        # only that something raised, which an open deferred until the
        # first record -- or an append rather than a truncate -- would
        # also satisfy while making the message a lie. Pre-seeding and
        # checking, the way the empty-enumeration case does, is what
        # tells the two orderings apart.
        with open(self.output, 'w') as f:
            f.write('{"run_id":1}\n')
        run = self._run_payload()
        github = FakeGitHub(
            [run], {run['id']: [{'id': 9800, 'name': 'coverage',
                                 'expired': False}]},
            {run['id']: []}, {})

        try:
            self._harvest(github)
        except harvest.HarvestError as e:
            self.assertIn(
                'now empty', str(e),
                'The error did not say the output had been emptied, which '
                'is the difference between a harvest an operator can '
                're-run and one whose dataset they have just lost.')
        else:
            self.fail('a window whose every run carried no bundle did not '
                      'raise')

        with open(self.output) as f:
            self.assertEqual(
                '', f.read(),
                'The pre-existing dataset survived, so the output is '
                'opened after the runs are read (or opened for append). '
                'Either way the error message above is wrong about what '
                'happened, and a reader who believes it deletes a file '
                'which was fine or keeps one which is not.')

    def test_a_harvest_which_produced_a_record_is_not_an_error(self):
        # The guard must not fire on a harvest which worked, including one
        # whose only record is an absence: an expired artifact is a fact
        # about the window and is written rather than dropped.
        run = self._run_payload()
        github = FakeGitHub(
            [run], {run['id']: [{'id': 9801, 'name': PRIMARY_BUNDLE,
                                 'expired': True}]},
            {run['id']: []}, {})
        count, lines = self._harvest(github)
        self.assertEqual(1, count)
        self.assertIn('expired', json.loads(lines[0])['absent_reason'])


class CacheTestCase(HarvestTestCase):
    def test_a_cached_artifact_is_not_downloaded_twice(self):
        # The full window is roughly 1.3 GB, and nobody gets a harvest
        # right on the first attempt.
        run = self._run_payload()
        artifacts = [{'id': 9700, 'name': PRIMARY_BUNDLE, 'expired': False}]
        zips = {9700: self._zip('9700', instrumented_members())}
        jobs = [{'name': 'Debian 13 cluster (collection) / Smoke tests (collection)',
                 'conclusion': 'success'}]

        first = FakeGitHub([run], {run['id']: artifacts}, {run['id']: jobs}, zips)
        self._harvest(first)
        self.assertEqual([9700], first.downloaded)

        second = FakeGitHub([run], {run['id']: artifacts}, {run['id']: jobs}, zips)
        count, lines = self._harvest(second)
        self.assertEqual([], second.downloaded)
        self.assertEqual(1, count)
        self.assertTrue(json.loads(lines[0])['series_present'])

    def test_the_cache_default_is_outside_the_repository(self):
        cache = harvest.default_cache_dir()
        repo = os.path.dirname(TOOLS)
        self.assertFalse(os.path.abspath(cache).startswith(os.path.abspath(repo) + os.sep))


class SerialisationTestCase(HarvestTestCase):
    def test_the_output_is_compact_jsonl(self):
        # The size estimate was corrected after a real record was measured
        # at 3.7 KB compact rather than the few hundred bytes first guessed.
        # Indenting a 264 record dataset costs about half a megabyte for
        # nothing.
        record = {'run_id': 1, 'summary': {'a': 1, 'b': [1, 2]}}
        handle = io.StringIO()
        harvest.write_records([record, record], handle)
        body = handle.getvalue()
        self.assertEqual(2, body.count('\n'))
        self.assertNotIn(', ', body)
        self.assertNotIn(': ', body)
        for line in body.strip().split('\n'):
            self.assertEqual(record, json.loads(line))


class RunListingTestCase(HarvestTestCase):
    def _listing(self, created_dates):
        runs = []
        for index, created in enumerate(created_dates):
            run = self._run_payload(run_id=1000 + index)
            run['created_at'] = created
            runs.append(run)
        return FakeGitHub(runs, {}, {}, {})

    def test_since_filters_a_newest_first_listing(self):
        github = self._listing([
            '2026-09-02T00:00:00Z', '2026-08-31T00:00:00Z',
            '2026-08-29T00:00:00Z', '2026-08-28T00:00:00Z'])
        runs = harvest.list_runs(
            github, since=harvest.parse_since('2026-08-30'))
        self.assertEqual([1000, 1001], [r['id'] for r in runs])

    def test_since_filters_an_oldest_first_listing_too(self):
        # This is the regression. The listing is not documented as ordered
        # and on 2026-09-08 it arrived oldest first, whereupon the old
        # early-exit read the first run, found it before the window, and
        # returned nothing at all for a window with sixteen runs in it.
        github = self._listing([
            '2026-08-28T00:00:00Z', '2026-08-29T00:00:00Z',
            '2026-08-31T00:00:00Z', '2026-09-02T00:00:00Z'])
        runs = harvest.list_runs(
            github, since=harvest.parse_since('2026-08-30'))
        self.assertEqual([1003, 1002], [r['id'] for r in runs])

    def test_the_window_is_pushed_down_to_the_api(self):
        # Client-side filtering alone would walk the whole of the
        # repository's history now that nothing stops early.
        github = self._listing(['2026-09-02T00:00:00Z'])
        harvest.list_runs(github, since=harvest.parse_since('2026-08-30'))
        self.assertIn('created=%3E%3D2026-08-30T00%3A00%3A00Z',
                      github.paths[0])

    def test_limit_caps_the_run_count(self):
        github = self._listing([
            '2026-09-02T00:00:00Z', '2026-09-01T00:00:00Z',
            '2026-08-31T00:00:00Z'])
        runs = harvest.list_runs(github, limit=2)
        self.assertEqual([1000, 1001], [r['id'] for r in runs])

    def test_limit_takes_the_newest_whatever_the_order(self):
        github = self._listing([
            '2026-08-31T00:00:00Z', '2026-09-02T00:00:00Z',
            '2026-09-01T00:00:00Z'])
        runs = harvest.list_runs(github, limit=2)
        self.assertEqual([1001, 1002], [r['id'] for r in runs])

    def test_a_run_with_no_creation_time_is_kept_not_dropped(self):
        github = self._listing(['2026-09-02T00:00:00Z', None])
        runs = harvest.list_runs(github, since=harvest.parse_since('2026-08-30'))
        self.assertEqual([1000, 1001], [r['id'] for r in runs])

    def test_until_bounds_the_far_end_of_the_window(self):
        # A window with only a start grows with every merge. The command
        # the dataset's README first quoted (--since with --limit) stopped
        # reproducing its own dataset within a day, when two more runs
        # merged and the newest ten became a different ten.
        github = self._listing([
            '2026-09-06T00:00:00Z', '2026-09-07T00:00:00Z',
            '2026-09-08T00:00:00Z', '2026-09-09T00:00:00Z'])
        runs = harvest.list_runs(
            github, since=harvest.parse_since('2026-09-07'),
            until=harvest.parse_since('2026-09-08T12:00:00Z'))
        self.assertEqual([1002, 1001], [r['id'] for r in runs])

    def test_both_boundaries_are_pushed_down_to_the_api(self):
        github = self._listing(['2026-09-07T00:00:00Z'])
        harvest.list_runs(
            github, since=harvest.parse_since('2026-09-07'),
            until=harvest.parse_since('2026-09-08T02:00:00Z'))
        self.assertIn(
            'created=2026-09-07T00%3A00%3A00Z..2026-09-08T02%3A00%3A00Z',
            github.paths[0])

    def test_until_alone_is_pushed_down_as_an_upper_bound(self):
        github = self._listing(['2026-09-07T00:00:00Z'])
        harvest.list_runs(
            github, until=harvest.parse_since('2026-09-08T02:00:00Z'))
        self.assertIn('created=%3C%3D2026-09-08T02%3A00%3A00Z',
                      github.paths[0])

    def test_a_since_with_an_offset_is_pushed_down_in_utc(self):
        # parse_since() keeps the offset the operator wrote, and strftime
        # ignores tzinfo, so formatting the parsed value directly would
        # stamp a +10:00 wall clock with a Z and ask the API for a boundary
        # ten hours *later* than the one requested. The server-side filter
        # runs first, so those hours never reach the client-side one: the
        # window narrows silently, in the maintainer's own timezone.
        github = self._listing(['2026-09-02T00:00:00Z'])
        harvest.list_runs(
            github, since=harvest.parse_since('2026-08-30T00:00:00+10:00'))
        self.assertIn('created=%3E%3D2026-08-29T14%3A00%3A00Z',
                      github.paths[0])

    def test_no_since_leaves_the_listing_unfiltered(self):
        # A created= filter which leaked into an unbounded listing would
        # bound it to whatever the last window was.
        github = self._listing(['2026-09-02T00:00:00Z'])
        harvest.list_runs(github, limit=1)
        self.assertNotIn('created=', github.paths[0])

    def test_since_and_limit_together_take_the_newest_in_the_window(self):
        # The form the addendum was actually harvested with.
        github = self._listing([
            '2026-08-28T00:00:00Z', '2026-09-02T00:00:00Z',
            '2026-08-31T00:00:00Z', '2026-09-01T00:00:00Z'])
        runs = harvest.list_runs(
            github, since=harvest.parse_since('2026-08-30'), limit=2)
        self.assertEqual([1001, 1003], [r['id'] for r in runs])

    def test_a_naive_since_is_read_as_utc(self):
        # GitHub reports created_at in UTC. A window boundary which moved
        # with the operator's timezone would not be reproducible from the
        # command the dataset's README quotes.
        parsed = harvest.parse_since('2026-08-30')
        self.assertEqual('UTC', str(parsed.tzinfo))


class ArtifactIdTestCase(HarvestTestCase):
    """The artifact id is outside data used to build a path and an URL.

    It comes out of a GitHub API response body, and is interpolated into a
    cache filename and an API path (issue #4412). cached_artifact()'s cache
    key being 'immutable and unique' says nothing about it being an
    integer, so checked_artifact_id() makes it one before either string is
    built, or stops the harvest.
    """

    def test_an_integer_id_passes_through(self):
        self.assertEqual(9700, harvest.checked_artifact_id({'id': 9700}))

    def test_a_numeric_string_is_read_as_its_integer(self):
        self.assertEqual(9700, harvest.checked_artifact_id({'id': '9700'}))

    def test_a_traversal_string_is_refused(self):
        e = self.assertRaises(
            harvest.HarvestError, harvest.checked_artifact_id,
            {'id': '../../../etc/cron.d/evil', 'name': PRIMARY_BUNDLE})
        self.assertIn(PRIMARY_BUNDLE, str(e))
        self.assertIn('non-integer id', str(e))

    def test_a_missing_id_is_refused(self):
        self.assertRaises(
            harvest.HarvestError, harvest.checked_artifact_id,
            {'name': PRIMARY_BUNDLE})

    def test_a_hostile_id_stops_the_harvest_before_anything_is_fetched(self):
        # The check has to run before the cache path and the API path
        # exist, not after: a check that runs after the parse is not a
        # check, and here the 'parse' is the string interpolation.
        run = self._run_payload()
        artifacts = [{'id': '../../escape', 'name': PRIMARY_BUNDLE,
                      'expired': False}]
        github = FakeGitHub([run], {run['id']: artifacts}, {run['id']: []}, {})
        self.assertRaises(harvest.HarvestError, self._harvest, github)
        self.assertEqual([], github.downloaded)


class GitHubCLITimeoutTestCase(HarvestTestCase):
    """A gh hung on a network stall fails the harvest loudly (issue #4412).

    Without a timeout the harvest hangs indefinitely with no diagnostic.
    These tests pin both that a timeout is passed to subprocess at all and
    that its expiry surfaces as GitHubCLIError, the class's existing error
    style, rather than as a raw TimeoutExpired.
    """

    def test_a_json_call_passes_its_timeout_to_subprocess(self):
        cli = harvest.GitHubCLI()
        completed = mock.Mock(returncode=0, stdout=b'{}')
        with mock.patch.object(harvest.subprocess, 'run',
                               return_value=completed) as run:
            cli.json('actions/runs/1/jobs')
        self.assertEqual(harvest.GitHubCLI.JSON_TIMEOUT,
                         run.call_args.kwargs['timeout'])

    def test_a_json_call_which_times_out_raises_in_the_house_style(self):
        cli = harvest.GitHubCLI()
        with mock.patch.object(
                harvest.subprocess, 'run',
                side_effect=subprocess.TimeoutExpired('gh', 120)):
            e = self.assertRaises(
                harvest.GitHubCLIError, cli.json, 'actions/runs/1/jobs')
        self.assertIn('did not complete', str(e))

    def test_a_download_passes_its_timeout_to_subprocess(self):
        cli = harvest.GitHubCLI()
        dest = os.path.join(self.tempdir, 'artifact.zip')
        completed = mock.Mock(returncode=0)
        with mock.patch.object(harvest.subprocess, 'run',
                               return_value=completed) as run:
            cli.download('actions/artifacts/1/zip', dest)
        self.assertEqual(harvest.GitHubCLI.DOWNLOAD_TIMEOUT,
                         run.call_args.kwargs['timeout'])

    def test_a_download_which_times_out_raises_and_leaves_no_partial(self):
        # The .part discipline exists so an interrupted harvest never
        # leaves a truncated zip for the next run to treat as complete; a
        # timeout is one more way to be interrupted.
        cli = harvest.GitHubCLI()
        dest = os.path.join(self.tempdir, 'artifact.zip')
        with mock.patch.object(
                harvest.subprocess, 'run',
                side_effect=subprocess.TimeoutExpired('gh', 1800)):
            self.assertRaises(
                harvest.GitHubCLIError, cli.download,
                'actions/artifacts/1/zip', dest)
        self.assertFalse(os.path.exists(dest))
        self.assertFalse(os.path.exists(dest + '.part'))


class DecompressionCeilingTestCase(HarvestTestCase):
    """A zip bomb from the harvested repository must not exhaust memory.

    open_bundle() reads the whole inner bundle.zip into a BytesIO and
    extract_traces() decompresses each trace member in full, so both check
    the declared ZipInfo.file_size against MAX_MEMBER_BYTES before the
    read (issue #4412). The ceiling is patched down here because a real
    256 MB fixture would be its own small bomb.
    """

    def test_an_oversized_inner_bundle_is_refused(self):
        path = self._zip('bomb-nested', instrumented_members())
        with mock.patch.object(harvest, 'MAX_MEMBER_BYTES', 16):
            e = self.assertRaises(
                harvest.HarvestError, harvest.open_bundle, path)
        self.assertIn('bundle.zip', str(e))
        self.assertIn('refusing to decompress', str(e))

    def test_an_oversized_trace_member_is_refused_before_it_is_read(self):
        # Flat rather than nested, so the check being exercised is the
        # per-member one in extract_traces rather than open_bundle's.
        path = self._zip('bomb-flat', instrumented_members(), nested=False)
        dest = os.path.join(self.tempdir, 'unpacked-bomb')
        os.makedirs(dest)
        with mock.patch.object(harvest, 'MAX_MEMBER_BYTES', 16):
            e = self.assertRaises(
                harvest.HarvestError, harvest.extract_traces, path, dest)
        self.assertIn('refusing to decompress', str(e))
        self.assertEqual([], os.listdir(dest))

    def test_the_ceiling_clears_a_real_bundle_by_a_wide_margin(self):
        # A real artifact zip is about 5 MB; the ceiling must never bite a
        # real harvest. 50x headroom, so bundle growth does not creep up
        # on it.
        self.assertGreaterEqual(
            harvest.MAX_MEMBER_BYTES, 50 * 5 * 1024 * 1024)


class BundleTableShapeTestCase(HarvestTestCase):
    """Pin the shape of the two bundle-name tables themselves.

    Distinct from ClassificationTestCase, which checks what classify_artifact
    does with individual names: these tests check the tables it reads never
    drift into an inconsistent shape, which is exactly what moving a bundle
    between them (as happened to the Ansible modules one) risks
    getting wrong -- a bundle left in both tables would be classified by
    whichever dict.__contains__ check runs first (classify_artifact tries
    UNINSTRUMENTED_BUNDLES before BUNDLE_TOPOLOGIES), silently skipping real
    data; a bundle in neither raises UnknownBundleError and stops the
    harvest the next time it is run.
    """

    # The topologies a BundleKind is allowed to name: every merge_group cluster
    # job this tool ever harvests deploys one of these two shapes, read from
    # the merge matrix. 'localhost' (the single-node smoke topology) is
    # deliberately excluded -- the smoke job runs on pull_request, not
    # merge_group, so this tool never sees a bundle from it (list_runs() only
    # reads merge_group runs), and a BundleKind naming it would be an error,
    # not a new case to allow.
    KNOWN_TOPOLOGIES = frozenset({'slim-primary', 'slim-tier'})

    def test_no_bundle_name_is_in_both_tables(self):
        overlap = set(harvest.UNINSTRUMENTED_BUNDLES) & set(harvest.BUNDLE_TOPOLOGIES)
        self.assertEqual(set(), overlap)

    def test_every_bundle_kind_has_a_job_topology_and_job_prefix(self):
        for name, kind in harvest.BUNDLE_TOPOLOGIES.items():
            self.assertTrue(kind.job, '%s has an empty job' % name)
            self.assertTrue(kind.topology, '%s has an empty topology' % name)
            self.assertTrue(kind.job_prefix, '%s has an empty job_prefix' % name)

    def test_every_uninstrumented_bundle_has_a_non_empty_reason(self):
        for name, reason in harvest.UNINSTRUMENTED_BUNDLES.items():
            self.assertTrue(reason, '%s has an empty reason' % name)

    def test_every_bundle_kind_names_a_topology_that_exists(self):
        for name, kind in harvest.BUNDLE_TOPOLOGIES.items():
            self.assertIn(
                kind.topology, self.KNOWN_TOPOLOGIES,
                '%s names unknown topology %r. The real list is the '
                'shakenfist/actions/ansible/ci-topology-*.yml files; a new one '
                'belongs in KNOWN_TOPOLOGIES and in the topology tables in '
                'docs/developer_guide/ci_cloud_sizing.md'
                % (name, kind.topology))
