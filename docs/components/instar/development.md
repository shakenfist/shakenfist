# Development

How to build, check and release instar. See
[AGENTS.md](https://github.com/shakenfist/instar/blob/develop/AGENTS.md)
for conventions and the Claude Code skills, and
[testing.md](/components/instar/testing/) for the integration test suite in detail.

## The parts of this guide

| Page | What it covers |
|------|----------------|
| [Building, containers and toolchains](/components/instar/development/building/) | Building instar, the Makefile targets, the repository layout, RPM dependency generation, toolchain pinning and the prototypes |
| [Code conventions and checks](/components/instar/development/conventions/) | The pre-commit hooks, the source file size and function length ratchets, diagrams, the CI tooling guards and the scripts in `tools/` |
| [CI and GitHub automation](/components/instar/development/ci/) | Self-hosted runners, the merge queue, dependency updates, automated review and every workflow file |
| [Releases](/components/instar/development/releases/) | How a release is proposed, tagged, built and published |
