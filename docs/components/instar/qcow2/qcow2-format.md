# QCOW2 Format Specification

A comprehensive reference for the qemu Copy-On-Write version 2 disk image format,
compiled from qemu source code analysis and official documentation.

## Overview

QCOW2 is a disk image format used by qemu that provides:
- Copy-on-write support with backing files
- Sparse allocation (only allocated clusters consume space)
- Snapshots with independent L1 tables
- Compression (zlib, zstd)
- Encryption (AES legacy, LUKS)
- Subcluster allocation (extended L2 entries)

**All multi-byte values are stored in Big Endian byte order.**

## Header Structure

The QCOW2 header occupies the first cluster of the image file.

### Version 2 Header (72 bytes)

| Offset | Size | Field | Description |
|--------|------|-------|-------------|
| 0 | 4 | magic | Magic number: `0x514649fb` ("QFI\xfb") |
| 4 | 4 | version | Format version (2 or 3) |
| 8 | 8 | backing_file_offset | Offset to backing file name (0 if none) |
| 16 | 4 | backing_file_size | Length of backing file name (max 1023) |
| 20 | 4 | cluster_bits | Log2 of cluster size (9-21) |
| 24 | 8 | size | Virtual disk size in bytes |
| 32 | 4 | crypt_method | Encryption: 0=none, 1=AES, 2=LUKS |
| 36 | 4 | l1_size | Number of L1 table entries |
| 40 | 8 | l1_table_offset | Offset to L1 table (cluster-aligned) |
| 48 | 8 | refcount_table_offset | Offset to refcount table (cluster-aligned) |
| 56 | 4 | refcount_table_clusters | Size of refcount table in clusters |
| 60 | 4 | nb_snapshots | Number of snapshots |
| 64 | 8 | snapshots_offset | Offset to snapshot table (cluster-aligned) |

### Version 3 Additional Fields (104+ bytes)

| Offset | Size | Field | Description |
|--------|------|-------|-------------|
| 72 | 8 | incompatible_features | Features that must be understood |
| 80 | 8 | compatible_features | Optional features (safe to ignore) |
| 88 | 8 | autoclear_features | Features cleared if unknown |
| 96 | 4 | refcount_order | Log2 of refcount bits (0-6) |
| 100 | 4 | header_length | Header length (min 104 for v3) |
| 104 | 1 | compression_type | 0=zlib, 1=zstd |
| 105 | 7 | padding | Reserved, must be zero |

A version 2 image has none of these fields: its refcounts are always
16-bit (order 4), its L2 entries are always standard, and its compressed
clusters are always zlib. Check `version` before reading any v3 field,
and `header_length` for how much of a v3 header there is.

### Feature Flags

**Incompatible Features (must understand to use image):**

| Bit | Name | Description |
|-----|------|-------------|
| 0 | DIRTY | Image not closed cleanly; refcounts may be inconsistent |
| 1 | CORRUPT | Image metadata may be corrupted |
| 2 | DATA_FILE | External data file in use |
| 3 | COMPRESSION | Non-zlib compression type used |
| 4 | EXTL2 | Extended L2 entries with subclusters |

**Compatible Features (safe to ignore if unknown):**

| Bit | Name | Description |
|-----|------|-------------|
| 0 | LAZY_REFCOUNTS | Refcounts updated lazily |

**Autoclear Features (cleared when opened by unknown software):**

| Bit | Name | Description |
|-----|------|-------------|
| 0 | BITMAPS | Dirty bitmaps present |
| 1 | DATA_FILE_RAW | External data file is standalone raw image |

## Header Extensions

Header extensions follow immediately after the header, padded to 8-byte boundaries.

| Offset | Size | Field |
|--------|------|-------|
| 0 | 4 | type |
| 4 | 4 | length |
| 8 | length | data |
| 8+length | 0-7 | padding to 8-byte boundary |

**Extension Types:**

| Value | Name | Description |
|-------|------|-------------|
| 0x00000000 | End | End of header extensions |
| 0xe2792aca | Backing Format | Backing file format name string |
| 0x6803f857 | Feature Table | Feature name table |
| 0x23852875 | Bitmaps | Dirty bitmap extension |
| 0x0537be77 | Crypto Header | Full disk encryption header pointer |
| 0x44415441 | Data File | External data file name |

## Key Constants

