# Why Rust for Instar

This document explains why Rust is the chosen implementation language for
Instar's secure disk image processing.

## Executive Summary

Rust was chosen for Instar because it:

1. **Provides memory safety** - Critical when parsing untrusted disk images
2. **Supports bare-metal guests** - Can run without an OS in KVM VMs
3. **Has a VMM ecosystem** - the VMM is built on rust-vmm's KVM, guest
   memory and virtqueue crates
4. **Delivers native performance** - No garbage collection pauses during I/O

These four together decided the choice; [Alternatives Considered](#alternatives-considered)
records why each other language was not chosen.

## Security: Memory Safety Without Runtime

Instar processes untrusted disk images from potentially malicious sources.
Memory corruption vulnerabilities have been found in QEMU's image format
drivers, for example (descriptions from each NVD record):

| CVE | Affected | Description |
|-----|----------|-------------|
| [CVE-2014-0144](https://nvd.nist.gov/vuln/detail/CVE-2014-0144) | QEMU before 2.0.0 | Block drivers for CLOOP, QCOW2 version 2 and other formats: "potential memory corruptions, integer/buffer overflows or crash caused by missing input validations" |
| [CVE-2014-0222](https://nvd.nist.gov/vuln/detail/CVE-2014-0222) | QEMU before 1.7.2 | Integer overflow in `qcow_open` (QCOW version 1) via a large L2 table |
| [CVE-2014-0223](https://nvd.nist.gov/vuln/detail/CVE-2014-0223) | QEMU before 1.7.2 | Integer overflow in `qcow_open` (QCOW version 1) via a large image size, "which triggers a buffer overflow or out-of-bounds read" |

[security.md](/components/instar/security/) lists more image-handling CVEs. Safe Rust rules
out whole classes of these vulnerabilities:

| Vulnerability Class | C/C++ | Rust |
|---------------------|-------|------|
| Buffer overflows | Not prevented by the language | Bounds-checked (panics, does not corrupt memory) |
| Use-after-free | Not prevented by the language | Compile-time prevented |
| Double-free | Not prevented by the language | Compile-time prevented |
| Null pointer dereference | Not prevented by the language | Option type prevents |
| Data races | Not prevented by the language | Compile-time prevented |
| Integer overflow | Undefined (signed) or wraps (unsigned) | Checked (debug) / defined (release) |

### Rust's Safety Model

```rust
// Rust prevents buffer overflows at compile time
fn process_sector(data: &[u8], index: usize) -> Option<u8> {
    data.get(index).copied()  // Returns None if out of bounds
    // data[index] would panic on out-of-bounds, not corrupt memory
}

// Rust prevents use-after-free at compile time
fn example() {
    let data = vec![1, 2, 3];
    let reference = &data[0];
    // drop(data);  // Compile error: cannot move while borrowed
    println!("{}", reference);
}
```

## Bare-Metal Guest Support

Instar runs image processing code inside isolated KVM virtual machines with
no operating system - just raw code on virtual hardware. This requires a
language that can:

1. Compile to bare-metal (`no_std`)
2. Control memory layout precisely
3. Interface with hardware directly
4. Have no runtime dependencies

### Language Comparison for Bare-Metal

| Language | `no_std` Support | Notes |
|----------|------------------|-------|
| **Rust** | Native | First-class `#![no_std]`, `core` library |
| C | Native | Requires manual memory safety discipline |
| C++ | With effort | Exceptions, RTTI problematic |
| **Go** | Not with the standard toolchain | Runtime required (GC, scheduler, goroutines) |
| Python | Not possible | Interpreter required |
| Java | Not possible | JVM required |
| Zig | Native | Pre-1.0 (0.17.1, November 2026) |

### Go's Unsuitability

The Go FAQ ([go.dev/doc/faq](https://go.dev/doc/faq), "Does Go have a
runtime?") says the runtime "is part of every Go program" and "implements
garbage collection, concurrency, stack management, and other critical
features of the Go language". With the standard toolchain, whose `GOOS`
targets are operating systems, that runtime expects an OS beneath it:

- **Garbage collector** - Needs OS threads and memory management
- **Goroutine scheduler** - Needs OS primitives (futex, signals)
- **Runtime initialization** - Assumes OS environment
- **System calls** - File I/O, networking, etc.

While Go could be used for the VMM (host-side), it cannot be used for the
guest code that actually processes disk images.

### Rust's Bare-Metal Example

```rust
#![no_std]
#![no_main]

use core::panic::PanicInfo;

#[no_mangle]
pub extern "C" fn _start() -> ! {
    // Direct hardware access - no OS needed
    let serial_port = 0x3f8 as *mut u8;
    unsafe {
        serial_port.write_volatile(b'H');
        serial_port.write_volatile(b'i');
    }

    // Signal completion
    unsafe { core::arch::asm!("hlt"); }
    loop {}
}

#[panic_handler]
fn panic(_info: &PanicInfo) -> ! {
    loop {}
}
```

## The rust-vmm Ecosystem

The [rust-vmm](https://github.com/rust-vmm/community) project provides
production-tested virtualization components used by major cloud providers:

| VMM | Company | Production Use |
|-----|---------|----------------|
| Firecracker | AWS | Lambda, Fargate |
| crosvm | Google | ChromeOS |
| Cloud Hypervisor | Intel/others | Cloud workloads |

### Available Crates

The VMM (host side) uses these, from `src/vmm/Cargo.toml`. The guest uses
none of them; its virtio driver is instar's own.

| Crate | Purpose |
|-------|---------|
| kvm-ioctls | Safe KVM API |
| kvm-bindings | KVM structure definitions |
| vm-memory | Guest memory abstraction |
| virtio-queue | Virtqueue implementation |
| virtio-bindings | Virtio structure definitions |
| vmm-sys-util | System utilities (eventfd) |

## Performance

Rust compiles to native code with performance equivalent to C/C++:

| Aspect | Rust | Go | Python |
|--------|------|-----|--------|
| Compilation | Native | Native | Interpreted |
| Garbage collection | None | Stop-the-world | Reference counting + GC |
| I/O overhead | Zero | Channel overhead | Significant |
| Memory footprint | Minimal | Runtime + GC heap | Large |

For disk image processing at 100+ GB:

- **Rust**: Consistent throughput, predictable latency
- **Go**: GC pauses can cause I/O stalls
- **Python**: interpreted, so slower per byte processed

### Zero-Cost Abstractions

Rust's abstractions compile away:

```rust
// This high-level code...
let sum: u64 = sectors.iter()
    .filter(|s| s.is_allocated())
    .map(|s| s.size())
    .sum();

// ...compiles to the same assembly as hand-written C
```

## Alternatives Considered

### C

**Pros:**
- Mature, understood
- Bare-metal capable
- Maximum control

**Cons:**
- Memory safety is manual discipline
- No ecosystem for VMM components

**Verdict:** Rust provides C's capabilities with memory safety.

### C++

**Pros:**
- RAII for resource management
- Abstractions without overhead

**Cons:**
- Bare-metal support varies
- Memory safety still manual

**Verdict:** Rust's ownership model is simpler and safer than RAII.

### Go

**Pros:**
- Memory safe
- Good standard library
- Fast compilation

**Cons:**
- Cannot run bare-metal (runtime required)
- GC pauses during I/O
- No rust-vmm equivalent

**Verdict:** Unsuitable for guest code; could be used for VMM only.

### Zig

**Pros:**
- Memory safe (optional)
- Bare-metal capable
- C interop

**Cons:**
- Pre-1.0 (the latest release is 0.17.1, of 2 November 2026, per
  [ziglang.org/download](https://ziglang.org/download/))
- Smaller ecosystem
- No VMM crate ecosystem

**Verdict:** Promising but ecosystem not ready.

## Conclusion

Rust was chosen for Instar because:

1. **Security**: Memory safety prevents the vulnerability classes of the
   parser CVEs above, without runtime overhead

2. **Bare-metal**: First-class `no_std` support enables isolated guest
   execution without an OS

3. **Ecosystem**: rust-vmm crates provide the KVM, guest memory and
   virtqueue components the VMM is built on

4. **Performance**: Native compilation with no GC pauses, critical for
   processing large disk images

Of the alternatives considered, Go's standard toolchain needs an OS beneath its
runtime, C and C++ leave memory safety to the programmer, and Zig has no VMM
crate ecosystem.

## References

- [rust-vmm Community](https://github.com/rust-vmm/community)
- [Firecracker](https://firecracker-microvm.github.io/)
- [The Rust Programming Language](https://doc.rust-lang.org/book/)
- [Rust Embedded Book](https://docs.rust-embedded.org/book/)
- [virtio-drivers](https://github.com/rcore-os/virtio-drivers)
