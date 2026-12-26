# Copyright 2026 Michael Still and contributors

"""Tests for the workflows an authorized user starts by commenting on a PR.

One bot command remains. These guards were learned from a command holding
`contents: write` which lacked the bot-comment exclusion its siblings had, so
its self-retrigger could write commits rather than merely burn a runner.

The set under test is derived from the tree (every workflow triggered by
`issue_comment`) rather than listed, and `KNOWN_BOT_COMMAND_WORKFLOWS` is a
floor rather than the set: another bot command is covered the day it is
added, and a derivation which silently finds nothing still fails.
"""

import os
import re

import yaml

from shakenfist.tests import base


# Every workflow a PR comment can start. Not the set -- the set is derived
# from the tree below -- but the floor beneath it, so a derivation which
# matches nothing fails instead of passing vacuously.
KNOWN_BOT_COMMAND_WORKFLOWS = {
    'pr-re-review.yml',
}


TRIGGER_ACTION = 'shakenfist/actions/pr-bot-trigger@main'


# What pr-bot-trigger's "Check trigger phrase" step actually matches:
# "@shakenfist-bot " followed by the trigger-phrase input. The workflow's
# own contains() guard has to agree with it exactly, or the two disagree
# about what fires.
MENTION = '@shakenfist-bot '


# The bot-comment exclusion. The automated review is model-generated text
# posted to the pull request by a bot, and contains() does not care that a
# quoted trigger phrase sits inside a code fence.
BOT_EXCLUSION = "github.event.comment.user.type != 'Bot'"


CONTAINS_RE = re.compile(
    r"contains\(\s*github\.event\.comment\.body\s*,\s*'([^']*)'\s*\)")


# Where the bot commands are written down for people. Every mention in
# it is inside backticks, which is what makes them findable.
CI_DOC = os.path.join('docs', 'developer_guide', 'ci.md')


DOCUMENTED_RE = re.compile(r'`@shakenfist-bot ([^`]+)`')


GH_WORKFLOW_RUN_RE = re.compile(r'gh workflow run\s+(?:--\S+\s+\S+\s+)*([\w.-]+\.ya?ml)')


def _repo_root():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(os.path.dirname(here))


def _workflow_dir():
    return os.path.join(_repo_root(), '.github', 'workflows')


def _triggers(workflow):
    """The workflow's trigger events, always as a dict keyed by event name.

    Two normalisations, and both of them are the difference between this
    file testing the tree and this file testing only the files it already
    knows about.

    YAML 1.1 reads a bare "on" as the boolean true, which is what
    yaml.safe_load implements and what GitHub's own parser does not.

    And "on:" takes three shapes, not one. "on: push" is a string,
    "on: [push, issue_comment]" is a list, and only the block form is a
    dict. Returning them unnormalised meant the caller's isinstance
    check dropped the other two silently -- so a new bot command
    written "on: [issue_comment]" would have been excluded from every
    assertion here, with nothing failing to say so. That is precisely
    the workflow this file exists to cover.
    """
    triggers = workflow.get('on', workflow.get(True))
    if isinstance(triggers, str):
        return {triggers: None}
    if isinstance(triggers, list):
        return {trigger: None for trigger in triggers}
    return triggers or {}


class BotCommandWorkflowSeamsTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.root = _repo_root()
        self.workflows = {}
        for name in sorted(os.listdir(_workflow_dir())):
            if not name.endswith(('.yml', '.yaml')):
                continue
            with open(os.path.join(_workflow_dir(), name)) as f:
                parsed = yaml.safe_load(f)
            if 'issue_comment' in _triggers(parsed):
                self.workflows[name] = parsed

    def _trigger_job(self, name):
        """The job which runs pr-bot-trigger, found rather than named."""
        for job_name, job in self.workflows[name]['jobs'].items():
            for step in job.get('steps', []):
                if step.get('uses') == TRIGGER_ACTION:
                    return job_name, job, step
        self.fail(
            '%s is started by a pull request comment but no job in it uses '
            '%s, so it hand-rolls the phrase match, the collaborator check '
            'and the fork guard -- and does not inherit fixes to any of '
            'them.' % (name, TRIGGER_ACTION))

    def test_every_known_bot_command_workflow_was_found(self):
        # The derivation above is the thing every other test in this file
        # rests on, so it is checked rather than trusted. A rename, a
        # rewritten "on:" block, or a yaml.safe_load quirk that made
        # _triggers() return None would otherwise leave every test below
        # iterating an empty dict and passing.
        missing = KNOWN_BOT_COMMAND_WORKFLOWS - set(self.workflows)
        self.assertEqual(
            set(), missing,
            'these workflows are no longer detected as issue_comment '
            'triggered, so nothing below is testing them: %s'
            % ', '.join(sorted(missing)))

    def test_every_bot_command_uses_the_shared_trigger_action(self):
        for name in self.workflows:
            self._trigger_job(name)

    def test_every_bot_command_ignores_comments_written_by_a_bot(self):
        for name in self.workflows:
            job_name, job, _ = self._trigger_job(name)
            self.assertIn(
                BOT_EXCLUSION, job.get('if', ''),
                'the %s job in %s does not exclude comments posted by a '
                'bot, so model-generated text quoting its trigger phrase '
                're-fires it.'
                % (job_name, name))

    def test_every_bot_command_only_fires_on_pull_requests(self):
        # issue_comment covers issues as well as pull requests, and the
        # downstream jobs all read github.event.issue.number as a PR number.
        for name in self.workflows:
            job_name, job, _ = self._trigger_job(name)
            self.assertIn(
                'github.event.issue.pull_request', job.get('if', ''),
                'the %s job in %s fires on issue comments as well as pull '
                'request comments' % (job_name, name))

    def test_the_guard_phrase_matches_the_action_phrase(self):
        # The job's contains() decides whether a runner is claimed at all;
        # the action's trigger-phrase decides whether anything happens once
        # it is. If the two drift apart the workflow either burns a runner
        # to be refused by its own action, or claims one for a phrase the
        # action never advertised.
        for name in self.workflows:
            job_name, job, step = self._trigger_job(name)
            found = CONTAINS_RE.findall(job.get('if', ''))
            self.assertEqual(
                1, len(found),
                'the %s job in %s does not guard on exactly one comment '
                'phrase, so which phrase claims a runner is unclear'
                % (job_name, name))
            self.assertEqual(
                MENTION + step['with']['trigger-phrase'], found[0],
                'the %s job in %s claims a runner for %r while '
                'pr-bot-trigger matches %r'
                % (job_name, name, found[0],
                   MENTION + step['with']['trigger-phrase']))

    def test_the_documented_commands_are_the_implemented_ones(self):
        # The drift this repairs is the one that produced the finding:
        # ci.md advertised a bot command whose workflow had been retired,
        # so a reader was told to type a phrase nothing listened for.
        # Both halves matter -- an undocumented command is a feature
        # nobody can find, and a documented one that does not exist is
        # an instruction that fails silently -- so this compares the two
        # sets rather than checking one direction.
        with open(os.path.join(self.root, CI_DOC)) as f:
            documented = set(DOCUMENTED_RE.findall(f.read()))

        implemented = set()
        for name in self.workflows:
            _, _, step = self._trigger_job(name)
            implemented.add(step['with']['trigger-phrase'])

        self.assertEqual(
            implemented, documented,
            'the bot commands in %s and the trigger phrases in '
            '.github/workflows/ disagree. Documented but not '
            'implemented: %s. Implemented but not documented: %s.'
            % (CI_DOC,
               ', '.join(sorted(documented - implemented)) or 'none',
               ', '.join(sorted(implemented - documented)) or 'none'))

    def test_documented_dispatches_name_dispatchable_workflows(self):
        # ci.md tells a reader to start CI by hand; if the workflow it names
        # is renamed or loses its workflow_dispatch trigger the instruction
        # fails with nothing listening.
        with open(os.path.join(self.root, CI_DOC)) as f:
            text = f.read()
        named = set(GH_WORKFLOW_RUN_RE.findall(text))
        mentions = text.count('gh workflow run')
        self.assertTrue(
            named, 'no `gh workflow run <file>` found in %s' % CI_DOC)
        self.assertEqual(
            mentions, len(GH_WORKFLOW_RUN_RE.findall(text)),
            '%s has a `gh workflow run` the dispatch pattern cannot parse'
            % CI_DOC)

        for name in sorted(named):
            path = os.path.join(self.root, '.github', 'workflows', name)
            self.assertTrue(
                os.path.exists(path),
                '%s documents a dispatch of the missing workflow %s'
                % (CI_DOC, name))
            with open(path) as f:
                parsed = yaml.safe_load(f)
            self.assertIn(
                'workflow_dispatch', _triggers(parsed),
                '%s documents dispatching %s, which has no '
                'workflow_dispatch trigger' % (CI_DOC, name))
