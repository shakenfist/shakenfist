# Copyright 2026 Michael Still and contributors

"""Tests for tools/merge-triage.py.

The merge failure triage job produces one small JSON document per failed merge
group run, and two consumers depend on it being right. A human reads the
rendered comment on the ejected pull request, and the private-ci conductor
reads the document itself to track which merge failures have been triaged and
which of them blamed the pull request. Both are worse off with a confidently
wrong document than with no document, which is what these tests pin.

The cases below are the ones where a naive implementation gets it wrong: a
model which illustrates the format before filling it in (so the last object
wins, not the first), a model which puts its own idea of the run id in the
document (so the envelope wins, always), a model which answers in prose (so a
fallback verdict is written rather than nothing at all), and the several ways
a field arrives in nearly but not quite the right shape.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

from shakenfist.tests import base


def _script_path():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(here))
    return os.path.join(root, 'tools', 'merge-triage.py')


SCRIPT = _script_path()

ENVELOPE = {
    'repository': 'shakenfist/shakenfist',
    'run_id': 12345,
    'run_url': 'https://github.com/shakenfist/shakenfist/actions/runs/12345',
    'run_attempt': 1,
    'head_branch': 'gh-readonly-queue/develop/pr-4067-abcdef0',
    'head_sha': 'abcdef0',
    'base_branch': 'develop',
    'pull_request': 4067,
    'triage_run_url': 'https://github.com/shakenfist/shakenfist/actions/runs/12346'
}

# What "gh run view --json ..." returns for the failed merge group run.
RUN = {
    'databaseId': 12345,
    'event': 'merge_group',
    'conclusion': 'failure',
    'headBranch': 'gh-readonly-queue/develop/pr-4067-abcdef0',
    'headSha': 'abcdef0',
    'url': 'https://github.com/shakenfist/shakenfist/actions/runs/12345',
    'attempt': 1,
}

VERDICT = {
    'verdict': 'systemic',
    'confidence': 'high',
    'summary': 'The cluster build failed before any test ran.',
    'failing_job': 'develop debian 12 cluster (collection)',
    'failing_step': 'Build the smoke cluster',
    'failure_signature': 'no SSH prompt from sf2',
    'recommendation': 'requeue',
    'tracking_issue': 3813,
    'tracking_issue_action': 'commented',
    'evidence': ['The pull request touches only docs/.']
}


class MergeTriageTestCase(base.ShakenFistTestCase):
    def _extract(self, response, envelope=None):
        """Run the extractor over a response, returning (exit code, document)."""
        with tempfile.TemporaryDirectory() as tempdir:
            response_path = os.path.join(tempdir, 'response.txt')
            envelope_path = os.path.join(tempdir, 'envelope.json')
            output_path = os.path.join(tempdir, 'triage.json')

            with open(response_path, 'w') as f:
                f.write(response)
            with open(envelope_path, 'w') as f:
                json.dump(envelope if envelope is not None else ENVELOPE, f)

            proc = subprocess.run(
                [sys.executable, SCRIPT, 'extract', response_path, envelope_path, output_path],
                capture_output=True, text=True)

            # The document is always written, because a triage which reached
            # nothing still has to be distinguishable from a triage which never
            # ran.
            self.assertTrue(os.path.exists(output_path), 'no document was written')
            with open(output_path) as f:
                return proc.returncode, json.load(f)

    def _validate(self, document):
        with tempfile.TemporaryDirectory() as tempdir:
            path = os.path.join(tempdir, 'triage.json')
            with open(path, 'w') as f:
                json.dump(document, f)
            return subprocess.run(
                [sys.executable, SCRIPT, 'validate', path],
                capture_output=True, text=True).returncode

    def _render(self, document):
        with tempfile.TemporaryDirectory() as tempdir:
            source = os.path.join(tempdir, 'triage.json')
            rendered = os.path.join(tempdir, 'comment.md')
            with open(source, 'w') as f:
                json.dump(document, f)
            proc = subprocess.run(
                [sys.executable, SCRIPT, 'render', source, rendered],
                capture_output=True, text=True)
            self.assertEqual(0, proc.returncode, proc.stderr)
            with open(rendered) as f:
                return f.read()

    def _envelope(self, run, repository='shakenfist/shakenfist', triage_run_url='',
                  cut_short_job=None):
        """Run the envelope builder over a gh run view document."""
        with tempfile.TemporaryDirectory() as tempdir:
            run_path = os.path.join(tempdir, 'run.json')
            output_path = os.path.join(tempdir, 'envelope.json')
            with open(run_path, 'w') as f:
                json.dump(run, f)

            command = [sys.executable, SCRIPT, 'envelope', repository, run_path,
                       output_path, triage_run_url]
            if cut_short_job is not None:
                command.append(cut_short_job)
            proc = subprocess.run(command, capture_output=True, text=True)
            if not os.path.exists(output_path):
                return proc.returncode, None
            with open(output_path) as f:
                return proc.returncode, json.load(f)

    def _fallback(self, envelope, error):
        with tempfile.TemporaryDirectory() as tempdir:
            envelope_path = os.path.join(tempdir, 'envelope.json')
            output_path = os.path.join(tempdir, 'triage.json')
            with open(envelope_path, 'w') as f:
                json.dump(envelope, f)
            proc = subprocess.run(
                [sys.executable, SCRIPT, 'fallback', envelope_path, output_path, error],
                capture_output=True, text=True)
            self.assertEqual(0, proc.returncode, proc.stderr)
            with open(output_path) as f:
                return json.load(f)

    def test_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_fenced_verdict_is_extracted(self):
        code, document = self._extract(
            'Here is what I found.\n\n```json\n%s\n```\n' % json.dumps(VERDICT))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])
        self.assertEqual(3813, document['tracking_issue'])
        self.assertEqual(0, self._validate(document))

    def test_unfenced_verdict_is_extracted(self):
        # Models drop the fence often enough that requiring it would throw
        # away good verdicts.
        code, document = self._extract('My verdict:\n\n%s\n' % json.dumps(VERDICT))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])

    def test_last_object_wins(self):
        # The prompt shows the format before asking for it, and a model which
        # echoes the illustration puts the real answer last.
        illustration = dict(VERDICT, verdict='pr_caused', summary='illustration')
        code, document = self._extract(
            'Format:\n```json\n%s\n```\nAnswer:\n```json\n%s\n```\n'
            % (json.dumps(illustration), json.dumps(VERDICT)))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])
        self.assertEqual('The cluster build failed before any test ran.', document['summary'])

    def test_envelope_always_wins(self):
        # A model which misremembers the run id or the pull request number must
        # not be able to file a verdict against somebody else's failure.
        lying = dict(VERDICT, repository='someone/else', run_id=1, pull_request=1,
                     run_url='https://example.com/', schema_version=99,
                     invented_field='this should not survive')
        code, document = self._extract('```json\n%s\n```' % json.dumps(lying))
        self.assertEqual(0, code)
        self.assertEqual('shakenfist/shakenfist', document['repository'])
        self.assertEqual(12345, document['run_id'])
        self.assertEqual(4067, document['pull_request'])
        self.assertEqual(ENVELOPE['run_url'], document['run_url'])

        # Two separate mechanisms defend that, and this pins the other one:
        # only the fields in MODEL_FIELDS are taken from the response at all,
        # so a key the schema has never heard of cannot ride along into a
        # document the conductor parses.
        self.assertEqual(1, document['schema_version'])
        self.assertNotIn('invented_field', document)

    def test_prose_answer_becomes_an_unknown_verdict(self):
        code, document = self._extract(
            'I think the cluster fell over, but I could not read the logs.')
        self.assertEqual(1, code)
        self.assertEqual('unknown', document['verdict'])
        self.assertEqual('investigate', document['recommendation'])
        self.assertIsNotNone(document['error'])
        self.assertEqual(12345, document['run_id'])
        self.assertEqual(0, self._validate(document))

    def test_unusable_verdict_value_becomes_unknown(self):
        # "maybe" is not one of the verdicts, and guessing which one it meant
        # is how a wrong verdict gets published with confidence.
        code, document = self._extract(
            '```json\n%s\n```' % json.dumps(dict(VERDICT, verdict='maybe')))
        self.assertEqual(1, code)
        self.assertEqual('unknown', document['verdict'])
        self.assertIn('no usable verdict', document['error'])

    def test_self_declared_unknown_is_a_fallback_not_a_verdict(self):
        code, document = self._extract(
            '```json\n%s\n```' % json.dumps(dict(VERDICT, verdict='unknown')))
        self.assertEqual(1, code)
        self.assertEqual('unknown', document['verdict'])
        self.assertIsNotNone(document['error'])

    def test_missing_recommendation_is_derived(self):
        verdict = dict(VERDICT, verdict='pr_caused')
        del verdict['recommendation']
        code, document = self._extract('```json\n%s\n```' % json.dumps(verdict))
        self.assertEqual(0, code)
        self.assertEqual('fix_first', document['recommendation'])

    def test_field_shapes_are_coerced(self):
        # Each of these has turned up in real model output for the reviewer:
        # an issue reference written the way a human writes it, a single
        # evidence string rather than a list, and a capitalised enum.
        code, document = self._extract('```json\n%s\n```' % json.dumps(dict(
            VERDICT, tracking_issue='#3813', evidence='One observation.',
            confidence='High')))
        self.assertEqual(0, code)
        self.assertEqual(3813, document['tracking_issue'])
        self.assertEqual(['One observation.'], document['evidence'])
        self.assertEqual('high', document['confidence'])

    def test_rendered_comment_embeds_the_document(self):
        code, document = self._extract('```json\n%s\n```' % json.dumps(VERDICT))
        self.assertEqual(0, code)

        rendered = self._render(document)
        self.assertIn('Systemic failure', rendered)
        self.assertIn('Re-queue as-is.', rendered)
        self.assertIn('#3813', rendered)

        # The conductor can read the verdict back out of the posted comment,
        # not only out of the run artifact, so the embedded copy has to be the
        # whole document and has to parse.
        embedded = rendered.split('```json\n')[-1].split('```')[0]
        self.assertEqual(document, json.loads(embedded))

    def test_validate_rejects_a_broken_document(self):
        self.assertNotEqual(0, self._validate(dict(ENVELOPE, verdict='nonsense',
                                                   recommendation='requeue',
                                                   schema_version=1,
                                                   triaged_at='2026-09-05T00:00:00+00:00')))

    def test_envelope_is_built_from_the_run(self):
        code, envelope = self._envelope(RUN, triage_run_url='https://example.com/t')
        self.assertEqual(0, code)
        self.assertEqual('shakenfist/shakenfist', envelope['repository'])
        self.assertEqual(12345, envelope['run_id'])
        self.assertEqual('develop', envelope['base_branch'])
        self.assertEqual(4067, envelope['pull_request'])
        self.assertEqual(1, envelope['schema_version'])
        self.assertEqual('https://example.com/t', envelope['triage_run_url'])

    def test_a_base_branch_containing_a_slash_is_parsed(self):
        # release/1.0 is a legal base branch, and the ref then has three
        # slashes before the pr- segment rather than two.
        code, envelope = self._envelope(dict(
            RUN, headBranch='gh-readonly-queue/release/1.0/pr-12-9f8e7d6'))
        self.assertEqual(0, code)
        self.assertEqual('release/1.0', envelope['base_branch'])
        self.assertEqual(12, envelope['pull_request'])

    def test_an_unparseable_ref_still_yields_an_envelope(self):
        # Survivable: triage runs, the verdict simply has no pull request to
        # attach itself to, and the conductor sees a document either way.
        code, envelope = self._envelope(dict(RUN, headBranch='refs/heads/develop'))
        self.assertEqual(0, code)
        self.assertIsNone(envelope['pull_request'])
        self.assertIsNone(envelope['base_branch'])

    def test_a_run_with_no_url_gets_the_url_it_must_have(self):
        # run_url is a required field, so an absent one would cost the whole
        # document -- and it is the string the driver looks for in a tracking
        # issue to check that the occurrence was recorded there, where an
        # empty value matches every issue rather than none of them. The URL is
        # a function of the repository and the run id, so it can be rebuilt.
        run = dict(RUN)
        del run['url']
        code, envelope = self._envelope(run)
        self.assertEqual(0, code)
        self.assertEqual(
            'https://github.com/shakenfist/shakenfist/actions/runs/12345',
            envelope['run_url'])

    def test_a_run_with_no_numeric_id_is_refused(self):
        code, _ = self._envelope(dict(RUN, databaseId='not a number'))
        self.assertEqual(1, code)

    def test_the_fallback_document_validates(self):
        # The path taken when a run cannot be read at all, which is exactly
        # when a consumer most needs to see that triage ran and failed.
        code, envelope = self._envelope(RUN)
        self.assertEqual(0, code)
        document = self._fallback(envelope, 'The run could not be read.')
        self.assertEqual('unknown', document['verdict'])
        self.assertEqual('investigate', document['recommendation'])
        self.assertEqual('The run could not be read.', document['error'])
        self.assertEqual(4067, document['pull_request'])
        self.assertEqual(0, self._validate(document))

    def test_a_verdict_without_a_summary_still_validates(self):
        # A model that gives a verdict and no prose has still given a verdict.
        # Discarding it at the validation gate would throw away a successful
        # triage over a missing sentence.
        verdict = dict(VERDICT)
        del verdict['summary']
        code, document = self._extract('```json\n%s\n```' % json.dumps(verdict))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])
        self.assertIsNone(document['summary'])
        self.assertEqual(0, self._validate(document))

    def test_a_verdict_without_a_confidence_still_validates(self):
        verdict = dict(VERDICT)
        del verdict['confidence']
        code, document = self._extract('```json\n%s\n```' % json.dumps(verdict))
        self.assertEqual(0, code)
        self.assertNotIn('confidence', document)
        self.assertEqual(0, self._validate(document))

    def test_an_unstated_issue_action_is_not_assumed_to_be_a_comment(self):
        # The consumer is told that "commented" means the occurrence really
        # was recorded. Guessing that a write happened is the wrong direction
        # to guess in: verification downstream can only take the claim away.
        verdict = dict(VERDICT)
        del verdict['tracking_issue_action']
        code, document = self._extract('```json\n%s\n```' % json.dumps(verdict))
        self.assertEqual(0, code)
        self.assertEqual('none', document['tracking_issue_action'])

    def test_markup_that_would_break_the_comment_is_stripped(self):
        # The published contract is that a consumer can read the document back
        # out of the last json block in the comment. A summary carrying a fence
        # or a </details> ends the block early -- and it also stops
        # neutralise-pr-body.sh defusing mentions, because that tracks fenced
        # regions, so this is a security control as well as a formatting one.
        #
        # Every spelling of both delimiters, because the narrow forms were not
        # enough: ~~~ is a GitHub fence too, and a details tag may carry
        # attributes or whitespace. An unmatched <details open> is as damaging
        # as an unmatched close -- the real section's closing tag closes the
        # injected one and the machine-readable section is left hanging open.
        code, document = self._extract('```json\n%s\n```' % json.dumps(dict(
            VERDICT,
            summary='It failed ``` here </details> and again ```json',
            failing_job='<details open> and ~~~ and <DETAILS >',
            evidence=['</DETAILS > in the evidence too', '~~~ and a tilde fence'])))
        self.assertEqual(0, code)
        self.assertNotIn('```', document['summary'])
        self.assertNotIn('</details>', document['summary'].lower())
        for value in [document['failing_job']] + document['evidence']:
            self.assertNotIn('~~~', value)
            self.assertNotIn('<details', value.lower())
            self.assertNotIn('</details', value.lower())

        rendered = self._render(document)
        embedded = rendered.split('```json\n')[-1].split('```')[0]
        self.assertEqual(document, json.loads(embedded))
        # And the details section opens and closes exactly once. Counting only
        # the closes would miss an injected open.
        self.assertEqual(1, rendered.lower().count('<details>'))
        self.assertEqual(1, rendered.lower().count('</details>'))
        self.assertEqual(1, rendered.lower().count('<details'))

    def test_a_field_with_a_newline_or_a_pipe_does_not_break_the_table(self):
        # failing_job, failing_step, failure_signature and confidence are
        # rendered as single cells of the facts table, three of them inside an
        # inline code span. A newline splits the row, a pipe adds a column and
        # a backtick ends the span. The embedded JSON is unaffected either way
        # -- json.dumps escapes all three -- so this is about the half of the
        # comment a human reads.
        code, document = self._extract('```json\n%s\n```' % json.dumps(dict(
            VERDICT,
            failing_job='job\nname | with pipe',
            failing_step='step with a `backtick`',
            failure_signature='sig | with | pipes')))
        self.assertEqual(0, code)

        rendered = self._render(document)
        table = [line for line in rendered.split('\n') if line.startswith('| ')]
        for row in table:
            # Two columns, so three pipes: the pair of delimiters plus the one
            # in the middle. Any unescaped pipe from the model shows up here.
            self.assertEqual(
                3, len(re.findall(r'(?<!\\)\|', row)),
                'row has come apart: %r' % row)
        self.assertIn('job name \\| with pipe', rendered)
        # The document itself keeps what the model said.
        self.assertEqual('job\nname | with pipe', document['failing_job'])
        embedded = rendered.split('```json\n')[-1].split('```')[0]
        self.assertEqual(document, json.loads(embedded))

    def test_a_trailing_appendix_does_not_beat_the_verdict(self):
        # Both searches run newest first, so a model which emits the verdict
        # and then a trailing block of one field -- an evidence list, a
        # signature it thought of afterwards -- would have the appendix chosen,
        # rejected for having no verdict, and the whole triage published as
        # "unknown" despite a perfectly good verdict being right there.
        code, document = self._extract(
            'Here is my verdict:\n\n```json\n%s\n```\n\n'
            'And the evidence again:\n\n```json\n%s\n```\n'
            % (json.dumps(VERDICT), json.dumps({'evidence': ['an afterthought']})))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])
        self.assertEqual(['The pull request touches only docs/.'], document['evidence'])

    def test_a_fenced_verdict_beats_a_bare_object_in_the_prose(self):
        # The prompt asks for a fenced block, so a fenced one is the answer
        # even when the model also wrote an object into its prose above.
        bare = dict(VERDICT, verdict='pr_caused', summary='thinking aloud')
        code, document = self._extract(
            'Maybe %s\n\nFinal answer:\n```json\n%s\n```\n'
            % (json.dumps(bare), json.dumps(VERDICT)))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])

    def test_an_unfenced_verdict_beats_a_fenced_appendix(self):
        # The mirror image of the test above, and the one the preference for a
        # fence got wrong on its own: a model which reasons in prose, writes
        # the verdict object there, and then fences a one-field appendix. The
        # appendix is the only fenced block, so choosing it purely because it
        # is fenced rejects it for having no verdict and publishes "unknown"
        # over a verdict which is right there in the response.
        code, document = self._extract(
            'Thinking out loud: %s\n\nAppendix:\n\n```json\n%s\n```\n'
            % (json.dumps(VERDICT), json.dumps({'evidence': ['an afterthought']})))
        self.assertEqual(0, code)
        self.assertEqual('systemic', document['verdict'])
        self.assertEqual(['The pull request touches only docs/.'], document['evidence'])

    def test_html_comments_are_stripped(self):
        # An HTML comment renders as nothing, so an unterminated one hides
        # everything after it -- the recommendation included -- from the human
        # reading the comment, while the machine-readable extraction below it
        # still succeeds. A human and the conductor then disagree about a
        # verdict neither of them can see is truncated. The same construct is
        # also the driver's dedup marker, which a model must not be able to
        # write for itself.
        code, document = self._extract('```json\n%s\n```' % json.dumps(dict(
            VERDICT,
            summary='It failed <!-- and the rest of this comment is invisible',
            evidence=['<!-- merge-triage run:99999 -->'])))
        self.assertEqual(0, code)
        self.assertNotIn('<!--', document['summary'])
        for value in document['evidence']:
            self.assertNotIn('<!--', value)
            self.assertNotIn('-->', value)

        rendered = self._render(document)
        self.assertNotIn('<!--', rendered)
        self.assertIn('Re-queue as-is.', rendered)

    def test_the_other_spelling_of_a_comment_end_is_stripped_too(self):
        # An HTML comment ends at --!> as well as at -->: the parser's comment
        # end bang state accepts both, so a filter which knows only the common
        # spelling can be walked straight past -- the model closes its comment
        # with --!> and everything the human reader was meant to lose reappears
        # while the marker it forged stays intact. CodeQL reports the narrow
        # pattern as py/bad-tag-filter for exactly this reason.
        code, document = self._extract('```json\n%s\n```' % json.dumps(dict(
            VERDICT,
            summary='It failed --!> and the comment ended here',
            evidence=['<!-- merge-triage run:99999 --!>'])))
        self.assertEqual(0, code)
        self.assertNotIn('--!>', document['summary'])
        for value in document['evidence']:
            self.assertNotIn('<!--', value)
            self.assertNotIn('--!>', value)

        rendered = self._render(document)
        self.assertNotIn('--!>', rendered)

    def test_evidence_appended_after_extraction_cannot_break_the_comment(self):
        # merge-ci-triage.sh appends to evidence three times after extraction
        # -- the gather notes, the dry run note and the citation drop reason,
        # the last two of which interpolate values from GitHub -- and writes
        # the error field on its fallback paths. None of that goes back
        # through the extractor, so stripping the markup only there defends
        # the fields nothing subsequently touches. Rendering is the last thing
        # to see the document, so the defence has to be there too.
        document = dict(VERDICT, **ENVELOPE)
        document.update({
            'evidence': ['No pull request number could be parsed out of '
                         '```json\n{"verdict": "pr_caused"}\n```'],
            'error': 'Something </details> went wrong'
        })

        rendered = self._render(document)
        embedded = rendered.split('```json\n')[-1].split('```')[0]
        recovered = json.loads(embedded)
        self.assertEqual('systemic', recovered['verdict'])
        self.assertEqual(1, rendered.lower().count('<details>'))
        self.assertEqual(1, rendered.lower().count('</details>'))
        # Three fences in the rendered comment and no more: the one that opens
        # the embedded block, the one that closes it, and nothing smuggled in
        # between them.
        self.assertEqual(2, rendered.count('```'))

    def test_a_multi_line_evidence_item_stays_one_bullet(self):
        # An evidence string carrying a newline otherwise renders its
        # continuation lines as loose prose which has visibly fallen out of
        # the list.
        document = dict(VERDICT, **ENVELOPE)
        document['evidence'] = ['first line\nsecond line', 'another item']
        rendered = self._render(document)
        bullets = [line for line in rendered.split('\n') if line.startswith('- ')]
        self.assertEqual(['- first line second line', '- another item'], bullets)

    def test_a_float_issue_number_is_still_an_issue_number(self):
        # A model which emits the tracking issue as a JSON number with a
        # decimal point should not cost the reader the pointer to the issue
        # the occurrence was recorded on: int('3813.0') raises, and the
        # citation would be dropped for its spelling. A fractional number is
        # not an issue number and is still dropped.
        code, document = self._extract(
            '```json\n%s\n```' % json.dumps(dict(VERDICT, tracking_issue=3813.0)))
        self.assertEqual(0, code)
        self.assertEqual(3813, document['tracking_issue'])

        code, document = self._extract(
            '```json\n%s\n```' % json.dumps(dict(VERDICT, tracking_issue=38.13)))
        self.assertEqual(0, code)
        self.assertIsNone(document['tracking_issue'])

    # -- runs the conductor cut short ----------------------------------------

    def test_an_envelope_for_a_run_that_ended_on_its_own_says_so(self):
        # Always present, so a consumer reading false is reading a fact rather
        # than guessing from an absence. Both today's caller, which passes no
        # job, and the driver's, which passes an empty one, mean the same.
        for cut_short_job in [None, '']:
            code, envelope = self._envelope(RUN, cut_short_job=cut_short_job)
            self.assertEqual(0, code)
            self.assertIs(False, envelope['cut_short'])
            self.assertIsNone(envelope['cut_short_job'])

    def test_an_envelope_for_a_cut_short_run_names_the_job(self):
        code, envelope = self._envelope(
            dict(RUN, conclusion='cancelled'), triage_run_url='https://example.com/t',
            cut_short_job='Sanity checks')
        self.assertEqual(0, code)
        self.assertIs(True, envelope['cut_short'])
        self.assertEqual('Sanity checks', envelope['cut_short_job'])
        self.assertEqual(1, envelope['schema_version'])

    def test_the_model_cannot_say_whether_a_run_was_cut_short(self):
        # Envelope, not model output, in both directions: a model which
        # decides from the cancelled jobs that the run was cut short, or from
        # the failed one that it was not, is overwritten.
        claims = dict(VERDICT, cut_short=True, cut_short_job='Something else')
        code, document = self._extract(
            '```json\n%s\n```' % json.dumps(claims),
            envelope=dict(ENVELOPE, cut_short=False, cut_short_job=None))
        self.assertEqual(0, code)
        self.assertIs(False, document['cut_short'])
        self.assertIsNone(document['cut_short_job'])

        denial = dict(VERDICT, cut_short=False, cut_short_job=None)
        code, document = self._extract(
            '```json\n%s\n```' % json.dumps(denial),
            envelope=dict(ENVELOPE, cut_short=True, cut_short_job='Sanity checks'))
        self.assertEqual(0, code)
        self.assertIs(True, document['cut_short'])
        self.assertEqual('Sanity checks', document['cut_short_job'])
        self.assertEqual(0, self._validate(document))

    def test_the_schema_accepts_both_cut_short_fields(self):
        cut_short = dict(VERDICT, **ENVELOPE)
        cut_short.update({'schema_version': 1, 'triaged_at': '2026-09-05T00:00:00+00:00',
                          'cut_short': True, 'cut_short_job': 'Sanity checks'})
        self.assertEqual(0, self._validate(cut_short))
        self.assertEqual(0, self._validate(dict(cut_short, cut_short=False, cut_short_job=None)))

        # Optional: a document written before the fields existed still
        # validates, which is why the version does not move.
        del cut_short['cut_short']
        del cut_short['cut_short_job']
        self.assertEqual(0, self._validate(cut_short))

    def test_the_schema_still_rejects_an_unknown_field(self):
        # The schema sets additionalProperties false, which is why the new
        # fields had to be declared, and it must go on refusing anything that
        # was not.
        with open(os.path.join(os.path.dirname(SCRIPT), 'merge-triage-schema.json')) as f:
            schema = json.load(f)
        self.assertIs(False, schema['additionalProperties'])
        self.assertIn('cut_short', schema['properties'])
        self.assertIn('cut_short_job', schema['properties'])

        document = dict(VERDICT, **ENVELOPE)
        document.update({'schema_version': 1, 'triaged_at': '2026-09-05T00:00:00+00:00',
                         'cut_short': True, 'cut_short_job': 'Sanity checks'})
        self.assertNotEqual(0, self._validate(dict(document, cut_short_reason='fail-fast')))
        self.assertNotEqual(0, self._validate(dict(document, cut_short='true')))

    def test_a_cut_short_run_is_named_in_the_comment(self):
        document = dict(VERDICT, **ENVELOPE)
        document.update({'cut_short': True, 'cut_short_job': 'Sanity checks'})
        rendered = self._render(document)
        self.assertIn(
            'This run was cut short by the merge queue fail-fast after `Sanity checks` failed.',
            rendered)
        embedded = rendered.split('```json\n')[-1].split('```')[0]
        self.assertEqual(document, json.loads(embedded))

        rendered = self._render(dict(document, cut_short=False, cut_short_job=None))
        self.assertNotIn('cut short by the merge queue', rendered)

    def test_a_cut_short_job_name_cannot_break_its_line(self):
        document = dict(VERDICT, **ENVELOPE)
        document.update({'cut_short': True, 'cut_short_job': 'Sanity\n`checks`'})
        rendered = self._render(document)
        self.assertIn("after `Sanity 'checks'` failed.", rendered)
