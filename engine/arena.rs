// SPDX-License-Identifier: GPL-2.0-or-later
//! Parameter lifetime metadata only. Values and links stay in TeX's numbered arena.
#![cfg_attr(not(test), no_std)]
use core::mem::{align_of, offset_of, size_of};

#[repr(C)]
pub struct Range {
    tail: i32,
    count: i32,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Cell {
    value: i32,
    next: i32,
}

const _: () = {
    assert!(size_of::<Range>() == 8 && align_of::<Range>() == 4 && offset_of!(Range, count) == 4);
    assert!(size_of::<Cell>() == 8 && align_of::<Cell>() == 4 && offset_of!(Cell, next) == 4);
};

extern "C" {
    fn calloc(count: usize, width: usize) -> *mut Range;
    fn free(p: *mut Range);
}

// Call once after TeX has fixed the capacity of param_stack. The caller
// owns exactly one allocation per process image, not one per call.
#[no_mangle]
pub extern "C" fn nv_ranges(capacity: i32) -> *mut Range {
    if !(1..=32767).contains(&capacity) {
        return core::ptr::null_mut();
    }
    unsafe { calloc(capacity as usize, size_of::<Range>()) }
}

/// # Safety
/// p is null or a live allocation from nv_ranges, with no concurrent readers.
#[no_mangle]
pub unsafe extern "C" fn nv_ranges_free(p: *mut Range) {
    free(p);
}

/// # Safety
/// Audit only. Every reachable cell within the C-supplied bound is initialized.
/// A callback, stack transition or arena relocation cannot occur during the walk.
/// Never borrow the uninitialized portion of fixmem as a slice.
#[cfg(any(test, arena_audit))]
#[no_mangle]
pub unsafe extern "C" fn nv_exact(arena: *const Cell, bound: usize, mut at: i32,
                                  tail: i32, count: i32) -> i32 {
    if arena.is_null() || !arena.is_aligned() || count <= 0 || count as usize >= bound {
        return 0;
    }
    for i in 0..count {
        if at <= 0 || at as usize >= bound || (at == tail) != (i == count - 1) {
            return 0;
        }
        at = (*arena.add(at as usize)).next;
    }
    i32::from(at == 0)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn live_ranges_reject_bad_tails_reuse_and_misalignment() {
        unsafe {
            for cap in [-1, 0, 32768] { assert!(nv_ranges(cap).is_null()); }
            let table = nv_ranges(2);
            assert!(!table.is_null());
            assert_eq!((*table.add(1)).count, 0);
            *table = Range { tail: 2, count: 3 };
            let mut a = [Cell { value: -1, next: 0 }; 5];
            a[1].next = 4;
            a[4].next = 2;
            let exact = |p| nv_exact(p, 5, 1, (*table).tail, (*table).count);
            assert_eq!(exact(a.as_ptr()), 1);
            assert_eq!(exact(a.as_ptr().cast::<u8>().add(1).cast()), 0);
            assert_eq!(nv_exact(a.as_ptr(), 4, 1, 2, 3), 0);
            assert_eq!(nv_exact(a.as_ptr(), 5, 1, 4, 3), 0);
            for bad in [-1, 0, 4, 5, 1] {
                a[4].next = bad;
                assert_eq!(exact(a.as_ptr()), 0);
            }
            a[4].next = 2;
            a[2].next = 3;
            assert_eq!(exact(a.as_ptr()), 0);
            *table = Range { tail: 3, count: 4 };
            assert_eq!(nv_exact(a.as_ptr(), 5, 1, (*table).tail, (*table).count), 1);
            nv_ranges_free(table);
        }
    }
}
