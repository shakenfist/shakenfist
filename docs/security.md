---
title: Security
---
# Reporting a security vulnerability

If you have found a security vulnerability in Shaken Fist, or in any of
its components, please report it privately through GitHub's private
vulnerability reporting rather than in a public issue:

<https://github.com/shakenfist/shakenfist/security/advisories/new>

Use the repository that holds the code with the problem: every public
Shaken Fist repository has the same **Report a vulnerability** button
on its **Security** tab. If you are not sure which repository that is,
report it against `shakenfist/shakenfist` and we will move it.

## The policy

Every public Shaken Fist repository carries a `SECURITY.md` with the
same policy, apart from the versions it supports and what it considers
in scope. Shaken Fist's own is
[SECURITY.md](https://github.com/shakenfist/shakenfist/blob/develop/SECURITY.md).
In short:

* We acknowledge a report within five business days, and tell you
  within 14 days whether we consider it a vulnerability and how severe
  it is.
* We fix it in private, then publish the fix, a release and a GitHub
  security advisory together, and request a CVE identifier for the
  advisory.
* We follow coordinated disclosure, with a default embargo of 90 days
  from the report, and credit the reporter unless they would rather we
  did not.
* For Shaken Fist itself, the latest release series and `develop`
  receive security fixes. Older release series do not.

Shaken Fist is maintained by volunteers, so these are best-effort
commitments, but they are the ones we work to.

## What counts as a vulnerability

The trust boundaries Shaken Fist enforces -- namespace isolation,
authentication, the handling of credentials, and the VDI console token
model -- are described in the [security model](developer_guide/security_model.md).
Breaking one of them is a vulnerability. Anything that needs the
`system` namespace or root on a hypervisor node is not, because Shaken
Fist trusts both. Vulnerabilities in QEMU, libvirt, the kernel and the
other components Shaken Fist uses but does not ship belong with those
projects, unless Shaken Fist's configuration of them is the cause.

## Published advisories

Advisories are published on each repository's **Security** tab. Shaken
Fist's are at
<https://github.com/shakenfist/shakenfist/security/advisories>.

## How the policy is kept consistent

The policy is one template, kept in
[`shakenfist/development`](https://github.com/shakenfist/development/tree/main/templates/security-policy),
and a weekly consistency audit checks every public repository's copy
against it and checks that private vulnerability reporting is enabled.
Why the policy makes the commitments it does is in
[the audit's specification](https://github.com/shakenfist/development/blob/main/docs/audits/security-policy.md).
