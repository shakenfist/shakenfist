# Audit: Links to mach33labs.com

## What we check

[mach33labs.com](https://mach33labs.com/) is where commercial support
for Shaken Fist projects is offered, and it ranks and is found through
the links that point at it. A person who finds a repository, a Python
package or a crate has to be able to get from there to it, so every
public repository links to it in two places. Each place is its own
check and its own column on the compliance page.

mach33labs.com has one *sheet* per flagship project, at
`https://mach33labs.com/projects/<repository name, lowercase>/`. Which
sheets exist is read from `https://mach33labs.com/sitemap.xml`, a
sitemaps.org `<urlset>`, once per run and only when a verdict turns on
it. A URL that is already the repository's sheet, or on a project site
below, or nowhere near mach33labs.com, is decided without it.

One rule decides whether a URL is an acceptable link, and both checks
apply it:

* it is on `https://mach33labs.com/` (the scheme and host exactly;
  `www.` and `http://` are not), or
* it is on a project site that itself links to mach33labs.com. The set
  is `LINKING_PROJECT_SITES` in
  `scripts/audit/checks/mach33labs_links.py`, and today it is
  `https://shakenfist.com/` alone, whose footer says Shaken Fist is a
  mach33labs project. An origin belongs in the set only while every
  page on it carries that link, and
* where the URL is on mach33labs.com and the site has a sheet for this
  repository, it is that sheet and not the home page or another page.

A repository that is part of another project links that project's
sheet. `kerbside-client` is the Python client for `kerbside`,
documented and supported with it rather than as a project of its own,
so mach33labs.com has no sheet for the client and is not going to have
one. Without being told, the rule reads the server project's sheet as
another project's page and asks for a client sheet that would 404.
Which sheet covers a repository is its `mach33labs_sheet` entry in
`REPO_OVERRIDES` in `scripts/audit/repo.py`, and it replaces the
repository's own name everywhere the rule above says "this
repository": the covering sheet is what passes, the sitemap is asked
about the covering project, and a sheet named for the repository
itself fails like any other project's.

### GitHub Website field (`mach33labs-homepage`)

The repository's `homepage`, which GitHub shows as its Website, is set
and satisfies the rule. A project with its own site passes with it:
`shakenfist` points at `https://shakenfist.com/`.

Read from `GET /repos/{org}/{repo}`. Private repositories are
`not_applicable`, decided from the visibility GitHub reports at the
time: there is no public Website field for a reader to follow.

### Package manifest (`mach33labs-package-urls`)

* **Python:** `pyproject.toml` `[project.urls]` has at least one entry
  whose URL is on `https://mach33labs.com/`, and the sheet where the
  repository has one, else any page such as
  `https://mach33labs.com/work-with-us/`. This is required even where
  `Homepage` is shakenfist.com, because `[project.urls]` takes several
  entries, so a project site does not stand in for it here.
* **Rust:** every crate the project publishes has a `homepage` that
  satisfies the rule above, because Cargo has one homepage field and so
  cannot carry both links. The workspace is found the way the other
  Rust criteria find it (`rust_root_manifest()` in
  `scripts/audit/files.py`): the root `Cargo.toml`, or `src/Cargo.toml`
  where there is no root one, which is how `instar` is laid out. The
  crates in scope are that manifest's own `[package]`, if it has one,
  and each member its `[workspace] members` lists (paths relative to the
  manifest, with `*` globs matched a segment at a time) less its
  `exclude`. A crate is out of scope when it says `publish = false` or
  `publish = []`, directly or as `publish.workspace = true`. A crate's
  homepage is its `[package].homepage`, or `homepage.workspace = true`
  followed to the workspace's `[workspace.package].homepage`. Findings
  name each failing manifest, five at most, then a count.
* A repository with both manifests must pass both; the finding names
  each that fails. A repository with neither, or with a
  `pyproject.toml` that is tool configuration only (no `[project]`
  table) or declares `urls` as `dynamic`, is `not_applicable`, and so
  is a private repository, which publishes no package.

## What it does not cover

* Only the one Rust workspace is read. Side workspaces -- instar's
  `prototypes/*`, a `fuzz/` crate, `crates/guest-protocol` -- are not,
  and neither is a crate that is only a path dependency and not listed
  as a member. A workspace whose members are all unpublished is
  `not_applicable`, not a pass.
* Only the homepage URL is read, never what is at the end of it: a
  project site is trusted to link back because it is in the set, and a
  sheet that is in the sitemap is trusted to exist.
* A URL that is another project's sheet fails: it names which project it
  is for, so no fetch is needed to decide it. Which project covers a
  repository is read from `REPO_OVERRIDES` and never from the site, so
  a sheet that starts covering a second repository is recorded here by
  hand.
* Other manifests (`package.json`, a Dockerfile's `LABEL`s, a
  `setup.cfg`) are not read.
* The links in a README, and whether the project site's footer still
  carries its line, are not measured.

## Network failures

A sitemap index is not followed and is a non-transient `error`, so the
scheduled run fails loudly rather than excusing it for ever.
A sitemap that cannot be fetched -- a 404, because the site has not
published one yet, an error status, a timeout, or a page that is not a
urlset -- is reported as `error`, not `fail`, and only for a repository
whose verdict needed the sitemap: it says nothing about the repository.
The same holds for a GitHub API call that fails. Both checks are in
`NETWORK_CHECKS`, so the scheduled run warns rather than failing the
leg. See *What each status means* in
[consistency-audits.md](/components/development/consistency-audits/).

## Template

No template -- these are repository settings and manifest fields.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#mach33labs-links).
