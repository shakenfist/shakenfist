# `shakenfist.shakenfist.common`

Handlers-only role carrying the notifications shared by the other roles in
this collection: `Reload systemd`, `Restart journald` and `Restart logind`.

It has no tasks and no variables. Nothing is meant to apply it directly --
the `node`, `hypervisor` and `network` roles depend on it through their
`meta/main.yml`, so installing the collection is enough to make their
handlers resolve, and an operator never has to install a handlers-only
role by hand.

See the [collection README](../../README.md) for how the roles fit
together.