```c
#define QCOW_MAGIC              0x514649fb  // "QFI\xfb"

// Encryption methods
#define QCOW_CRYPT_NONE         0
#define QCOW_CRYPT_AES          1
#define QCOW_CRYPT_LUKS         2

// Cluster constraints
#define MIN_CLUSTER_BITS        9           // 512 bytes minimum
#define MAX_CLUSTER_BITS        21          // 2 MB maximum
#define DEFAULT_CLUSTER_SIZE    65536       // 64 KB default

// Size limits (qemu implementation)
#define QCOW_MAX_L1_SIZE        (32 * 1024 * 1024)   // 32 MB
#define QCOW_MAX_REFTABLE_SIZE  (8 * 1024 * 1024)    // 8 MB
#define QCOW_MAX_SNAPSHOTS      65536
#define QCOW_MAX_CLUSTER_OFFSET ((1ULL << 56) - 1)   // ~64 PB

// Entry sizes
#define L1E_SIZE                8           // 8 bytes per L1 entry
#define L2E_SIZE_NORMAL         8           // 8 bytes per standard L2 entry
#define L2E_SIZE_EXTENDED       16          // 16 bytes per extended L2 entry
#define REFTABLE_ENTRY_SIZE     8           // 8 bytes per refcount table entry

// Compression
#define QCOW2_COMPRESSED_SECTOR_SIZE  512

// Flags in L1/L2 entries
#define QCOW_OFLAG_COPIED       (1ULL << 63)  // Refcount == 1
#define QCOW_OFLAG_COMPRESSED   (1ULL << 62)  // Cluster is compressed
#define QCOW_OFLAG_ZERO         (1ULL << 0)   // Reads as zeros (v3+)
```

qemu also limits a backing file name to 1023 bytes (the header's
`backing_file_size`) and an image to 65535 persistent bitmaps.

## Subcluster Types

Every L2 entry, classic or extended, is decided by one classifier in
the qcow2 crate: `subcluster_type()` for a
single subcluster and `subcluster_range()` for a run of them. They
transcribe qemu's `qcow2_get_cluster_type`,
`qcow2_get_subcluster_type` and `qcow2_get_subcluster_range_type`
(`block/qcow2.h` and `block/qcow2-cluster.c`, as of qemu v10.0.0).
The reader, `map`, `measure` and `check` all take their answer from
it rather than decoding L2 entries themselves.

