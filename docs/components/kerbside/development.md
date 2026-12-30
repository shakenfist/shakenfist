# Development

Developer-facing notes for working on Kerbside itself. See
[AGENTS.md](https://github.com/shakenfist/kerbside/blob/develop/AGENTS.md)
for the conventions and common-task recipes, and
[testing.md](/components/kerbside/testing/) for running the test suite, the test
harnesses, and the CI lanes.

## Database migrations

Kerbside uses Alembic for database schema migrations. The migration
files are located in the `kerbside/migrations/versions/` directory.
They live inside the package so that they ship in the wheel and
`kerbside db upgrade` can run them from an install with no
repository checkout present. Shipping a root-level `alembic/` as data
instead was rejected: files outside the package cannot be addressed
with `importlib.resources`, so every install would need a resolution
hack to find them.

There are two copies of `alembic.ini`. The one at the repository root
serves the bare `alembic` CLI below, and the one in
`kerbside/migrations/` ships in the wheel for `kerbside db`. They differ
on purpose, and each file's header says how: most importantly, the
packaged copy omits `prepend_sys_path = .`, which in an installed
deployment would put the operator's working directory on `sys.path`
for every `kerbside db upgrade`. A unit test asserts that omission. The
root copy is kept, rather than routing developers through `kerbside db`
as well, because `alembic revision` has no `kerbside` equivalent and
developers would need both tools anyway.

`kerbside/migrations/env.py` sets `target_metadata = None`, so
`alembic revision --autogenerate` does not work; migrations are written
by hand.

### Creating a new migration

```bash
cd /path/to/shakenfist/kerbside
alembic revision -m "description_of_your_changes"
```

This will create a new migration file in
`kerbside/migrations/versions/`. Edit the generated file to add your
schema changes in the `upgrade()` and `downgrade()` functions.

Example:

```python
def upgrade() -> None:
    op.add_column('table_name', sa.Column('column_name', sa.Type()))

def downgrade() -> None:
    op.drop_column('table_name', 'column_name')
```

### Applying migrations

To apply all pending migrations:

```bash
alembic upgrade head
```

To rollback one migration:

```bash
alembic downgrade -1
```

**Note:** Alembic automatically uses the database URL from the
kerbside configuration, so ensure your kerbside config is properly set
up before running migrations.

### Applying migrations to a deployment

The bare `alembic` commands above need a repository checkout, because
they read `alembic.ini` from the repository root. A deployment installed
from a wheel has neither, and uses the CLI instead:

```bash
kerbside db upgrade                        # to head
kerbside db upgrade --revision <revision>  # to a specific revision
kerbside db downgrade --revision <revision>
```

These resolve the migration scripts from inside the installed package,
so they work from any working directory. Both take the database URL from
`SQL_URL`, exactly as the `alembic` commands do, so the same environment
or `/etc/kerbside/kerbside.ini` configuration applies -- see
[configuration.md](/components/kerbside/configuration/).

`downgrade` requires `--revision` and has no default. A downgrade with
an implied target is too easy to run against the wrong database.

Note that a percent sign in `SQL_URL` -- which is what an operator gets
from percent-encoding `@`, `/`, `#` or `!` in a database password -- is
escaped for Alembic automatically. No special handling is needed in the
configuration.

## Common development tasks

These are the paths through the code that get walked most often.
Database migrations have their own section above, and the Rust proxy
its own below.

### Adding a new source type

1. Create a new file in `kerbside/sources/`.
2. Inherit from `BaseSource` (see `kerbside/sources/base.py`).
3. Implement `__call__()` to yield console entries.
4. Register the type in `kerbside/sources/__init__.py`'s
   `driver_class()`. The scrape loop and both minting paths look
   drivers up there, so a class that is not added is never
   instantiated -- and nothing else reports its absence.
5. If the platform issues per-session SPICE tickets, set
   `MINTS_TICKETS = True` and implement `mint_console_ticket()`. See
   `kerbside/sources/base.py` and
   [proxy-architecture.md](/components/kerbside/proxy-architecture/#minting-a-backend-ticket-during-authorization).

Document the new `type:` and its options in
[console-sources.md](/components/kerbside/console-sources/), which is the reference an
operator reads. The `add-source-type` Claude skill walks the whole
workflow.

### Adding a new API endpoint

1. Create a Flask-RESTful Resource class in `kerbside/api.py`.
2. Add the route in the `api.add_resource()` section.
3. Decorate authenticated endpoints with `@jwt_required()`.
4. Return both HTML and JSON responses where appropriate.

### Changing the gRPC contract

The `KerbsideProxy` control-plane service is defined in
`kerbside/rpc/kerbside.proto`. The generated Python stubs are
committed alongside it, so after editing the proto regenerate them:

```bash
tox -egenprotos   # tools/dev/gen-protos.sh: grpc_tools.protoc + import fixups
```

Implement handlers in `kerbside/rpc/servicer.py`; the server is hosted
over a unix socket by `kerbside/rpc/server.py`, started from
`daemon_run`. Keep the runtime pair (`grpcio`, `protobuf`) and the
generator pair (`grpcio-tools`, `mypy-protobuf`) pinned in lockstep, or
regeneration stops being deterministic -- the Rust side has the same
rule for its own generator, under "Building the Rust proxy" below. A
proto change also moves the contract hash, which means the daemon and
the proxy are upgraded together.

### Modifying SPICE protocol handling

SPICE wire-format parsing lives in the Rust proxy, which reuses ryll's
`shakenfist-spice-protocol` crate (an exact crates.io pin in
`Cargo.toml`); the L1 firewall grammar is in
`rust/kerbside-proxy/src/allowlist.rs`. The protocol reference is under
[spice/](/components/kerbside/spice/protocol-overview/), and the external source of truth
is <https://www.spice-space.org/spice-protocol.html>.

## Diagrams in the documentation

Diagrams in `docs/` are [mermaid](https://mermaid.js.org/) fenced
blocks, which GitHub renders natively -- not ASCII art. Prefer a
vertical flow (`flowchart TD`, `stateDiagram-v2`, `erDiagram`) so a
diagram stays readable on a narrow page; `sequenceDiagram` is the
right choice for a message exchange between two peers.

Two kinds of fenced block in `docs/spice/` are deliberately *not*
diagrams and stay as plain text: the `Offset Size Type Field` byte
tables that document a wire structure field by field, and the
byte-layout boxes in
[spice/protocol-overview.md](/components/kerbside/spice/protocol-overview/). Mermaid's
`packet` diagram is the only construct that fits the latter, and
GitHub's mermaid version does not reliably support it yet, so the
ASCII survives until that changes.

No CI lane validates the diagrams -- a syntax error renders as an
inline error box on GitHub rather than failing a check. To check a
diagram before pushing, run mermaid-cli over the markdown file that
contains it; mmdc renders each fenced mermaid block and exits non-zero
on a syntax error, which is the actual check:

```shell
npx -p @mermaid-js/mermaid-cli mmdc -i docs/index.md -o /tmp/index-rendered.md
```

## Documentation site navigation

`docs/` is synchronised into shakenfist/shakenfist and published on
shakenfist.com by `tools/sync_component_docs.py` in
[shakenfist/actions](https://github.com/shakenfist/actions), which
also generates the site navigation. A directory without an
`order.yml` is listed alphabetically by each page's H1. A directory
with one is listed in the order it gives, under the titles it gives:

```yaml
- protocol-overview.md: Protocol overview
- spice-link-protocol.md: Link protocol and authentication
```

`docs/spice/` and `docs/use-cases/` carry one, so that the pages
build on each other in reading order. **A new page in either
directory must be added to its `order.yml`**; one that is not is
still published, and links to it still resolve, but it is missing
from the site navigation. `docs/deployment/` carries one too and is
under the same rule: each deployment page is added to it as it lands,
and it lists only pages that exist, because the sync prints a warning
for an entry whose page is missing.

Do not add an `order.yml` at the root of `docs/` without reading
the sync script first. There it is an allowlist: a root page it does
not list is not published at all, and a subdirectory without its own
`order.yml` (such as `plans/`) drops out of the navigation.

Section labels are the directory name title-cased (`spice/` shows
as "Spice"), and a directory's pages are always listed before its
subdirectories. Neither can be overridden from this repository yet.

## Use-case pages

`docs/use-cases/` holds one page per cloud or topology, answering
"is this for me?" rather than "what are the config keys?". They are
indexed under their own *Use Cases* heading in
[index.md](/components/kerbside/index/#use-cases), listed before the operator
documentation, because a prospective operator reads the first
question before the second. They live in a subdirectory rather than
flat in `docs/` because seven of them flat would bury the reference
material.

Every page carries the same six `##` headings, byte-identical and in
the same order: Value proposition, How it works, How to set it up,
User interaction model, Status and limitations, See also. `ovirt.md`
is the one to copy, and a new page is checked against it with

```shell
diff <(grep '^## ' docs/use-cases/ovirt.md) \
     <(grep '^## ' docs/use-cases/<new>.md)
```

Prose wraps at 64 columns, narrower than the rest of `docs/`, and
*How it works* opens with a mermaid `flowchart TD`. Let a section
that is genuinely short be short -- *How to set it up* for a
topology page is a `sources.yaml` with more than one entry in it,
which is a paragraph and not a procedure. Padding it to match the
cloud pages is worse than the asymmetry.

**Status and limitations is a table of what is *not* proven**, with
the columns `Limitation | Detail` and one row per claim. Not a prose
paragraph: a row either still applies or gets deleted, where a
paragraph rots quietly. Each detail says why it is a limitation and
cites the file or lane that makes it one, and the first row is the
most serious rather than the most recently discovered.

**The page owns the argument; the reference page owns the options.**
[console-sources.md](/components/kerbside/console-sources/) documents every source
option and field, and a use-case page that restates one creates two
copies of a security-relevant description that disagree within a
release. So the page states the shape of the flow and what it means
for where trust sits, then links the reference section for the
per-option and per-failure-mode detail. Where the framing itself is
on the reference page, it *moves* rather than being written twice.

That rule has one trap, and it has been fallen into: **declining to
describe a mechanism is not licence to deny it exists.** A page
written not to restate the Shaken Fist token exchange said instead
that the verification path does not call Shaken Fist, which the
signing-key rotation refetch in `kerbside/sf_token.py` makes false,
and the false sentence was load-bearing for both the availability
argument and the offline-verification security property. Where an
exception is material, name that it exists and link to it.

**A gap is recorded as a limitation, never as a recommendation.**
Where Kerbside does not solve something -- per-office placement
against OpenStack needs the user routed to their local instance, and
nothing here does that -- the page says so in the limitations table
and stops. Proposing DNS geo-routing or a load balancer Kerbside has
never been tested with is how a use-case page turns into untested
advice. "Not solved here" is the honest answer and the one that does
not rot.

Any sentence about the Kerbside-to-hypervisor leg is guarded: see
"Documentation checks" in [testing.md](/components/kerbside/testing/) before writing
one.

## Review tracking

Kerbside receives periodic whole-file human review in addition to the
usual review of changes at pull request time; the current state is in
[REVIEWS.md](https://github.com/shakenfist/kerbside/blob/develop/REVIEWS.md).
Which files count is set by `.vscode/review-scope.toml`: the
executable artifacts (Python, Rust, shell, JavaScript, protobuf), the
configuration that is executable in practice (CI workflows,
Dockerfiles, packaging and tool config), the Jinja templates that
render the web UI, and the Markdown documentation. Excluded, each
with a reason recorded in that file, are the plan archive in
`docs/plans/`, the generated protobuf stubs, the vendored sfui tree,
the exported GitHub configuration, `Cargo.lock`, the qcow2 test
fixtures, the performance-run screenshots, the copied Material icon
SVGs under `kerbside/api/templates/icons/`, and `AUTHORS` and
`LICENSE`. Anything matching neither list is reported by the
consistency audit's `review-scope-completeness` check, so a new file
type is a decision somebody makes rather than a silent omission.

The state (`REVIEWS.md`, `.vscode/*.weaudit*`) is maintained with
`tools/review-tracking.sh`, a wrapper around the shared helper in the
[shakenfist/development](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md)
repository. In a clone it is run by hand, not from git hooks: `prune`
after a pull to discard reviews of files that have since changed,
`stamp` before committing new review marks, `import` to claim files
byte-identical to ones already reviewed in shakenfist/development,
`regen` to rebuild `REVIEWS.md`, `next` to pick an unreviewed file,
and `status` to report effective coverage at HEAD. A seventh,
`scope-orphans`, belongs to maintaining the scope rather than to a
session: it lists tracked files that are in neither the include nor
the exclude list of `.vscode/review-scope.toml`, so nobody has
decided about them. On develop itself the `prune-reviews` workflow
runs `prune` and `import` after every push and once a day,
committing the result back as shakenfist-bot, and the weekly
consistency audit in shakenfist/development files an issue when five
or more in-scope files need review.

### A review session

Work on a clean tree, from a clone that has just pulled:

```bash
git pull
./tools/review-tracking.sh prune
```

The pull is load-bearing rather than hygiene. The `prune-reviews`
workflow commits prunes to develop between sessions, and marking
reviews on a clone that has not picked those up risks a review-state
commit that conflicts on push. If VSCode was already open, reload the
window so weAudit re-reads its state file -- it does not watch the
file for external changes.

Then pick files, read them, and mark each one reviewed with weAudit's
*Mark File as Reviewed*. Read in tranches, in the order below, which
puts the sessions most likely to find something first. Prefer working
through a tranche over `review-tracking.sh next`, which picks at
random and will scatter that order.

| # | Tranche | Why here |
|---|---------|----------|
| 1 | Application code: `kerbside/*.py`, `kerbside/sources/`, `kerbside/rpc/` | Every open security issue against this repository points somewhere in here, so it is the highest yield per line read. |
| 2 | The web surface: `kerbside/api/templates/`, `kerbside/rpc/kerbside.proto` | Autoescape and `\|safe` live here, and these files render what tranche 1 serves. Read them while that code is fresh. |
| 3 | Configuration that is executable in practice | `.gitleaks.toml` first: it decides what the credential scan catches, so an over-broad allow rule there is a hole that hides holes. Then `.pre-commit-config.yaml` and the workflows. |
| 4 | `tools/` | Shell and Python that CI executes, several with repository write access. `gitleaks-scan.sh`, `flake8wrap.sh` and `shellcheck-wrap.sh` gate other checks, and a bug in one of those is a silently disabled check. |
| 5 | Prose: repository root, `docs/`, `.claude/` | Drift here is real but not exploitable, and reading it after the code is what lets a reader tell that a document has gone stale. |
| 6 | `docs/spice/` and the unit tests | The protocol documents describe an external protocol rather than this repository's decisions, and the tests are read constantly in the course of other work. Last, honestly. |

Counts are deliberately not given: they move as marks land, as scope
changes and as `prune-reviews` runs, so each session derives its own
list rather than working from a number somebody wrote down. This
lists what is still outstanding in a tranche, with the prefix changed
to suit:

```bash
./tools/review-tracking.sh status | grep 'never reviewed' \
    | sed 's/.*: //' | grep '^kerbside/'
```

At the end of the session, stamp and commit. The stamp records each
newly reviewed file's blob SHA and date in the sidecar, regenerates
`REVIEWS.md`, and prints exactly what to `git add`:

```bash
./tools/review-tracking.sh stamp
git add .vscode/*.weaudit* REVIEWS.md
git commit
```

Two things make a session's work count for nothing if they are
missed. The tree must be clean when a file is marked, or the
committed tree will not match what was actually read. And the commit
must be signed:

```bash
git cat-file commit HEAD | grep -q '^gpgsig' && echo signed
```

That form works from any clone. `%G?` is the richer check once the
clone is configured for it, and "Signing review marks" below covers
both.

Findings go to issues, not into the same commit. A review session
produces marks, and where it finds something, a GitHub issue; the fix
is a separate change that gets reviewed on its own terms.

### Signing review marks

A review mark is an attestation, so the commit that introduces one
must be signed -- that signature is what binds the reviewer to the
exact content reviewed.

Review sessions run under a separate account, in a clone kept for
that purpose, and the signing configuration below belongs in **that**
clone rather than in a development one. `commit.gpgsign` applies to
every commit git makes, so setting it in a clone used for ordinary
work means signing ordinary work too, and blocking each commit on a
Sigstore login for no benefit -- only the commits that add marks
carry an attestation. Keeping the two clones separate makes that
split structural instead of something to remember.

In the review clone, then, check the configuration before stamping,
because an unsigned review commit records a mark that nothing
vouches for:

```bash
git config gpg.format x509
git config gpg.x509.program gitsign
git config commit.gpgsign true
git config tag.gpgsign true
```

Verify with `git log --format='%h %G? %s'`; review commits should
report `U` (signed, with gitsign's Fulcio chain not in a local trust
store) rather than `N` (unsigned). `gitsign` needs an interactive
Sigstore login on first use, so run `gitsign-credential-cache &` to
authenticate once per session instead of once per commit.

`%G?` is only meaningful in a clone that can interpret the signature.
It verifies against whatever `gpg.format` the clone has configured,
so in a development clone -- which sets none, and therefore defaults
to OpenPGP -- a perfectly good x509 signature is unparseable and
reports `N`, indistinguishable from no signature at all. To ask
whether a commit is signed from anywhere, look at the object rather
than at the verification result:

```bash
git cat-file commit <sha> | grep -q '^gpgsig' && echo signed
```

This distinction has already caused one wrong conclusion in this
repository's planning documents, so it is worth knowing before
auditing review history from a clone you do not review in.

The bot's `prune` commits are deliberately unsigned: pruning only
ever removes marks, so it cannot manufacture an attestation. Only
the commits that add marks need signatures.

## Vendored web assets

### sfui

`kerbside/api/static/sfui` is a vendored copy of
[shakenfist/sfui](https://github.com/shakenfist/sfui), the Shaken
Fist design system: design tokens (`tokens.css`), the shared page
stylesheet (`sf.css`), a theme boot script, the brand logo,
Lit-based web components such as `sf-tabs`, and the vendored Lit
and morphdom libraries those pages need. It is copied in verbatim
by sfui's own `tools/vendor.sh`, which also stamps the copy with
its source commit in `.sfui-commit`.

The design system's own `README.md` is vendored along with it, so
the full contract -- the token rules, what `sf.css` provides and
how its cascade layer works, and the component contract -- is
readable at `kerbside/api/static/sfui/README.md` without leaving
the repository.

Never edit anything under `kerbside/api/static/sfui/` in place:
change the canonical sfui checkout instead and re-vendor, or the
next sync will silently discard the local change. To re-vendor from
a clean, up-to-date sfui checkout:

```shell
tools/vendor.sh <path-to-kerbside>/kerbside/api/static/sfui
```

To check whether the vendored copy has drifted from canonical sfui
without copying anything:

```shell
tools/vendor.sh --check <path-to-kerbside>/kerbside/api/static/sfui
```

Both commands are run from the sfui checkout, not from kerbside.

Re-vendor from sfui's `develop` branch once the change you need has
merged there, not from the branch you made it on. The `sfui-vendor`
consistency audit compares `.sfui-commit` against canonical
`develop` and reports a copy that is behind it, so a stamp naming a
feature branch commit -- or an ancestor of a merge commit -- is
flagged even when every vendored file is byte for byte correct.

Kerbside's own CI deliberately does not run `tools/vendor.sh --check`.
It would clone sfui on every run to check what the weekly
`sfui-vendor` audit in shakenfist/development already checks, and
its "behind canonical" verdict would depend on whatever sfui's
`develop` happened to be that minute, so the same commit could pass
and then fail. The
`trailing-whitespace` and `end-of-file-fixer` hooks exclude the
directory for a related reason: a hook that tidied a vendored file
would make it read, to that audit and to `vendor.sh --check`, as a
local edit.

## The admin UI

The admin UI is server-rendered: `kerbside/api.py`'s Flask views
render five Jinja templates (`login`, `consoles`, `sessions`,
`sources` and `audit`), all extending `kerbside/api/templates/base.html`
and styled entirely by the vendored sfui copy. Every HTML page shares
its URL with a JSON twin chosen by the `Accept` header, and the CI
lane drivers under `tools/` use the JSON side, so a template change
must leave the twin byte for byte as it was. The cheapest proof is a
change that does not touch `kerbside/api.py`.

### Template conventions

- **Name every field a template renders; never iterate a context
  dict.** The HTML branches and the JSON twins share one export, and
  the exports are allowlists (`CONSOLE_PUBLIC_FIELDS` and
  `SOURCE_PUBLIC_FIELDS` in `kerbside/db.py`), but a source's export
  still carries its `url` and project fields beside what
  the sources page shows. The HTML smoke tests in
  `kerbside/tests/unit/kerbside/test_api_html.py` put sentinel secrets in their
  fixtures and assert that they never render.
- **Those smoke tests assert on fixture data, never on markup**, so
  that a template rewrite does not break them; their class docstrings
  carry the rule, and the one deliberate exception
  (`StaticAssetReferenceTestCase`, which checks that every `/static/`
  reference resolves to a file).
- **Asset URLs are root-relative absolute paths** (`/static/sfui/...`),
  not `url_for()`. Kerbside does not support being mounted under a URL
  prefix, and the templates do not pretend to.
- **Each page names itself in `{% block title %}`**, as
  `Kerbside <section>`. There is no `title` context variable: no view
  ever passed one, and a page's name is presentation.
- **Scripts are inline**, in the page's `{% block scripts %}` or a
  shared fragment under `templates/includes/`, written in the
  style already there (`var`, function statements, no arrow functions
  or template literals). `kerbside/api/static/` holds only the vendored
  copy.
- **Every inline `<script>` and `<style>` carries
  `nonce="{{ csp_nonce }}"`.** The Content-Security-Policy permits
  inline code only by that nonce, so one without it is silently
  refused by the browser while every unit test still passes. See
  "Security headers" below, which also names the test that refuses
  the omission.

### Security headers

Every response carries a `Content-Security-Policy`, plus
`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and
`Referrer-Policy: no-referrer`, from the `after_request` hook in
`kerbside/api.py`. The pages send these because they render strings
which come from the clouds -- console and source names, audit
messages -- so Jinja's autoescaping was the only thing between a
hostile name and markup injection, and nothing stopped an
authenticated page being framed by another origin
([#761](https://github.com/shakenfist/kerbside/issues/761)).

The policy is `default-src 'none'` with every kind of subresource
enumerated, and everything kerbside serves is first party. Inline
scripts and styles are permitted by a per-response nonce rather than
`'unsafe-inline'`, because the inline blocks are the point: permitting
them wholesale would permit an injected one too, which is the attack
the policy is for. An injected `<style>` is worth refusing on its own:
without `style-src`, CSS alone can reposition or overlay a control an
operator is about to click.

Two things the nonce does not cover. An inline event handler
(`onclick="..."`) and a `style="..."` attribute are refused outright
and no nonce can permit either, so a listener is delegated from a
nonced `<script>` and a rule goes in a nonced `<style>` block or in
sfui; `SecurityHeaderTestCase` asserts that no rendered page carries
one. And sfui's lit components style themselves through constructed
stylesheets, which `style-src` does not police, *only* where
`adoptedStyleSheets` exists: where it does not, lit injects a `style`
element into the shadow root and takes its nonce from
`window.litNonce`, so `base.html` sets that from the same per-response
nonce ahead of every component module. Without it those components
render unstyled on exactly the engines a Chromium check cannot see.

`SecurityHeaderTestCase` in `kerbside/tests/unit/kerbside/test_api_html.py`
asserts that every inline block on every page carries the nonce the
header names, that `window.litNonce` carries it too, that the nonce is
fresh per response, and that the policy admits no wildcard or
`unsafe-` keyword. That test is what makes a nonce policy safe to
maintain in a tree with no browser in CI
([#764](https://github.com/shakenfist/kerbside/issues/764)): without
it, a new inline script would be refused in a browser and nothing here
would say so.

Verified in Chromium when it landed: the login page and the console,
session and source pages load with no CSP violation, and with the
nonces stripped from the markup the same browser blocks four scripts
and two styles, which is the control that makes the clean run mean
something. The audit page was not loaded by hand; it carries
`base.html`'s and `poll.html`'s blocks and nothing of its own, and is
in both test matrices.

What no test here can see is what the vendored assets do at runtime:
the policy has no reporting endpoint, so a violation in a real
deployment is visible only to whoever has devtools open. Re-vendoring
sfui therefore means loading a page in a browser with the console
visible, because a component which grows an inline block of its own
would be refused with nothing in CI to say so.

### Navigation and the login page

The section navigation is anchors styled by sfui's `.sf-nav`, not the
`<sf-tabs>` component. `<sf-tabs>` implements the automatic-activation
tab pattern: its arrow keys change the selection, which is right for
swapping panels in one document and wrong for navigation, where every
arrow keypress would load a page. Its `role="tab"` buttons would also
promise a screen reader panels that are not there, could not be
middle-clicked or copied as links, and would need the `navitems` list
marshalled into an inline script. sfui's `docs/page-styles.md`
records the same reasoning from the design system's side.

The login page renders neither the navigation nor the logout button:
`Root.get` passes `navitems=[]`, and `base.html` gates both on it.
`navitems` stands in for "this session is authenticated" only because
`/` is the one page an unauthenticated visitor can reach -- every
other page answers a missing or expired token with a JSON 401 rather
than a redirect ([#762](https://github.com/shakenfist/kerbside/issues/762)).
A change that renders other pages to an unauthenticated visitor needs
an explicit flag instead.

### Disclosures rather than popovers and dropdowns

Detail that does not fit a table cell -- a console's recent audit
events, its token explanation, a source's CA certificate, a console's
terminate actions, each session's channels -- sits in a native
`<details class="sf-disclosure">`. A disclosure needs no script and no
positioning code, is keyboard operable for free, and keeps its
content as real markup rather than HTML packed into an attribute,
which is how the Bootstrap popovers it replaced carried it. sfui
deliberately has no dropdown or popover primitive. A popover
component over the browser's Popover API was considered and is the
option to reach for if disclosures ever prove clunky; nothing has
needed one yet.

Every disclosure's `id` is derived from its row (the source and
uuid, the session id, the source name), never generated, so the poll
below can match it across a morph.

### Destructive actions

Both terminate routes (`ConsolesTerminate` and `SessionTerminate`) are
POST, and answer a GET with 405. POST rather than DELETE because
neither is a clean delete of the resource its URL names:
`ConsolesTerminate` tears down every session of a console and returns
the tokens it affected. They keep their `Accept: text/html` 302 branch,
but the browser asks for JSON, so `fetch` has no redirect to follow.

The confirmation is two-step on the button itself -- the first
activation relabels it `Confirm?`, the second fires -- rather than a
modal, which would have needed a component sfui does not have. A
failed terminate relabels the button `Failed`, because silence after
a destructive click is the worst outcome and there is no toast to
report it in. The handler in `templates/includes/two-step-terminate.html`
disarms the button before it fires: a `fetch` does not navigate away,
so a button still armed while the request was in flight would fire a
second POST on a second click, and the poll would refuse to repaint it
for as long as it stayed armed.

The browser authenticates with the JWT cookie, so these POSTs are
covered by flask-jwt-extended's double-submit CSRF check, which is
what fixed the blind CSRF of
[#133](https://github.com/shakenfist/kerbside/issues/133). With
kerbside's wiring:

| Request | Result |
|---------|--------|
| GET with the cookie | 200: CSRF protection does not cover GET, hence the move to POST |
| POST with the cookie, no header | 401 `Missing CSRF token` |
| POST with the cookie and `X-CSRF-TOKEN` | 200 |
| POST with the cookie and a wrong token | 401 `CSRF double submit tokens do not match` |
| POST with `Authorization: Bearer`, no cookie | 200 |

Every row but the first is asserted in CI by
`CsrfEnforcementTestCase` in `kerbside/tests/unit/kerbside/test_api.py`, which
mints a real token and goes through the real verifier rather than
patching `verify_jwt_in_request` out as the rest of that file does. The
GET row is asserted as a 405 by `TerminateApiTestCase`, since the
routes refuse GET outright. Change this table and that test together.

Every row runs for `Accept: text/html` as well as for
`Accept: application/json`, because a browser is the only client the
check applies to at all. A refused CSRF is answered with the 401 and
the session cookies are left alone whichever was asked for: the session
authenticated, so sending that operator to the login page instead
would be indistinguishable from a session which had gone, and would
log out anyone whose `csrf_access_token` cookie had merely gone stale.
"When a session goes" below says how that split is kept. The accepted
row differs by content type only in what success looks like: an
accepted terminate answers a browser with a redirect back to the page
it came from, and an API client with a 200 and the token list.
"Previewing templates" below says where to look when a live terminate
returns an unexpected 401.

The proxy `.vv` download (`ConsolesProxyVirtViewer`) mints a console
token, so it is state-changing too, but it is also how every CI lane,
the demo and every API client get a console, with a Bearer token on a
GET. It therefore answers a GET only with an `Authorization` header
(`verify_bearer_token`), which no other site can make a browser send,
and a cookie session must POST it with the CSRF header
([#319](https://github.com/shakenfist/kerbside/issues/319)).
`SameSite=Lax` alone left a cross-site top-level navigation able to
mint. A refused cookie GET is a plain 401, never the login page:
that would clear the cookie, and let another site log the operator
out. A form POST would not do, because `JWT_CSRF_CHECK_FORM` is off,
so the consoles page's Proxy button is a `<button>` whose delegated
listener (`templates/includes/vv-download.html`) fetches the
file and hands it to the browser as a download. That is JavaScript no
CI lane runs in a browser
([#764](https://github.com/shakenfist/kerbside/issues/764)).
`ProxyVvCsrfTestCase` in `kerbside/tests/unit/kerbside/test_api_auth.py` holds
the server's half.

The direct `.vv` download (`/console/direct/<source>/<uuid>/console.vv`)
is split the same way, and for the same reason
([#865](https://github.com/shakenfist/kerbside/issues/865)). For a
source that mints tickets it rotates the console's SPICE password, so
under a cookie GET a page an administrator visited could drop live
sessions on a named console by navigating there: a denial of service,
not a disclosure, as the response cannot be read cross-origin. Being
administrator-only narrowed who could be made to do it, but not
whether it worked. The Direct button shares the Proxy button's
listener, which keys on `data-kb-vv-url` rather than on either route.
`DirectVvCsrfTestCase` holds the server's half.

### When a session goes

An operator's session can be expired, missing (the cookie cleared, or
never set in this browser) or unusable (a cookie which is not a token
at all). All three put a request which asked for HTML on the login
page and answer a request which asked for JSON with a 401, and
`verify_token` is where kerbside chooses between the two.

`shakenfist_utilities`' `generic_wrapper`, which wraps every resource
method, already redirected the expired and unusable cases for an HTML
request. It does not do so for a missing one, which is the case an
operator meets by navigating to a page after their session went, so
that answered a browser with JSON until
[#762](https://github.com/shakenfist/kerbside/issues/762).
`verify_token` now makes the choice itself for all three and re-raises
for everything else, which leaves the JSON refusals exactly where they
were.

The redirect for a GET carries the page that was asked for as
`/?next=<path>`, and a successful login goes there rather than to
`/source` ([#786](https://github.com/shakenfist/kerbside/issues/786));
a POST carries nothing, since returning to it would repeat nothing
useful. `safe_next` in `kerbside/api.py` admits only a path on this
site, so `?next=` cannot be an open redirect: a full URL, `//host`,
`///host`, `/\host` and a path holding a tab, newline or space are all
refused, because a browser turns each of the last four into a
scheme-relative URL. A refused value falls back to `/source`.
`NextAfterLoginTestCase` in `kerbside/tests/unit/kerbside/test_api_auth.py`
holds the list; add to it rather than loosening the check.

"Everything else" is the load-bearing half, and `api.NO_SESSION` is
an allowlist for that reason rather than flask-jwt-extended's
exception base class: a refusal which is not about the session must
reach `generic_wrapper`'s 401 rather than become a login page and a
logout. `CSRFError` is the one that matters today -- see the matrix
under "Destructive actions" above -- and the rest of the library's
exceptions need a blocklist, a fresh-token requirement, a user loader,
a claims verifier or a query string token location, none of which
kerbside configures. `NoSessionTaxonomyTestCase` in
`kerbside/tests/unit/kerbside/test_api.py` fails when a library upgrade adds an
exception that neither list has classified, which is the only moment
anybody will think about it.

`Root.get` recognises the same set, because it asks about a session
rather than requiring one: it renders the login page itself rather
than letting a dead cookie bounce off the generic wrapper and come
back to `/` a second time. Each of these paths clears the session
cookies on the way, so the next navigation is not refused for the same
reason -- but only if the request presented one. `SameSite=Lax`
withholds the cookie from a cross site POST, so such a request arrives
looking exactly like a session which is missing, and clearing
unconditionally would let a hostile page log an operator out of a
session it never saw. `clear_session_cookies` in `kerbside/api.py` is
the one place that decides.
`ExpiredSessionTestCase` in `kerbside/tests/unit/kerbside/test_api_html.py`
holds the whole matrix, over all four HTML pages including the audit
page.

### Page polling

Every page rendered with `refresh=True` polls instead of reloading.
`base.html` wraps the page body in `<main id="kb-content">` and
includes `templates/includes/poll.html`, which every 30 seconds
fetches the current URL, parses that element out of the response and
morphs it onto the live one with the vendored morphdom. These pages
previously used a `<meta http-equiv="refresh">`; the morph cycle
exists so that scroll position, selection, focus, an open `<details>`
disclosure and a half-confirmed terminate all survive a tick instead
of being reset by a reload.

Two consequences bind anything added to a polled page:

- **Never attach a listener to rendered content.** Morphing keeps
  live nodes alive across a tick, so a per-node listener added after
  one accumulates a duplicate on every tick. Delegate from
  `#kb-content` or above it, which is what every listener on those
  pages does.
- **A failed poll reports staleness rather than reloading.** A
  reload would trade a readable page for an error body, so the
  refresh stamp becomes `stale since <time>` and the next tick
  retries. A session which has gone is the exception: it answers an
  HTML request with a redirect to the login page, and the poll
  follows that (`resp.redirected`) by navigating there, rather than
  pinning a clock on a page the operator can no longer refresh or
  morphing a login form into a console table.

morphdom does not preserve a `<details>` element's open state by
itself. Version 2.7.7 special-cases only form fields, and its attribute
sync copies the incoming element's attributes onto the live one, which
would close every disclosure an operator opened and re-open every one
the server renders `open`. The poll's `onBeforeElUpdated` hook copies
the live state onto the incoming element first, and skips an armed
terminate button entirely, whose idle label a repaint would otherwise
restore while it still fired on the next click.

The poll is a template fragment included by `base.html`, not a static
file, for the same reason as every other script on these pages (see
"Template conventions" above). Whether it should become a shared sfui
helper, now that both kerbside and private-ci's conductor dashboard run
a fetch-and-morph loop, is
[shakenfist/sfui#83](https://github.com/shakenfist/sfui/issues/83).

## Previewing templates

sfui has no CI of its own, and nothing in kerbside's tox lanes lints
templates or CSS -- flake8 and the unit tests cover Python, and the
HTML smoke tests deliberately assert on fixture data, never on
markup. The only safety net for a converted page's chrome is a human
looking at rendered pixels, in both palettes, without having to stand
up a deployed kerbside first.

`tools/dev/preview-templates.py` renders a converted page through
`kerbside.api`'s own Flask test client -- so routing, context and
Jinja rendering are exactly what a real request would produce -- and
writes it next to a symlink of the real static tree, because the
templates reference their assets as root-relative absolute paths
(`/static/sfui/...`). Every page the app renders is supported, all
five of them on `base.html`: `login`,
which needs neither authentication nor the database; `consoles`,
whose fixtures render two consoles -- one with sessions and active
tokens, one with neither -- so a single screenshot shows both
terminate states (the two-step disclosure and the dim zero badge);
`sessions`, `sources` and `audit`, each rendered with fixtures that
similarly cover more than one branch (a plain and an errored,
no-CA source; several distinguishable audit events).

The script imports `kerbside.api`, so it needs an interpreter with
kerbside's dependencies installed. The tox environment already has
them, which makes `.tox/py3/bin/python` the interpreter to reach for
after any `tox -epy3` run; a virtualenv with `pip install -e .` works
just as well. A bare system `python3` will not.

```shell
tox -epy3  # only if .tox/py3 does not exist yet
.tox/py3/bin/python tools/dev/preview-templates.py login /tmp/preview
(cd /tmp/preview && python3 -m http.server 8099) &

chromium --headless --disable-gpu --no-sandbox \
    --hide-scrollbars --window-size=1280,1000 \
    --virtual-time-budget=4000 \
    --screenshot=/tmp/login-dark.png \
    http://localhost:8099/login.html

chromium --headless --disable-gpu --no-sandbox \
    --hide-scrollbars --window-size=1280,1000 \
    --virtual-time-budget=4000 \
    --blink-settings=preferredColorScheme=2 \
    --screenshot=/tmp/login-light.png \
    http://localhost:8099/login.html
```

Three details are easy to get wrong:

* Pick a port nothing else is using. 8099 is only an example, and a
  stale server left running from an earlier preview will happily
  serve 404s from a directory that no longer exists.
* Headless Chromium reports `prefers-color-scheme: dark` by default,
  so the plain run above exercises the dark palette;
  `--blink-settings=preferredColorScheme=2` is the only value that
  gives the light one.
* Serve the directory over HTTP, not `file://` -- the theme toggle
  is an ES module, and modules do not load from the `file://`
  scheme.

Then actually look at both PNGs.

A previewed polling page carries the same poll script a live page does,
so it will fetch its own static URL every 30 seconds; against the
statically served preview that returns identical content, which the
poll's own unchanged-content short-circuit skips, so it is harmless by
construction and needs no special handling.

This only covers what renders. The interactive paths -- submitting
a form, a wrong password, the theme toggle, logout -- still need a
browser against a running kerbside, or a hand-check of the relevant
`fetch` calls.

One of those `fetch` calls is worth flagging in advance: a terminate
click (`templates/includes/two-step-terminate.html`) fires a JSON
POST carrying an `X-CSRF-TOKEN` header, read from the non-HttpOnly
`csrf_access_token` cookie, because flask-jwt-extended requires the
double-submit header on cookie-authenticated POSTs. The JWT cookie
is also set `SameSite=Lax`. If a live terminate against a running
kerbside returns an unexpected 401, check for that header before
suspecting the JWT itself -- a missing or stale cookie is the usual
cause. `Authorization: Bearer` callers, such as the CI drivers under
`tools/`, never hit this check; flask-jwt-extended only applies CSRF
protection to cookie-borne tokens.

## Building the Rust proxy

The Rust SPICE proxy lives in `rust/kerbside-proxy/` (its own crate;
`.gitignore`d `target/`). Builds are wrapped in Docker via the crate's
Makefile, which mounts the repo root so the crate can reach
`kerbside/rpc/kerbside.proto`:

```bash
make -C rust/kerbside-proxy build   # cargo build in the kerbside-proxy-dev image
make -C rust/kerbside-proxy test    # cargo test
make -C rust/kerbside-proxy fmt     # cargo fmt, rewriting in place
make -C rust/kerbside-proxy lint    # cargo fmt --check + clippy -D warnings
```

The `rustfmt` pre-commit hook runs `make -C rust/kerbside-proxy fmt-check`
on any commit touching the crate's `.rs` files, so it needs Docker but no
host Rust toolchain. It is the same check that opens the CI job, which
otherwise fails there before clippy or a test has run.

Add `FEATURES=transcode` to any of them to include the experimental
transcoding display channel, which is off by default and never in release
wheels; see
[Transcoding the display channel](/components/kerbside/proxy-architecture/#transcoding-the-display-channel-experimental).
Its first build compiles openh264 from source.

The Docker base sets the floor the *built binary* needs, not just the
build: the Makefile writes `target/` back to the host, and
`proxy_supervisor.find_proxy_bin()` then execs it on your own machine.
The image is `rust:slim-trixie`, so that floor is glibc 2.41. On a host
older than that -- Debian 12 is 2.36, Ubuntu 24.04 LTS is 2.39 -- the
build succeeds and the daemon's child then dies with `version
GLIBC_2.4x not found`. Build the manylinux wheel with
`tools/release/build-proxy-wheel.sh` instead: zig pins it to glibc 2.28, which
runs everywhere the image's output does and then some. That is the same
property that makes the CI wheel correct for the oVirt lane's Rocky 8
target, which is glibc 2.28 exactly.

`build.rs` generates the tonic gRPC client from the same
`kerbside/rpc/kerbside.proto` the Python side uses (vendored protoc, no
system protobuf needed). The generator is `tonic-prost-build` and the
generated stubs name types from `tonic` and `tonic-prost`, so those
three crates (plus `prost`) **must be bumped together** — a runtime
crate that moves without its code generator emits stubs that will not
compile. The `tonic-prost-rust` group in `renovate.json` keeps Renovate
proposing them as one PR.

The crate depends on ryll's `shakenfist-spice-protocol` crate, and the
`transcode` feature on its `shakenfist-spice-renderer` and
`shakenfist-spice-compression` crates. All three are pinned exactly (`=`)
to the same crates.io release, and the `ryll` group in `renovate.json`
proposes each new ryll release as one pull request that moves all three
and the `Cargo.lock`. The exact pin is load-bearing: `dev-proxy-wheel.yml`
does not publish on a lockfile-only change, so a ryll update has to edit
`Cargo.toml`. To take ryll work that is not yet released, cut a ryll
release; a temporary git `rev` pin works too (rev-pin all three, or the
transcode build resolves two copies of the protocol crate), but Renovate
cannot bring it forward to the next release, so replace it with the release
once there is one.

CI runs fmt/clippy/test/build via `.github/workflows/rust.yml`; end-to-end
verification against qemu is [direct-qemu-harness.md](/components/kerbside/direct-qemu-harness/).

### Packaging and release

How the wheel is built and how it reaches `PATH` in a deployment is
described in
[How the binary gets there: packaging](/components/kerbside/proxy-architecture/#how-the-binary-gets-there-packaging).
Three things about it only matter while developing:

- **A dev checkout carries a dev-inclusive `kerbside-proxy` FLOOR**
  (`kerbside-proxy>=X.Y.Z.dev0`), not an exact pin: naming a `.dev`
  version opts pip into pre-release resolution, so a git install
  resolves the newest proxy wheel on PyPI — a tagged release or a
  rolling dev wheel published by `dev-proxy-wheel.yml` when the
  binary's inputs change. `tools/release/stamp-proxy-version.sh <version>`
  REPLACES the floor with the exact `kerbside-proxy==<version>` pin at
  release time (anchored on the `# KERBSIDE_PROXY_PIN` marker), and
  also writes a static version into the crate's pyproject — which is
  how `tools/release/build-proxy-wheel.sh` knows not to dev-stamp a
  release-stamped tree. All three scripts derive the version and read
  and write that marker through `tools/lib/proxy-version.sh`, so they
  cannot disagree about whether a tree is stamped. A unit test pins the
  floor's dev-inclusive property. `find_proxy_bin()` still prefers
  `KERBSIDE_PROXY_BIN` and the cargo build tree for local work, and the
  daemon compares the binary's gRPC contract hash against its own at
  launch either way.
  A change to `kerbside/rpc/kerbside.proto` therefore means the daemon
  and the proxy binary are upgraded together: a binary built from a
  different proto is refused at launch.
- **`rust.yml` verifies wheel stamping on pull requests as a packaging
  guard** (`tools/release/verify-wheel-stamping.sh`: an unstamped tree must
  produce a dev-versioned wheel, or the release's own version when it
  sits on a `v*` tag, and a release-stamped tree an exactly-versioned
  one), so a change that breaks the maturin build or
  the stamping surfaces before the release tag rather than during it.
- `release.yml` runs the cross-compiled matrix build and publishes both
  packages, proxy first, from a single `v*` tag; `dev-proxy-wheel.yml`
  publishes dev wheels of the proxy (only), unattended. See
  [releasing.md](/components/kerbside/releasing/) for the trusted publishers and the
  dev-release trust posture.

### Validating the firewall against a real client

To exercise the L0+L1 firewall without risking a broken session, run
the warn-only capture in
[direct-qemu-harness.md](/components/kerbside/direct-qemu-harness/): it brings the mock
gRPC server up delivering a `WARN_ONLY` `FirewallPolicy`, drives a real
SPICE client (remote-viewer / virt-viewer / ryll headless) through the
proxy, then asserts `kerbside_proxy_firewall_verdicts_total` is
entirely zero (a clean capture) via `verify-rust-proxy.sh
assert-firewall`.

Any non-zero `observed` verdict on legitimate traffic means the
compiled allowlist or a size cap needs widening — never the verdict
weakening. The same harness has a deny-token / deny-all mode for
exercising the `PermissionDenied` denial path end to end.

To validate live session termination without a full API + daemon +
MariaDB stack, use the termination check in the same harness: the mock
gRPC server's `ProxyControl` stream emits a one-shot `TerminateSession`
a configurable number of seconds after the first authorization
(`MOCK_GRPC_TERMINATE_AFTER`), standing in for the API/DB leg so the
harness exercises the proxy-side cancellation path live.

## What ships in the Python wheel

`pyproject.toml` declares the wheel's contents explicitly:
`[tool.setuptools.packages.find]` picks up every directory under
`kerbside/`, with or without an `__init__.py`, and
`[tool.setuptools.package-data]` lists the non-Python file types that
ship (templates, static assets, `alembic.ini` and so on). A file with a
new extension needs adding to that list. `kerbside.tests` is excluded,
and `include-package-data` is off, so the tests stay out of the wheel:
they run from the checkout, never from an install.

Do not rely on a file being tracked in git to make it ship.
setuptools_scm's git file finder adds every tracked file beneath a
package directory, but only when git metadata is present, so a build
from a container context without `.git` or a vendored copy would
silently lose anything not declared (issue #326). `tools/release/check-wheel.py`,
run in CI, builds the wheel both with and without git metadata and fails
if the two differ. Run it locally after changing the layout:

```bash
python3 -m venv /tmp/wheelcheck
/tmp/wheelcheck/bin/pip install build
/tmp/wheelcheck/bin/python tools/release/check-wheel.py
```

CI and the release also run
[`check-dist`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#check-dist)
on a wheel built through the sdist, the way the release builds it. It
fails if the wheel holds a test directory, so a packaging change that
would ship the tests fails on its pull request rather than at release
time. The release runs it on the proxy wheels too.

## Releasing

Cutting a release, and the one-time configuration behind it, are in
[releasing.md](/components/kerbside/releasing/). The short version: tag a commit that is
on `develop` and went through the merge queue, check the nightly lanes
first, and approve the release in the `release` environment.

## Scripts in tools/

[`tools/README.md`](https://github.com/shakenfist/kerbside/blob/develop/tools/README.md)
lists every script in `tools/` with what it is for and what runs it.
`kerbside/tests/unit/tools/test_tools_index.py` holds the list to the
directory, in both directions, so a new script needs a row and a removed
one takes its row with it.

Shell which more than one script needs lives in `tools/lib/`, and
`kerbside/tests/unit/tools/test_shell_libs.py` runs those functions and
refuses a second copy in the scripts which source them. The scripts at
the top level of `tools/` are found there by path from outside this
repository, so they cannot move without a change on the other side.

## Source file size

Every tracked source file over 1,500 lines is listed in
`tools/source-size-baseline` with its length. A listed file may
stay that long for ever. It may not grow more than 5% past its entry
(the headroom, so two pull requests growing one file do not conflict
over its line), and no new file may cross the line, unless the same
pull request also edits its baseline entry. The comment-block baseline
takes no headroom.

The point is that a file which is already too long rarely got there in
one pull request. It grows a few dozen lines at a time, each change
reviewed on its own merits, and none of them is the one that made the
file large. A review scoped to a diff cannot see growth that only
shows up across fifty diffs; a one-line change to the baseline is a
diff a reviewer cannot scroll past.

`tools/source-size-ratchet.py` is the enforcement. It is a
byte-for-byte copy of the script in
[templates/source-size-ratchet/](https://github.com/shakenfist/development/tree/main/templates/source-size-ratchet)
in shakenfist/development, and the 1,500-line threshold is a constant
in it rather than a flag, so that one review of the template is a
review of every copy in the fleet. **Change it there and re-sync, never
here** -- a copy differing by a byte is a blob somebody has to review
again everywhere it is carried, and the `source-size-ratchet`
consistency audit fails the repository for it. The reasoning and
measurements behind the 5% headroom live in that template directory's
README, under "Headroom", which the script's own pointer to
"README.md, Headroom" means.

It runs in two places:

- the `source-size-ratchet` pre-commit hook, which gates a commit made
  by somebody who has pre-commit installed;
- the `source_size_ratchet` job in `functional-tests.yml`, which is
  what gates the merge. CI here runs its hooks one job at a time
  rather than with a single `pre-commit run --all-files`, so without
  that job a branch pushed with `--no-verify` would never be measured.
  The job is fork-guarded, because it runs a script from the checkout
  on a self-hosted runner; a pull request from a fork therefore reports
  no ratchet verdict, and the merge-queue gates treat the skipped job
  as satisfied. Do not drop the guard to regain coverage.

### Growing a file past its ceiling

Raise the number on that file's line in `tools/source-size-baseline`
in the pull request that takes the file more than 5% past its entry,
and say in the description why the file should grow rather than
split. Growth inside the band needs no edit, but every run prints it.
A raised entry carries its own 5% band, so the entry a pull request
writes is the floor of the next ceiling rather than a cap: a reviewer
weighing a raise is weighing the entry plus about 5%. Adding a file
that has just crossed 1,500 lines is the same edit. Shrinking needs no hand
edit: `python3 -I tools/source-size-ratchet.py --update` lowers
entries that fell and drops files that went under the threshold, and
never raises or adds one.

`--init` rewrites the baseline from scratch from the current tree. It
is for adopting the tool and nothing else: run it later and it
silently accepts everything that has grown since, which is the drift
the ratchet exists to stop.

### What the ratchet does not measure

It counts hand-written source in the languages the fleet uses, which is
the `SOURCE_EXTENSIONS` tuple in the script: Python, Rust, C/C++, Go,
shell, JavaScript/TypeScript and CSS. **Nothing else is counted**, and
that is a wider gap here than it sounds. YAML, Jinja templates, HTML,
`.pyi` stubs and markdown carry no extension it measures, so
`.github/workflows/functional-tests.yml` -- the largest hand-written
non-test file in the repository, and over the threshold -- is not
ratcheted at all. Growth there is caught by review, or not at all; the
push auditor is told as much in
[`PUSH-AUDIT.md`](https://github.com/shakenfist/kerbside/blob/develop/PUSH-AUDIT.md).

The tuple is deliberately fleet-wide, for the same reason the threshold
is: one review of the template is a review of every copy. Widening it
to CI YAML is therefore a change to make in shakenfist/development and
re-sync, never here; shakenfist/development#500 weighs the argument for
it.

`tools/source-size-exclude` is one glob per line, anchored at the
repository root, with a comment on every line saying why that tree is
not measured here. It holds generated and vendored code only --
currently the vendored sfui tree, which is refreshed wholesale from
[shakenfist/sfui](https://github.com/shakenfist/sfui) and whose length
is that repository's business. The generated protobuf stubs under
`kerbside/rpc/` need no line: `*_pb2.py` and `*_pb2_grpc.py` are in
the script's own built-in excludes, and the `.pyi` stubs beside them
carry no extension it counts.

A file we wrote that is merely long belongs in the baseline, where its
length is visible and a reviewer sees it grow -- not in the exclude
file, where it is not.

The baseline itself is out of review scope in
`.vscode/review-scope.toml`: the tool rewrites the whole file, so no
review mark on it survives. `tools/source-size-exclude` is in scope,
because every line of it is reasoning somebody wrote, and so is
`tools/source-size-ratchet.py` -- vendored from the template, but it
executes in our CI and decides whether a merge is allowed, so a copy
that has drifted from the template is what a local reviewer should be
the one to notice.

### Comment blocks

The same script ratchets comment blocks. A block is a run of full-line
`#` or `//` comments (not `///` or `//!` doc comments) with no code
line between them, and one over 15 lines is oversize.
`tools/comment-block-baseline` lists every file holding one, with the
total length of its oversize blocks and the length of its longest.
Either number rising past its entry fails the hook and the
`source_size_ratchet` job, so lengthening a long comment, or adding a
new one, is the same hand edit as growing a long file, with the reason
in the pull request description. The baseline was written from the
tree as it stood on adoption and is a starting point rather than an
endorsement: rewriting a block to the `comment-proportion` rule is
welcome, and `--update` then tightens its entry. After a failure,
`tools/source-size-ratchet.py --report` lists every oversize block as
`<path>:<line> <length>`, longest first.

`tools/comment-block-exclude` is the comment pass's own exclude file,
in the format of `tools/source-size-exclude`, and holds the vendored
sfui tree and the byte-identical copies of shakenfist/development
templates, whose comments can only change in the template. Like the
length baseline, the comment baseline is out of review scope and the
exclude file is in it.

### Keeping the threshold and the prose in step

`AGENTS.md`, this page, `PUSH-AUDIT.md`, `.pre-commit-config.yaml` and
`.vscode/review-scope.toml` all spell 1,500 out in prose or
configuration, while the authority is `THRESHOLD` in a file nobody
here may edit. A template bump therefore arrives as a re-sync and
would leave every one of them quietly wrong, so
`kerbside/tests/unit/tools/test_source_size_ratchet.py` fails when any of
them disagrees with the script, or stops naming the threshold at all.
`BLOCK_THRESHOLD`, the comment-block length spelled "15 lines" in
`AGENTS.md` and this page, is held by the same test. The baseline's own
header needs no such check: the tool rewrites it.
`PUSH-AUDIT.md` states the threshold and the headroom inside a shared
block, which arrives from the same re-sync. The same test holds the 5%
headroom figure in step there, on this page, in `AGENTS.md` and in the
`.pre-commit-config.yaml` comment. A re-sync can change what the block
says the script does without changing the number -- the headroom
arrived that way -- and no test sees it, so each one is read for
behaviour, not only for the threshold. The comment-block length in its
"In this project" note is local prose, which a `BLOCK_THRESHOLD` bump
must be read against by hand.

The same test asserts every pattern in `tools/source-size-exclude`
still matches a tracked source file, which the script itself reports
as a note and does not fail on: a stale exclusion is a hole that hides
holes.

`tools/lint/mutate-source-size-ratchet.py` is what proves that test, in the
same way `tools/lint/mutate-backend-tls-claims.py` proves the documentation
guard's. It breaks each property in turn -- in the working tree, with
a restore that survives `SIGTERM` -- and asserts the suite notices
each one. Twenty mutations now; add one whenever a file starts
spelling any of the three constants out, or a pattern is added to either
exclude file. It is a manual proof and no CI lane runs it. What CI
enforces is the unit test.

## Paths from one machine

No tracked file names an absolute path that exists on one developer's
workstation. A default like that works for its author and fails for
every other checkout -- and fails silently where the path happens to
exist and hold something else. Derive the path instead, usually from
the script's own location, and let the validation name what it tried.

Two things enforce it: the `developer-paths` pre-commit hook, which is
the fast local signal, and
`kerbside/tests/unit/tools/test_developer_paths.py`, which reads the hook's
own pattern and sweeps every tracked file, so `tox -e py3` gates the
merge of a code change pushed with `--no-verify`. A docs-only branch
skips that job, so it relies on the hook alone.

The hook matches this fleet's two Linux workstation roots literally
rather than a general `/home/<user>/`, because the CI images use
`/home/debian/` for real -- `functional-tests.yml` reads an ansible
inventory from there. The macOS home root needs no such care and is
matched in general, since no image in the fleet has one. The gap that
leaves is a contributor whose home is some third Linux path: the hook
will not catch them, and the review that reads their patch is what
does.

The hook's own file is the only place the matched roots are spelled
out. Naming one anywhere else -- in this file, or in a test fixture --
is itself a workstation path in a tracked file, so
`test_the_pattern_catches_each_workstation_root` assembles its samples
from pieces rather than writing them. `docs/plans/` is exempt: plans are dated records
of the tree as it was, and several are retired and pinned by sha, so
rewriting one falsifies the record. A blanket widening of the
exemptions fails the test, which asserts by behaviour that a handful
of ordinary files are still read.

## Dependency pinning

Indirect (transitive) dependencies are pinned in `pyproject.toml`
between the `# START_OF_INDIRECT_DEPS` and `# END_OF_INDIRECT_DEPS`
marker comments. `tools/pin-indirect-dependencies.sh` regenerates that
block wholesale, nightly, via `pin-indirect-dependencies.yml`. **Never
hand-edit between the markers** — the next run deletes whatever it
finds there. New *direct* dependencies go above the start marker,
preferring an exact version.

Anything the repository *imports* belongs above the start marker too,
even when the generated block already carries a pin for it. A pin in
that block exists only for as long as something else happens to
require the package, so an import resting on one is a breakage with
somebody else's release date on it. That is not hypothetical:
`requests` was reached only through the oslo stack that
`shakenfist-utilities` required, and when 0.8.8 stopped requiring it
the next reconcile reaped the pin and every lane that starts the
daemon failed at `import requests` (issue #400). The
`undeclared-direct-dependency` consistency audit checks for exactly
this, and it reads `[project] dependencies` only — declaring the
package in the `test` extra does suppress the generated pin, but does
not satisfy the audit.

Four things about the script are not obvious from the block it
produces:

- **Both markers are load-bearing.** The script hard-fails unless each
  appears exactly once, and unless START comes before END. Transposed
  markers are not a syntax error to the `sed` ranges or the `awk` state
  machine — `/START/,/END/` would then match to end of file and the
  rewrite would silently discard the tail of `pyproject.toml`.
- **The reconcile never moves a version by itself.** Existing pins are
  demoted to pip *constraints* and the direct dependencies are
  re-resolved under them, so the job only adds pins nothing had yet and
  reaps pins nothing requires any more. Renovate stays the only thing
  that raises a version. If the resolve fails with the pins applied as
  constraints, a direct dependency now needs something above its
  current pin.
- **Only `[project] dependencies` are resolved.** The `test` extra's
  transitive dependencies are therefore neither pinned nor reaped.
- **A local dry run rewrites `pyproject.toml` in place.** Discard it
  with `git checkout -- pyproject.toml`. The sort collation is pinned
  to `LC_ALL=C` so a workstation run does not produce a diff made
  entirely of reordering noise.

Packages that must never be pinned carry a `# never-pin: <name>`
comment. The canonical case is pydantic-core, which each pydantic
release exact-pins itself, and which broke every CI install when
Renovate moved the two out of lockstep (PR #198).

A dependency that is genuinely installed but never imported carries a
`# not-imported: <name> -- <reason>` comment in the same array, and the
reason after the `--` is required. Kerbside has five: `kerbside-proxy`
(the wheel ships the proxy binary, which `find_proxy_bin()` execs),
`gunicorn` (a command, not a library), `mysqlclient` and `PyMySQL` (the
SQLAlchemy drivers for the two `SQL_URL` spellings this project
documents), and `typing-extensions` (pinned to move in lockstep with
pydantic). The `unused-declared-dependency` consistency audit reads the
marker, and the reason is the part a future reader needs — whether a
dependency can go is a question about how it is used, and by then
whoever knew has forgotten. Anything without a reason to be there gets
deleted instead: `bcrypt`, `flasgger`, `prometheus-client`, `psutil`
and `pylogrus` all went that way in issue #399, and `flasgger` alone
took six packages out of the install closure with it.

Renovate also reads `.pre-commit-config.yaml`, because the fleet
preset `renovate.json` extends turns its `pre-commit` manager on — it
is opt-in, and a repository that leaves it off has its linters as the
one set of pins nobody watches. Two of those hooks have a partner pin elsewhere in the tree,
and in both cases the pair must move together or CI and the pre-commit
hook disagree about what passes:

- **shellcheck** is pinned as a hook revision and as a `shellcheck-py`
  dependency of the `shellcheck` tox environment, which is what CI
  runs. Upstream tags a fourth component — `v0.11.0.1` is shellcheck
  0.11.0, packaging revision 1 — which is not semver, so the fleet
  preset also gives that dependency a regex versioning scheme, for
  every repository that uses the hook. Without it the
  `github-tags` lookup cannot resolve the current value at all, so the
  hook half of the group is never proposed and the tox pin moves alone.
- **skillsaw** is pinned as a hook revision and as the `skillsaw==`
  version the `sanity_checks` job installs into its test venv. CI
  installs the linter rather than using `stbenjam/skillsaw@v0`: that
  composite action begins with `actions/setup-python` pinned to a
  version `actions/python-versions` publishes no Debian build of,
  and the self-hosted runners carry no tool cache, so the action fails
  before it lints anything.

Neither partner pin is visible to a stock Renovate manager — there is
no tox manager, and the `skillsaw==` pin sits in a `run:` block rather
than a `uses:` — so a `customManagers` regex picks each one up, and the
`shellcheck` and `skillsaw` groups land both halves of a bump in one
pull request.

Grouping only proposes the two halves together, though; it does not
enforce that they agree. So `tools/lint/shellcheck-wrap.sh` checks the hook
revision against the `shellcheck-py` pin before it lints anything, and
`tox -e shellcheck` fails in the smoke tier if they have drifted apart —
which is what happened when the tag lookup above silently stopped
resolving. The skillsaw pair has no equivalent assertion yet.

## Development configuration

Configuration is loaded from environment variables (`KERBSIDE_*`), then
an INI file at `/etc/kerbside/kerbside.ini`, then the field defaults in
`kerbside/config.py`. That path is hardcoded as `INI_PATH` in
`kerbside/config.py` and there is no setting that relocates it.
Everything lives in one `[kerbside]` section, and each key is
upper-cased and `KERBSIDE_`-prefixed before it reaches the settings
model, so a key is only applied when the corresponding environment
variable is not already set.

`etc/kerbside.conf.example` documents every setting and its default,
and a unit test fails if the two fall out of step. The full reference
is [configuration.md](/components/kerbside/configuration/); the three settings that matter
most when developing are:

- `SQL_URL` — database connection string
- `LOG_OUTPUT_PATH` — set to `stdout` for console logging
- `LOG_VERBOSE` — enable debug logging

## Debugging

Active sessions:

```sql
SELECT * FROM proxychannels;
SELECT * FROM consoletokens WHERE expires > NOW();
```

The daemon supervises the Rust proxy as a single child process (one
tokio task per connection, not a worker process per connection), so
`ps aux | grep kerbside` shows the daemon and its one proxy child. The
proxy's `tracing` output is inherited by the daemon's stderr;
per-channel activity is visible on the Prometheus `/metrics` endpoint.

Common traps:

- **Token expiry.** Console tokens have configurable expiry; the
  maintenance loop must be running to reap expired ones.
- **TLS certificate paths.** The proxy requires valid certificates —
  check `PROXY_HOST_CERT_PATH` and `PROXY_HOST_CERT_KEY_PATH`.
- **Database connections.** SQLAlchemy sessions should be closed
  properly; use context managers or an explicit `session.close()`.
