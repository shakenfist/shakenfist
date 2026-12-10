# Audit: Security policy

## What we check

Every public repository has a `SECURITY.md` at its top level, copied
from `templates/security-policy/SECURITY.md`, and has GitHub private
vulnerability reporting enabled.

* **The file is the template's.** Everything outside the
  per-repository section, the lines strictly between
  `<!-- per-repository section: begin -->` and
  `<!-- per-repository section: end -->`, must match the template once
  its `{{REPO}}` placeholder is replaced with the repository's name.
  The marker lines themselves are compared too, and a copy without
  exactly one of each fails. A `{{` left anywhere is a placeholder
  nobody filled in. A policy at `.github/SECURITY.md` or
  `docs/SECURITY.md`, which GitHub would also publish, fails with a
  finding that says to move it.
* **Private vulnerability reporting is enabled**, read from
  `GET /repos/{org}/{repo}/private-vulnerability-reporting`. The file
  sends reporters to `/security/advisories/new`, and while the setting
  is off that page answers 404 to anyone without access to the
  repository, so a repository with the file and not the setting has a
  policy nobody outside can follow. That is why the two are one
  criterion rather than two.

Private repositories are `not_applicable`, decided from the
repository's visibility as GitHub reports it at the time of the run:
GitHub offers private vulnerability reporting on public repositories
only, and a private repository has no outside reporter to direct. A
query for the visibility or for the setting that fails, or that answers
something other than true or false, is reported as `error`.

## Why the policy says what it says

Shaken Fist had no stated policy until December 2026 (shakenfist#5227).
instar had one of its own, which pointed at the private reporting form
while the setting that makes the form work was off, and promised a
48-hour acknowledgement. The template replaces both with one policy,
so a reporter meets the same promises whichever repository they find
first.

The shape is the coordinated vulnerability disclosure that the OpenSSF
recommends for open source projects, which is itself a lightweight
reading of ISO/IEC 29147 and 30111. The choices made within it:

* **Reports go to GitHub private vulnerability reporting, and nowhere
  else.** A report arrives as a draft security advisory, and the fix,
  the CVE request, the credit and the publication all happen on that
  advisory. There is no mailbox to staff or to lose reports in. The
  cost is that a reporter needs a GitHub account, which for these
  projects is not a real barrier.
* **The response times are ones a volunteer project keeps:**
  acknowledgement within five business days and an assessment within
  14 days. A policy that promises less and keeps it is worth more to a
  reporter than one that promises 48 hours and misses it.
* **The embargo defaults to 90 days**, the figure most researchers
  already expect, shorter when a fix ships sooner and longer only by
  agreement with the reporter.
* **A reporter who hears nothing may say so in public**, without
  details. Without that a report lost in a notification queue has no
  way back.
* **No legal safe-harbour language.** It is a promise about legal
  action, which is not this repository's to make.

Supported versions and scope differ between repositories, so they live
in the per-repository section. The template's own text there is the
short form, which suits most repositories as it stands: fixes land on
the default branch, and only the latest release series is supported. A
repository with a security model worth stating -- shakenfist, instar,
development -- adds a scope there and links its own documentation.

## Template

Template: `templates/security-policy/`
See: `templates/security-policy/README.md`

To enable private vulnerability reporting from the CLI:

```bash
gh api -X PUT repos/shakenfist/<repo>/private-vulnerability-reporting
```

Or in the GitHub UI: Settings > Advanced Security > Private
vulnerability reporting > Enable.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#security-policy).
