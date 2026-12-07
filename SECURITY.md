# Security policy

## Reporting a vulnerability

Please report security vulnerabilities privately, through GitHub's
private vulnerability reporting:

<https://github.com/shakenfist/shakenfist/security/advisories/new>

The same form is behind the **Report a vulnerability** button on the
repository's **Security** tab. Please do not report a vulnerability in
a public issue, pull request or discussion: those are visible to
everyone the moment they are posted.

A useful report says:

* which release, version or commit you found the problem in;
* what the problem is, and what an attacker could do with it;
* how to reproduce it, as precisely as you can;
* whether anyone else knows about it, and whether you intend to
  publish it yourself; and
* how you would like to be credited, if at all.

If you are not sure whether something is a security problem, report it
privately anyway. We would much rather close a private report than
find a vulnerability described in a public issue.

This policy covers the code in this repository. It does not cover
deployments of that code run by other people: a problem specific to
one of those belongs with whoever operates it.

## What happens next

Shaken Fist is a small project maintained by volunteers, so these are
best-effort commitments rather than guarantees. They are the ones we
work to:

* We will acknowledge your report within five business days.
* Within 14 days of the report we will tell you whether we consider it
  a vulnerability, and how severe we think it is.
* We will keep you informed while we work on a fix, and may ask you to
  help confirm that it works.
* We will develop the fix in private, then publish the fix, a release
  carrying it and a GitHub security advisory together. We request a
  CVE identifier through GitHub for each advisory we publish.
* We will credit you in the advisory, unless you ask us not to.

We follow coordinated disclosure, with a default embargo of 90 days
from the report. If a fix is ready sooner we will publish sooner. If a
fix needs longer, we will tell you before the 90 days are up and agree
a new date with you. If a vulnerability is being actively exploited,
or is already public, we may publish before the embargo ends, and will
tell you first.

If you have heard nothing after five business days, please open a
public issue saying that you have sent a private report and would like
someone to look at it. Say only that a report exists, not what it is
about.

Published advisories are listed at
<https://github.com/shakenfist/shakenfist/security/advisories>.

<!-- per-repository section: begin -->
## Supported versions

| Version | Supported |
|---------|-----------|
| The latest release series, as listed on the [releases page](https://github.com/shakenfist/shakenfist/releases) | Yes |
| `develop` | Yes |
| Older release series | No: please upgrade |

Fixes land on `develop` first, and ship in a release of the latest
series.

## Scope

The trust boundaries Shaken Fist enforces are described in its
[security model](docs/developer_guide/security_model.md). Breaking one
of them is a vulnerability. For example:

* a caller in one namespace reading, changing or deleting another
  namespace's objects, or acting with authority it was never granted;
* getting past authentication, or using a token after the key that
  minted it has been rotated, deleted or has expired;
* credentials or other secrets reaching events, logs or API responses;
* an instance affecting its hypervisor, or other instances, through
  something Shaken Fist configures: networking, consoles or the agent
  side channel; and
* forging or replaying a VDI console token.

These are not vulnerabilities in Shaken Fist:

* anything that needs the `system` namespace or root on a hypervisor
  node, both of which Shaken Fist trusts;
* a vulnerability in QEMU, libvirt, the kernel or another component
  Shaken Fist uses but does not ship, unless Shaken Fist's
  configuration of it is the cause. Please report those to the
  component's own project; and
* a deployment's own configuration choices, such as exposing its
  MariaDB database to untrusted networks.
<!-- per-repository section: end -->
