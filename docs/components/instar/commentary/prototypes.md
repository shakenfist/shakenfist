# How the design was reached

instar's architecture was worked out in eleven prototypes, written between
16 and 20 January 2026. Each took the one before it and changed one thing.
The last, `info`, was copied into `src/` on 24 January 2026 and became
instar.

The code is no longer in the tree. It built against the live
`crates/guest-protocol`, so it had to be edited whenever that crate changed,
and had stopped being a record of the experiments. All eleven, each with a
README, are at
[the last commit on `develop` that held them](https://github.com/shakenfist/instar/tree/32b460a4207b8f408fd0c88a660aa4888f3ea6e1/prototypes).
That is the maintained state; the commit linked in each row below is the
experiment as first written.

| Prototype | What it tried | What it settled |
|-----------|---------------|-----------------|
| [helloworld](https://github.com/shakenfist/instar/commit/0407efcb196d0c6d56b916e33c1ce4cce802ffdc) | A bare-metal Rust binary as a KVM guest, printing to a serial port and halting | A guest needs no operating system ([Decision 1](/components/instar/commentary/architectural-decisions/#decision-1-bare-metal-guest-not-a-unikernel-or-linux-vm)) |
| [helloworld2](https://github.com/shakenfist/instar/commit/45a60d07f889d0300a81beaf5b64a62e2c0103f8) | The same VMM on rust-vmm's `vm-memory` | Use the rust-vmm crates: `unsafe` blocks in the VMM fell from eight to one |
| [virtio-block](https://github.com/shakenfist/instar/commit/b704db4961ffc618c1852d54469193120b33d31a) | Copying a file between two virtio-block devices, with instar's own guest driver | Virtio over MMIO works from bare metal, but one 512-byte sector per request is far too slow |
| [virtio-block2](https://github.com/shakenfist/instar/commit/a6dad1ee4fd8ab1ecfd0fd0b05b3697187168c4f) | Protobuf messages over the serial port instead of text | Structured messages are worth their cost ([Decision 4](/components/instar/commentary/architectural-decisions/#decision-4-serial-port-for-structured-messages-virtio-for-data)) |
| [virtio-block3](https://github.com/shakenfist/instar/commit/def4c1a7e2ef3fa83922cd3ee5d02c99b0d64dfe) | Configurable sector sizes, sent to the guest at startup; debug text on a second serial port | Large sectors are what makes the sandbox fast enough |
| [virtio-block4](https://github.com/shakenfist/instar/commit/dbda0f4bd88ede905226b7dc105dc33a60d6a8d1) | Counting VM exits by type | MMIO exits dominate the run time |
| [virtio-block5](https://github.com/shakenfist/instar/commit/0ef01d0bbabf6c8f868bfd55fd822e9f2d4f8b66) | ioeventfd, `O_DIRECT` and `mmap` | ioeventfd needs an I/O thread; the other two were dropped ([Decision 14](/components/instar/commentary/architectural-decisions/#decision-14-buffered-file-io-not-o_direct-or-mmap)) |
| [virtio-block6](https://github.com/shakenfist/instar/commit/4d42961553bf1f51f6d8fb274fbda2865411c42f) | Output files that grow as they are written | Sparse output over buffered I/O; stack overflow detection in the crash report |
| [pluggable](https://github.com/shakenfist/instar/commit/c6b01025f4589e40005f26ea16fb56cf46a327c5) | Operations as modules inside one guest binary | Operations can share the device and messaging code |
| [pluggable2](https://github.com/shakenfist/instar/commit/8665874b04b00d4dc54e374230a2fc10718576eb) | Operations as separately loaded binaries, called through a table | Load only the code the operation needs ([Decision 2](/components/instar/commentary/architectural-decisions/#decision-2-two-binaries-core--operation-not-one)) |
| [info](https://github.com/shakenfist/instar/commit/aa3c204beb4360b1fd0da0491829ad2fae5e7785) | Format detection in the guest, with a `qemu-img info` style command line | The design held up for a real operation, so it was [promoted](https://github.com/shakenfist/instar/commit/90154e62b5de5e8e28a1190d4d78b069cb2ad664) |

## What was measured

These are single runs on one development machine, each copying about 5 GB. They show the size of each effect and are not benchmarks of
instar today; for those see [instar bench](/components/instar/bench/).

| Configuration | Time |
|---------------|------|
| `cp` on the host | 5 seconds |
| virtio-block: 512-byte sectors, text messages | 5 minutes 44 seconds |
| virtio-block2: 512-byte sectors, protobuf messages | 6 minutes 49 seconds |
| virtio-block3: 512-byte sectors | about 7 minutes |
| virtio-block3: 64 KiB sectors | about 12 seconds |

Every request costs a fixed number of VM exits however much data it
carries, so sector size mattered far more than the message format did.

## Why there is an I/O thread

With ioeventfd, the guest's queue notification no longer causes a VM exit:
KVM signals an eventfd and the vCPU keeps running. The guest then polls the
used ring, which is ordinary memory and causes no exit either. In a
single-threaded VMM nothing ever returns from `KVM_RUN` to serve the
request, and the guest hangs. virtio-block5 hit exactly that, and moved the
queues to a second thread that waits on the eventfds. `io_thread.rs` in the
VMM is that thread's descendant.
