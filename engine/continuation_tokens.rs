// SPDX-License-Identifier: GPL-2.0-or-later
// Compiled after checkpoint_tokens.rs in a separate crate. Keep its ABI,
// allocation and retirement paths. No C view lives across a Rust borrow.
const _: () = {
    assert!(size_of::<Cell>() == 12 && size_of::<Body>() == 1164);
    assert!(core::mem::offset_of!(Store, bodies) == 8 * LIMIT);
    assert!(core::mem::offset_of!(Body, cells) == 12);
    assert!(core::mem::offset_of!(Cell, word) == 4);
    assert!(SLOTS == 4096 && WIDTH == 96 && LIMIT == 1048576);
};

#[no_mangle]
pub unsafe extern "C" fn cp_run_write(s: &mut Store, pos: usize) {
    count!(s, 3); // actual C-to-Rust writer calls, excluding internal evictions
    cp_span_write(s, pos);
}

// SAFETY: as in cp_span_begin, the owner supplies a live, initialized
// Store and a separate arena with valid reachable words below the bound.
// C readers are suspended throughout. Return zero without publishing a
// partial list on a cycle, a long body, or a missing edge.
#[no_mangle]
pub unsafe extern "C" fn cp_run_install(store: *mut Store, words: *const Word,
                                        bound: usize, owner: i32, start: i32) -> u32 {
    if store.is_null() || !store.is_aligned() || words.is_null() || !words.is_aligned() ||
        owner <= 0 || start <= 0 { return 0; }
    let s = &mut *store;
    count!(s, 0);
    if s.epoch == u32::MAX { return 0; }
    let slot = owner as usize & (SLOTS - 1);
    s.retire(slot);
    // Build directly in the retired slot. All cells were initialized by
    // calloc. Only the final published prefix is ever visible to a cursor.
    let mut pos = start;
    let mut n = 0;
    while pos != 0 {
        if pos < 0 || pos as usize >= bound.min(LIMIT) || n == WIDTH { return 0; }
        let word = words.add(pos as usize).read();
        count!(s, 2);
        *s.bodies.get_unchecked_mut(slot).cells.get_unchecked_mut(n) = Cell { pos, word };
        pos = word.next;
        n += 1;
    }
    if n < 2 { return 0; }
    for i in 0..n {
        let p = s.bodies.get_unchecked(slot).cells.get_unchecked(i).pos as usize;
        cp_span_write(s, p);
    }
    s.epoch += 1;
    let epoch = s.epoch;
    let body = s.bodies.get_unchecked_mut(slot);
    for i in 0..n {
        let p = body.cells.get_unchecked(i).pos as usize;
        *s.reverse.get_unchecked_mut(p) =
            ((epoch as u64) << 32) | ((slot as u64) << 8) | i as u64;
    }
    body.owner = owner;
    body.len = n as u32;
    body.epoch = epoch;
    count!(s, 5);
    epoch
}

#[cfg(test)]
mod run_tests {
    use super::*;

    #[test]
    fn incomplete_runs_never_publish_and_all_edges_retire_before_reuse() {
        unsafe {
            let store = cp_span_new();
            assert!(!store.is_null());
            let mut words = [Word { value: 1, next: 0 }; WIDTH + 3];
            let ptr = words.as_ptr();
            assert_eq!(cp_run_install(ptr::null_mut(), ptr, words.len(), 1, 1), 0);
            assert_eq!(cp_run_install(store, ptr::null(), words.len(), 1, 1), 0);
            assert_eq!(cp_run_install(store, ptr, words.len(), 1, 1), 0);
            for i in 1..=WIDTH { words[i].next = (i + 1) as i32; }
            assert_eq!(cp_run_install(store, words.as_ptr(), words.len(), 2, 1), 0);
            assert_eq!(cp_run_install(store, words.as_ptr(), WIDTH, 2, 1), 0);
            words[WIDTH].next = 1;
            assert_eq!(cp_run_install(store, words.as_ptr(), words.len(), 2, 1), 0);
            assert_eq!((*store).bodies[2].epoch, 0);
            assert_eq!((*store).reverse[1], 0);
            words[WIDTH].next = 0;
            let a = cp_run_install(store, words.as_ptr(), words.len(), 2, 1);
            assert_ne!(a, 0);
            assert_eq!((*store).bodies[2].len as usize, WIDTH);
            let b = cp_run_install(store, words.as_ptr(), words.len(), 3, 2);
            assert!(b > a && (*store).bodies[2].epoch == 0);
            assert_eq!((*store).reverse[1], 0);
            cp_run_write(&mut *store, WIDTH);
            assert_eq!((*store).reverse[2], 0);
            assert_eq!((*store).bodies[3].epoch, 0);
            words[2].value = 9;
            let c = cp_run_install(store, words.as_ptr(), words.len(), 3, 2);
            assert!(c > b && (*store).bodies[3].cells[0].word.value == 9);
            let d = cp_run_install(store, words.as_ptr(), words.len(), 4099, 3);
            assert!(d > c && (*store).reverse[2] == 0);
            (*store).epoch = u32::MAX;
            assert_eq!(cp_run_install(store, words.as_ptr(), words.len(), 3, 1), 0);
            assert_eq!((*store).bodies[3].epoch, d);
            cp_span_free(store);
        }
    }
}
