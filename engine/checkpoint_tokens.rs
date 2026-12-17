// SPDX-License-Identifier: GPL-2.0-or-later
//! Contiguous execution storage. LuaTeX keeps the legacy token numbers for
//! identity, diagnostics and slow paths. Every writer invalidates before store.
#![cfg_attr(not(test), no_std)]
use core::{mem::size_of, ptr};

const SLOTS: usize = 4096;
const WIDTH: usize = 96;
const LIMIT: usize = 1 << 20;

#[repr(C)]
#[derive(Copy, Clone, Debug, PartialEq)]
pub struct Word {
    value: i32,
    next: i32,
}

#[repr(C)]
#[derive(Copy, Clone)]
struct Cell {
    pos: i32,
    word: Word,
}

#[repr(C)]
struct Body {
    epoch: u32,
    owner: i32,
    len: u32,
    cells: [Cell; WIDTH],
}

#[repr(C)]
pub struct Store {
    // High 32 bits are the nonzero generation. The remaining fields are
    // slot and index. C tests zero only, outside any Rust borrow.
    reverse: [u64; LIMIT],
    bodies: [Body; SLOTS],
    epoch: u32,
    #[cfg(span_audit)]
    counts: [u64; 6],
}

extern "C" {
    fn calloc(n: usize, size: usize) -> *mut Store;
    fn free(s: *mut Store);
}

macro_rules! count {
    ($s:expr, $k:literal) => {
        #[cfg(span_audit)]
        { $s.counts[$k] += 1; }
    };
}

#[no_mangle]
pub unsafe extern "C" fn cp_span_new() -> *mut Store {
    // Only integer fields, zero is a valid value for every member.
    calloc(1, size_of::<Store>())
}

#[no_mangle]
pub unsafe extern "C" fn cp_span_free(s: *mut Store) {
    free(s)
}

#[cfg(span_audit)]
#[no_mangle]
pub unsafe extern "C" fn cp_span_count(s: &Store, key: usize) -> u64 {
    s.counts.get(key).copied().unwrap_or(0)
}

impl Store {
    fn retire(&mut self, slot: usize) {
        let body = &mut self.bodies[slot];
        // Clear reverse edges even when evicted by an unrelated owner.
        for cell in body.cells.iter().take(body.len as usize) {
            unsafe { *self.reverse.get_unchecked_mut(cell.pos as usize) = 0; }
        }
        body.len = 0;
        body.epoch = 0;
    }
}

// SAFETY (all calls): one exclusive live Store, C never calls back while a
// borrow is live. No node pointer survives allocation, mutation or a callback.
#[no_mangle]
pub unsafe extern "C" fn cp_span_write(s: &mut Store, pos: usize) {
    let Some(&binding) = s.reverse.get(pos) else { return };
    if binding == 0 { return; }
    let slot = (binding as usize >> 8) & (SLOTS - 1);
    if s.bodies[slot].epoch == (binding >> 32) as u32 {
        count!(s, 4);
        s.retire(slot);
    }
}

#[no_mangle]
pub unsafe extern "C" fn cp_span_begin(s: &mut Store, words: *const Word, bound: usize,
                                        owner: i32, start: i32) {
    if start <= 0 || owner <= 0 || words.is_null() { return; }
    count!(s, 0);
    let slot = owner as usize & (SLOTS - 1);
    let old = s.bodies.get_unchecked(slot);
    if old.epoch != 0 && old.owner == owner && old.cells[0].pos == start {
        count!(s, 1);
        return;
    }
    if s.epoch == u32::MAX { return; }
    let mut cells = [Cell { pos: 0, word: Word { value: 0, next: 0 } }; WIDTH];
    let mut pos = start;
    let mut len = 0;
    for cell in &mut cells {
        if pos <= 0 || pos as usize >= bound.min(LIMIT) { return; }
        // Read only reachable live words, never create a slice of the arena.
        let word = words.add(pos as usize).read();
        count!(s, 2);
        *cell = Cell { pos, word };
        len += 1;
        pos = word.next;
        if pos == 0 { break; }
    }
    // Long and cyclic bodies stay on the old path. A body is installed
    // wholly, never truncated. Resolve shared or recycled cells first.
    if pos != 0 { return; }
    s.retire(slot);
    for cell in cells.iter().take(len) {
        cp_span_write(s, cell.pos as usize);
    }
    s.epoch += 1;
    let epoch = s.epoch;
    let body = s.bodies.get_unchecked_mut(slot);
    body.owner = owner;
    body.len = len as u32;
    body.epoch = epoch;
    for (i, cell) in cells.iter().take(len).enumerate() {
        *body.cells.get_unchecked_mut(i) = *cell;
        *s.reverse.get_unchecked_mut(cell.pos as usize) =
            ((epoch as u64) << 32) | ((slot as u64) << 8) | i as u64;
    }
    count!(s, 5);
}

#[no_mangle]
pub unsafe extern "C" fn cp_span_fetch(s: &mut Store, owner: i32, pos: i32, out: *mut Word) -> i32 {
    if pos <= 0 || pos as usize >= LIMIT || out.is_null() || !out.is_aligned() { return 0; }
    count!(s, 3);
    let key = *s.reverse.get_unchecked(pos as usize);
    if key == 0 { return 0; }
    let slot = (key as usize >> 8) & (SLOTS - 1);
    let i = (key & 255) as usize;
    let body = s.bodies.get_unchecked(slot);
    if body.epoch != (key >> 32) as u32 || body.owner != owner || i >= body.len as usize {
        return 0;
    }
    let cell = body.cells.get_unchecked(i);
    if cell.pos != pos { return 0; }
    ptr::write(out, cell.word);
    1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_recycled_and_colliding_bodies_retire_every_edge() {
        unsafe {
            let s = &mut *cp_span_new();
            let mut data = [Word { value: 71, next: 0 }; 4];
            data[1].next = 2;
            let mut out = core::mem::MaybeUninit::uninit();
            cp_span_begin(s, data.as_ptr(), 4, 9, 1);
            assert_eq!(cp_span_fetch(s, 9, 2, out.as_mut_ptr()), 1);
            assert_eq!(out.assume_init(), data[2]);
            cp_span_write(s, 2);
            data[2].value = 28;
            assert_eq!(cp_span_fetch(s, 9, 1, out.as_mut_ptr()), 0);
            cp_span_begin(s, data.as_ptr(), 4, 9, 1);
            assert_eq!(cp_span_fetch(s, 9, 2, out.as_mut_ptr()), 1);
            assert_eq!(out.assume_init().value, 28);
            cp_span_begin(s, data.as_ptr(), 4, 10, 2);
            assert_eq!(cp_span_fetch(s, 9, 1, out.as_mut_ptr()), 0);
            cp_span_begin(s, data.as_ptr(), 4, 4106, 3);
            assert_eq!(cp_span_fetch(s, 10, 2, out.as_mut_ptr()), 0);
            assert_eq!(cp_span_fetch(s, 4106, 3, out.as_mut_ptr()), 1);
            cp_span_free(s);
        }
    }

    #[test]
    fn generation_exhaustion_and_cycles_never_publish_a_partial_body() {
        unsafe {
            let s = &mut *cp_span_new();
            let words = [Word { value: 0, next: 1 }; 2];
            cp_span_begin(s, words.as_ptr(), 2, 4, 1);
            assert_eq!(s.epoch, 0);
            s.epoch = u32::MAX;
            cp_span_begin(s, words.as_ptr(), 2, 4, 1);
            assert_eq!(s.reverse[1], 0);
            cp_span_free(s);
        }
    }
}
