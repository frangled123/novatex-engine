// SPDX-License-Identifier: GPL-2.0-or-later
//! LuaHBTeX retains all token numbers. A published segment contains only
//! (value, number) pairs. The next number is the adjacent pair, or zero.
#![cfg_attr(not(test), no_std)]
use core::mem::{align_of, offset_of, size_of};

const LIMIT: usize = 1 << 20;
const SLOTS: usize = 4096;
const WIDTH: usize = 96;

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Word {
    value: i32,
    next: i32,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Token {
    value: i32,
    number: i32,
}

#[repr(C)]
struct Segment {
    generation: u32,
    owner: i32,
    body: u16,
    repeated: u16,
    len: u32,
    words: [Token; WIDTH],
}

#[repr(C)]
pub struct Store {
    // Exclusive ownership of every indexed edge. Zero means unbound.
    reverse: [u16; LIMIT],
    segments: [Segment; SLOTS],
    clock: u32,
    #[cfg(span_audit)]
    reads: u64,
}

const _: () = {
    assert!(size_of::<Word>() == 8 && align_of::<Word>() == 4 && offset_of!(Word, next) == 4);
    assert!(size_of::<Token>() == 8 && offset_of!(Token, number) == 4);
    assert!(size_of::<Segment>() == 784 && align_of::<Segment>() == 4);
    assert!(offset_of!(Segment, words) == 16 && offset_of!(Segment, body) == 8);
    assert!(offset_of!(Segment, repeated) == 10);
    assert!(offset_of!(Store, segments) == 2 * LIMIT && SLOTS <= u16::MAX as usize);
};

extern "C" {
    fn calloc(n: usize, size: usize) -> *mut Store;
    fn free(s: *mut Store);
}

// SAFETY: only the owning process frees the allocation, once, after use.
// Integer fields admit all-zero initialization. C only views the prefix.
#[no_mangle]
pub unsafe extern "C" fn cp_span_new() -> *mut Store {
    calloc(1, size_of::<Store>())
}

#[no_mangle]
pub unsafe extern "C" fn cp_span_free(store: *mut Store) {
    free(store)
}

#[cfg(span_audit)]
#[no_mangle]
pub extern "C" fn ft_reads(store: &Store) -> u64 {
    store.reads
}

impl Store {
    fn retire(&mut self, index: usize) {
        let segment = &mut self.segments[index];
        segment.generation = 0;
        for cell in segment.words.iter().take(segment.len as usize) {
            // Only a completed, bounded walk can set len. No partial
            // publication or simultaneous owner can leave a stale edge.
            unsafe { *self.reverse.get_unchecked_mut(cell.number as usize) = 0; }
        }
        segment.len = 0;
    }
}

// SAFETY: all C readers are suspended throughout each exclusive borrow.
// Call before any write to either half of an indexed word.
#[no_mangle]
pub extern "C" fn cp_span_write(store: &mut Store, number: usize) {
    if let Some(&id) = store.reverse.get(number) {
        if id != 0 && id as usize <= SLOTS {
            store.retire((id - 1) as usize);
        }
    }
}

// SAFETY: live, exclusive Store and disjoint, initialized reachable arena
// cells below bound. The C owner cannot call TeX or Lua during this walk.
// Positive owners include the template through end_match, excluding the
// refcount header. Negative owners are unheaded parameters keyed by -first.
#[no_mangle]
pub unsafe extern "C" fn ft_install(
    store: *mut Store, arena: *const Word, bound: usize, owner: i32, first: i32, end_match: i32,
) -> u32 {
    if store.is_null() || !store.is_aligned() || arena.is_null() || !arena.is_aligned()
        || first <= 0 || (owner != -first && (owner <= 0 || owner as usize >= bound)) {
        return 0;
    }
    let s = &mut *store;
    if s.clock == u32::MAX {
        return 0;
    }
    let slot = owner as usize & (SLOTS - 1);
    s.retire(slot);
    let (mut pos, mut body, mut len) = (first, 0, 0);
    let (mut used, mut repeated) = (0u16, 0u16);
    while pos != 0 {
        if pos as usize >= bound.min(LIMIT) || pos == owner || len >= WIDTH {
            return 0;
        }
        let word = arena.add(pos as usize).read();
        #[cfg(span_audit)]
        { s.reads += 1; }
        s.segments[slot].words[len] = Token { value: word.value, number: pos };
        len += 1;
        if owner > 0 && body == 0 && word.value == end_match {
            body = len;
        } else if body != 0 {
            let index = word.value.wrapping_sub(0x0a00000) as u32;
            if (1..=9).contains(&index) {
                let bit = 1u16 << index;
                repeated |= used & bit;
                used |= bit;
            }
        }
        pos = word.next;
    }
    if (owner > 0 && body == 0) || body == len {
        return 0;
    }
    for i in 0..len.min(WIDTH) {
        let number = s.segments[slot].words[i].number as usize;
        cp_span_write(s, number);
        *s.reverse.get_unchecked_mut(number) = (slot + 1) as u16;
    }
    s.clock += 1;
    let segment = &mut s.segments[slot];
    segment.owner = owner;
    segment.body = body as u16;
    segment.repeated = repeated;
    segment.len = len as u32;
    segment.generation = s.clock;
    s.clock
}

#[cfg(test)]
mod tests {
    use super::*;
    use core::ptr;

    #[test]
    fn generation_rejects_sharing_reuse_and_stale_readers() {
        unsafe {
            let store = cp_span_new();
            assert!(!store.is_null());
            let mut a = [Word { value: 7, next: 0 }; 4104];
            a[1].next = 3;
            a[3] = Word { value: 99, next: 4 };
            a[4].next = 2;
            let install = move |owner, start, words: &[Word]| {
                ft_install(store, words.as_ptr(), words.len(), owner, start, 99)
            };
            let first = install(5, 1, &a);
            assert_ne!(first, 0);
            assert_eq!((*store).segments[5].body, 2);
            assert_eq!((*store).segments[5].words[3].number, 2);
            let second = install(6, 3, &a);
            assert!(second > first);
            assert_eq!((*store).segments[5].generation, 0);
            assert_eq!((*store).reverse[1], 0);
            cp_span_write(&mut *store, 4);
            assert_eq!((*store).reverse[3], 0);
            assert_eq!((*store).reverse[2], 0);
            a[2].value = 42;
            let third = install(6, 1, &a);
            assert!(third > second);
            assert_eq!((*store).segments[6].words[3].value, 42);
            let fourth = install(4102, 3, &a);
            assert!(fourth > third);
            assert_eq!((*store).reverse[1], 0);
            (*store).clock = u32::MAX;
            assert_eq!(install(6, 1, &a), 0);
            assert_eq!((*store).segments[6].generation, fourth);
            cp_span_write(&mut *store, 3);
            assert_eq!((*store).segments[6].generation, 0);
            cp_span_free(store);
        }
    }

    #[test]
    fn argument_segments_share_until_the_last_edge_is_relinked() {
        unsafe {
            let store = cp_span_new();
            assert!(!store.is_null());
            let mut a = [Word { value: 0x0a00001, next: 0 }; 7];
            a[1] = Word { value: 99, next: 2 };
            a[2].next = 3;
            a[4].next = 5;
            assert_ne!(ft_install(store, a.as_ptr(), a.len(), 6, 1, 99), 0);
            assert_eq!((*store).segments[6].repeated, 2);
            assert_eq!(ft_install(store, a.as_ptr(), a.len(), -3, 4, 99), 0);
            let epoch = ft_install(store, a.as_ptr(), a.len(), -4, 4, 99);
            assert_ne!(epoch, 0);
            let seg = &(*store).segments[SLOTS - 4];
            assert_eq!((seg.body, seg.repeated, seg.owner, seg.len), (0, 0, -4, 2));
            cp_span_write(&mut *store, 5);
            assert_eq!((*store).reverse[4], 0);
            assert_eq!((*store).segments[SLOTS - 4].generation, 0);
            assert_ne!((*store).segments[6].generation, 0);
            cp_span_free(store);
        }
    }

    #[test]
    fn incomplete_templates_leave_no_bindings() {
        unsafe {
            let s = cp_span_new();
            assert!(!s.is_null());
            let mut a = [Word { value: 99, next: 0 }; WIDTH + 3];
            let n = a.len();
            let p = a.as_ptr();
            assert_eq!(ft_install(ptr::null_mut(), p, n, 98, 1, 99), 0);
            assert_eq!(ft_install(s, ptr::null(), n, 98, 1, 99), 0);
            assert_eq!(ft_install(s, p.cast::<u8>().add(1).cast(), n, 98, 1, 99), 0);
            assert_eq!(ft_install(s.cast::<u8>().add(1).cast(), p, n, 98, 1, 99), 0);
            assert_eq!(ft_install(s, p, n, 98, 1, 99), 0);
            for i in 1..=WIDTH { a[i].next = (i + 1) as i32; }
            assert_eq!(ft_install(s, a.as_ptr(), n, 98, 1, 99), 0);
            for invalid in [-1, 1, 98, n as i32, LIMIT as i32] {
                a[WIDTH].next = invalid;
                assert_eq!(ft_install(s, a.as_ptr(), n, 98, 1, 99), 0);
            }
            a[WIDTH].next = 0;
            assert_eq!(ft_install(s, a.as_ptr(), n, 98, 1, 55), 0);
            assert!((*s).reverse.iter().all(|&id| id == 0));
            assert_ne!(ft_install(s, a.as_ptr(), n, 98, 1, 99), 0);
            assert_eq!((*s).segments[98].len as usize, WIDTH);
            cp_span_free(s);
        }
    }
}
