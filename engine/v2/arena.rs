// SPDX-License-Identifier: GPL-2.0-or-later
//! One exclusively borrowed descriptor per single-threaded TeX execution.
//! Never call TeX or Lua while a Rust frame is active.
#![cfg_attr(not(test), no_std)]

use core::{ffi::c_void, ptr};
mod spans;

const ABI: u32 = 0x0002_0001;
const N: usize = 8;
const IDLE: u32 = 0;
const LIVE: u32 = 1;
const BUSY: u32 = 2;

extern "C" {
    fn calloc(n: usize, width: usize) -> *mut c_void;
    fn realloc(p: *mut c_void, bytes: usize) -> *mut c_void;
    fn free(p: *mut c_void);
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Region {
    data: *mut c_void,
    bytes: usize,
}

const EMPTY: Region = Region { data: ptr::null_mut(), bytes: 0 };

#[repr(C)]
pub struct Context {
    generation: u64,
    used: usize,
    limit: usize,
    abi: u32,
    state: u32,
    slots: [Region; N],
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Request {
    slot: u32,
    width: u32,
    count: usize,
}

// The host owns the descriptor and zero-initializes it once. Generation zero
// is never a live lease. The serial C bridge retains its current lease.
#[no_mangle]
pub extern "C" fn nv2_start(c: &mut Context, abi: u32, limit: usize) -> u64 {
    if abi != ABI || c.state != IDLE || limit == 0 || c.generation == u64::MAX {
        return 0;
    }
    c.abi = abi;
    c.limit = limit;
    c.generation += 1;
    c.state = LIVE;
    c.generation
}

fn valid(c: &Context, lease: u64) -> bool {
    c.abi == ABI && c.state == LIVE && c.generation == lease && lease != 0
}

// SAFETY: r points to n initialized Request objects outside c and its regions.
// Each batch either installs all regions or leaves the old pointers untouched.
#[no_mangle]
pub unsafe extern "C" fn nv2_reserve(c: &mut Context, lease: u64, r: *const Request, n: usize) -> i32 {
    if !valid(c, lease) || r.is_null() || n == 0 || n > N {
        return 1;
    }
    let mut plan = [EMPTY; N];
    let mut total = c.used;
    for req in core::slice::from_raw_parts(r, n) {
        let i = req.slot as usize;
        if i >= N || c.slots[i].bytes != 0 || plan[i].bytes != 0 {
            return 2;
        }
        let bytes = req.count.saturating_mul(req.width as usize);
        if bytes == 0 || bytes > isize::MAX as usize || bytes > c.limit.saturating_sub(total) {
            return 3;
        }
        plan[i].bytes = bytes;
        total += bytes;
    }
    c.state = BUSY;
    for i in 0..N {
        if plan[i].bytes != 0 {
            plan[i].data = calloc(1, plan[i].bytes);
            if plan[i].data.is_null() {
                for item in &plan {
                    free(item.data);
                }
                c.state = LIVE;
                return 4;
            }
        }
    }
    for (dest, item) in c.slots.iter_mut().zip(plan) {
        if item.bytes != 0 {
            *dest = item;
        }
    }
    c.used = total;
    c.state = LIVE;
    0
}

// The caller holds indices, never interior pointers, across an extension.
// Only the live owner can grow an allocation. A failed realloc keeps it valid.
#[no_mangle]
pub unsafe extern "C" fn nv2_grow(c: &mut Context, lease: u64, slot: u32,
                                   base: *mut c_void, bytes: usize) -> *mut c_void {
    if !valid(c, lease) || base.is_null() || bytes > isize::MAX as usize {
        return ptr::null_mut();
    }
    let Some(old) = c.slots.get_mut(slot as usize) else { return ptr::null_mut() };
    if old.data != base || bytes <= old.bytes || bytes-old.bytes > c.limit.saturating_sub(c.used) {
        return ptr::null_mut();
    }
    c.state = BUSY;
    let next = realloc(old.data, bytes);
    if !next.is_null() {
        ptr::write_bytes(next.cast::<u8>().add(old.bytes), 0, bytes-old.bytes);
        c.used += bytes-old.bytes;
        *old = Region { data: next, bytes };
    }
    c.state = LIVE;
    next
}

// SAFETY: C has stopped using every borrowed view, including callback views.
#[no_mangle]
pub unsafe extern "C" fn nv2_reset(c: &mut Context, lease: u64) -> i32 {
    if !valid(c, lease) {
        return 1;
    }
    c.state = BUSY;
    for v in &mut c.slots {
        free(v.data);
        *v = EMPTY;
    }
    c.used = 0;
    c.limit = 0;
    c.state = IDLE;
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn independent_jobs_and_expired_leases() {
        unsafe {
            let mut a: Context = core::mem::zeroed();
            let mut b: Context = core::mem::zeroed();
            let req = Request { slot: 3, width: 8, count: 2 };
            assert_eq!(nv2_start(&mut a, ABI-1, 100), 0);
            let old = nv2_start(&mut a, ABI, 1024);
            assert_eq!(nv2_start(&mut a, ABI, 1), 0);
            assert_eq!(nv2_reserve(&mut a, old, &req, 1), 0);
            *a.slots[3].data.cast::<u64>() = 42;
            for _ in 0..300 {
                let lease = nv2_start(&mut b, ABI, 64);
                assert_eq!(nv2_reserve(&mut b, lease, &req, 1), 0);
                let ptr = b.slots[3].data;
                assert_eq!(*ptr.cast::<u64>(), 0);
                *ptr.cast::<u64>() = 7;
                assert!(nv2_grow(&mut b, lease, 3, a.slots[3].data, 32).is_null());
                assert!(nv2_grow(&mut b, lease, 3, ptr, 65).is_null());
                let grown = nv2_grow(&mut b, lease, 3, ptr, 64);
                assert!(!grown.is_null());
                assert_eq!(*grown.cast::<u64>(), 7);
                assert_eq!(*grown.cast::<u64>().add(7), 0);
                assert_eq!(nv2_reset(&mut b, lease), 0);
                assert_eq!(b.used, 0);
                assert_eq!(*a.slots[3].data.cast::<u64>(), 42);
            }
            assert_eq!(nv2_reset(&mut a, old), 0);
            let fresh = nv2_start(&mut a, ABI, 128);
            assert_ne!(old, fresh);
            assert_ne!(nv2_reset(&mut a, old), 0);
            assert_ne!(nv2_reserve(&mut a, old, &req, 1), 0);
            assert_eq!(nv2_reserve(&mut a, fresh, &req, 1), 0);
            assert_eq!(*a.slots[3].data.cast::<u64>(), 0);
            assert_eq!(nv2_reset(&mut a, fresh), 0);
        }
    }

    #[test]
    fn no_half_install_or_reentry() {
        unsafe {
            let mut a: Context = core::mem::zeroed();
            let lease = nv2_start(&mut a, ABI, 4096);
            let first = Request { slot: 0, width: 8, count: 4 };
            for next in [first, Request { slot: 1, count: usize::MAX, ..first },
                         Request { slot: 1, count: 512, ..first }, Request { slot: 8, ..first }] {
                assert_ne!(nv2_reserve(&mut a, lease, [first, next].as_ptr(), 2), 0);
                assert_eq!(a.used, 0);
                assert!(a.slots.iter().all(|s| s.data.is_null()));
            }
            a.state = BUSY;
            assert_ne!(nv2_reset(&mut a, lease), 0);
            assert_ne!(nv2_reserve(&mut a, lease, &first, 1), 0);
            a.state = LIVE;
            assert_eq!(nv2_reset(&mut a, lease), 0);
            assert_ne!(nv2_reset(&mut a, lease), 0);
        }
    }
}