A subcluster is normal, zero (plain or allocated), unallocated (plain
or allocated), compressed, or invalid. Invalid entries are refused with
"Invalid cluster entry found". With an external data file, an entry of
`QCOW_OFLAG_COPIED` and host offset 0 is a normal cluster at offset 0.
See [Invalid qcow2 subcluster entries are refused](/components/instar/quirks/image-structure/#invalid-qcow2-subcluster-entries-are-refused-as-in-qemu-img)
for the observable behaviour.

## Implementation notes

Practical guidance for implementing a qcow2 parser or converter: what to
validate, and the cases that are easy to get wrong.

### Cluster Alignment Validation

Critical offsets must be cluster-aligned:

```c
bool is_cluster_aligned(uint64_t offset, int cluster_bits) {
    uint64_t cluster_size = 1ULL << cluster_bits;
    return (offset & (cluster_size - 1)) == 0;
}

// Validate on read:
if (!is_cluster_aligned(l1_table_offset, cluster_bits)) {
    return ERROR_INVALID_L1_OFFSET;
}
```

Validate alignment for:
- L1 table offset
- L2 table offsets (in L1 entries)
- Refcount table offset
- Refcount block offsets
- Snapshot table offset
- LUKS header offset (if encrypted)

### Reserved Bits

**Reject images with non-zero reserved bits.**

```c
if (l1_entry & L1E_RESERVED_MASK) {
    return ERROR_RESERVED_BITS_SET;
}

if (l2_entry & L2E_STD_RESERVED_MASK) {
    return ERROR_RESERVED_BITS_SET;
}
```

This catches:
- Corrupted images
- Future format extensions you don't understand

### Zero vs Unallocated Clusters

These are semantically different:

| Condition | Meaning |
|-----------|---------|
| L2 entry = 0 | Unallocated: read from backing file |
| L2 entry with ZERO flag, offset = 0 | Reads as zeros (no backing) |
| L2 entry with ZERO flag, offset != 0 | Allocated but reads as zeros |

```c
if (l2_entry == 0) {
    // Unallocated - check backing file
    if (backing_file) {
        return read_from_backing(backing_file, guest_offset, buf, len);
    } else {
        memset(buf, 0, len);
        return 0;
    }
} else if (l2_entry & QCOW_OFLAG_ZERO) {
    // Explicitly zero
    memset(buf, 0, len);
    return 0;
}
```

### Backing File Chain

Backing files can chain arbitrarily deep:

```
image.qcow2 --> base.qcow2 --> golden.qcow2 --> raw.img
```

Resolution algorithm:
```c
int read_cluster(QCow2Image *img, uint64_t offset, void *buf) {
    uint64_t l2_entry = get_l2_entry(img, offset);

    if (l2_entry == 0) {
        // Unallocated - recurse to backing
        if (img->backing) {
            return read_cluster(img->backing, offset, buf);
        }
        memset(buf, 0, img->cluster_size);
        return 0;
    }

    // Read from this image
    return read_data_cluster(img, l2_entry, buf);
}
```

**Prevent infinite loops** - track chain depth or detect cycles.

### Header Extension Parsing

```c
int parse_header_extensions(const uint8_t *buf, size_t len) {
    size_t offset = header_length;  // Start after header

    while (offset + 8 <= len) {
        uint32_t type = read_be32(buf + offset);
        uint32_t length = read_be32(buf + offset + 4);

        if (type == 0) {
            break;  // End marker
        }

        // Process extension based on type
        switch (type) {
        case 0xe2792aca:  // Backing format
            // ...
            break;
        case 0x0537be77:  // Crypto header
            // ...
            break;
        // Unknown extensions: skip
        }

        // Advance to next (8-byte aligned)
        offset += 8 + ((length + 7) & ~7);
    }

    return 0;
}
```

### L2 Table Caching

L2 tables should be cached for performance:

```c
typedef struct L2Cache {
    uint64_t l1_index;      // Which L1 entry this covers
    uint64_t *entries;      // Cached L2 entries
    bool dirty;             // Modified since load
} L2Cache;

// Simple LRU cache
#define L2_CACHE_SIZE 16
L2Cache l2_cache[L2_CACHE_SIZE];
```

Cache invalidation needed when:
- Switching to different image
- After writes that modify L2 tables

### Compressed Cluster Handling

Decompression requires full cluster buffer:

```c
int read_compressed_cluster(QCow2Image *img, uint64_t l2_entry,
                            uint64_t guest_offset, void *buf, size_t len) {
    uint64_t coffset;
    int csize;
    parse_compressed_entry(l2_entry, &coffset, &csize);

    // Read compressed data
    uint8_t *compressed = malloc(csize);
    pread(img->fd, compressed, csize, coffset);

    // Decompress to full cluster
    uint8_t *decompressed = malloc(img->cluster_size);
    decompress(compressed, csize, decompressed, img->cluster_size);

    // Copy requested range
    size_t in_cluster = guest_offset & (img->cluster_size - 1);
    memcpy(buf, decompressed + in_cluster, len);

    free(compressed);
    free(decompressed);
    return 0;
}
```

### Error Handling

Robust parsing should handle:

```c
typedef enum QCow2Error {
    QCOW2_OK = 0,
    QCOW2_ERR_INVALID_MAGIC,
    QCOW2_ERR_UNSUPPORTED_VERSION,
    QCOW2_ERR_UNKNOWN_FEATURE,      // Incompatible feature set
    QCOW2_ERR_CORRUPT,              // CORRUPT flag set
    QCOW2_ERR_INVALID_CLUSTER_BITS,
    QCOW2_ERR_INVALID_REFCOUNT_ORDER,
    QCOW2_ERR_MISALIGNED_OFFSET,
    QCOW2_ERR_RESERVED_BITS,
    QCOW2_ERR_IO_ERROR,
    QCOW2_ERR_DECOMPRESSION,
    QCOW2_ERR_DECRYPTION,
} QCow2Error;
```

### Consistency Checking

Validate on open:

```c
int validate_qcow2(QCow2Image *img) {
    // Check magic
    if (img->header.magic != QCOW_MAGIC) {
        return QCOW2_ERR_INVALID_MAGIC;
    }

    // Check version
    if (img->header.version < 2 || img->header.version > 3) {
        return QCOW2_ERR_UNSUPPORTED_VERSION;
    }

    // Check incompatible features
    uint64_t unknown = img->header.incompatible_features & ~KNOWN_INCOMPAT;
    if (unknown) {
        return QCOW2_ERR_UNKNOWN_FEATURE;
    }

    // Check corrupt flag
    if (img->header.incompatible_features & QCOW2_INCOMPAT_CORRUPT) {
        return QCOW2_ERR_CORRUPT;
    }

    // Validate cluster_bits
    if (img->header.cluster_bits < 9 || img->header.cluster_bits > 21) {
        return QCOW2_ERR_INVALID_CLUSTER_BITS;
    }

    // Validate refcount_order (v3 only)
    if (img->header.version >= 3 && img->header.refcount_order > 6) {
        return QCOW2_ERR_INVALID_REFCOUNT_ORDER;
    }

    return QCOW2_OK;
}
```

## References

qemu source code:

- `block/qcow2.h` - Structure definitions
- `block/qcow2.c` - Core implementation
- `block/qcow2-cluster.c` - Cluster operations
- `block/qcow2-refcount.c` - Reference counting
- `block/qcow2-snapshot.c` - Snapshot handling
- `docs/interop/qcow2.txt` - Official specification

Other implementations:

- **qcow2-rs** (Rust): https://github.com/panda-re/qcow-rs
- **go-qcow2** (Go): https://github.com/zchee/go-qcow2
- **ocaml-qcow** (OCaml): https://github.com/mirage/ocaml-qcow
- **qcow2-parser** (Python): https://github.com/nirs/qcow2-parser

Articles:

- Subcluster allocation: https://blogs.igalia.com/berto/2020/12/03/subcluster-allocation-for-qcow2-images/
- Metadata checks: https://blogs.igalia.com/berto/2017/02/08/qemu-and-the-qcow2-metadata-checks/
- L2 cache tuning: https://www.ibm.com/blog/how-to-tune-qemu-l2-cache-size-and-qcow2-cluster-size/

See also: [L1 and L2 tables](/components/instar/qcow2/qcow2-l1l2-tables/), [reference counting](/components/instar/qcow2/qcow2-refcount/),
[snapshots](/components/instar/qcow2/qcow2-snapshots/), [compression](/components/instar/qcow2/qcow2-compression/) and
[encryption](/components/instar/qcow2/qcow2-encryption/).
