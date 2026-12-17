// SPDX-License-Identifier: GPL-2.0-or-later
//! Bounded, non-allocating reads of the pinned LuaTeX token representation.
//! The caller owns both the list and the result and cannot run callbacks here.

const LEFT: i32 = 0x0200000;
const RIGHT: i32 = 0x0400000;
const MATH: i32 = 0x0600000;
const SPACE: i32 = 0x1400020;
const LETTER: i32 = 0x1600000;
const MATCH: i32 = 0x1a00000;
const END: i32 = 0x1c00000;
const CS: i32 = 0x1fffffff;

#[repr(C)]
#[derive(Copy, Clone)]
pub struct Word {
    value: i32,
    next: i32,
}

#[repr(C)]
#[derive(Copy, Clone)]
struct Cell {
    index: i32,
    word: Word,
}

#[repr(C)]
pub struct Plan {
    owner: i32,
    len: u32,
    body: u32,
    argc: u32,
    delims: [i32; 9],
    cells: [Cell; 64],
}

#[repr(C)]
struct Arg {
    start: u32,
    len: u32,
    strip: u32,
}

const CAPACITY: u32 = 96;

#[repr(C)]
pub struct Batch {
    len: u32,
    args: [Arg; 9],
    cells: [Cell; CAPACITY as usize],
}

struct Stream {
    words: *const Word,
    bound: usize,
    index: i32,
}

impl Stream {
    // SAFETY: the engine hands out exactly the allocated prefix. Only follow
    // live links, never create a slice covering uninitialized free cells.
    unsafe fn take(&mut self) -> Option<Cell> {
        let index = self.index;
        if index <= 0 || index as usize >= self.bound {
            return None;
        }
        let word = self.words.add(index as usize).read();
        self.index = word.next;
        Some(Cell { index, word })
    }
}

// SAFETY: words is borrowed for this call only. out is a separate, initialized
// region allocated by the caller. Zero owner means no published plan.
#[no_mangle]
pub unsafe extern "C" fn nv2_compile(
    abi: u32, words: *const Word, bound: usize, owner: i32, out: &mut Plan,
) -> i32 {
    out.owner = 0;
    if abi != super::ABI || words.is_null() || owner <= 0 || owner as usize >= bound {
        return 0;
    }
    let mut src = Stream { words, bound, index: owner };
    if src.take().is_none() {
        return 0;
    }
    out.argc = 0;
    out.body = 0;
    out.len = 0;
    let mut delimiter_allowed = false;
    for cell in &mut out.cells {
        let Some(node) = src.take() else { return 0 };
        *cell = node;
        out.len += 1;
        let token = node.word.value;
        if out.body == 0 {
            if token == END {
                out.body = out.len;
            } else if (MATCH..END).contains(&token) {
                let Some(d) = out.delims.get_mut(out.argc as usize) else { return 0 };
                *d = 0;
                out.argc += 1;
                delimiter_allowed = true;
            } else if delimiter_allowed && (LETTER..MATCH).contains(&token) {
                let Some(d) = out.delims.get_mut(out.argc.wrapping_sub(1) as usize) else { return 0 };
                *d = token;
                delimiter_allowed = false;
            } else if out.len != 1 || token != END + 1 {
                return 0;
            }
        }
        if src.index == 0 {
            if out.body == 0 {
                return 0;
            }
            out.owner = owner;
            return 1;
        }
    }
    0
}

// SAFETY: same word lifetime as compile. The plan must be a completed plan.
// C lends exclusive, aligned storage for one Batch, disjoint from both inputs.
// It may be uninitialized. Never form a Batch reference, even on success.
// Only a successful scan publishes args[..plan.argc] and cells[..len].
// Failure leaves no consumable result. Unused tails are never read or copied.
// No stack transitions here. In particular out_param must go to get_next.
// CS meanings, interrupts and outer command restrictions are checked in C.
#[no_mangle]
pub unsafe extern "C" fn nv2_scan(
    abi: u32, words: *const Word, bound: usize, start: i32, plan: &Plan, out: *mut Batch,
) -> i32 {
    if out.is_null() || !out.is_aligned() {
        return 0;
    }
    let length = core::ptr::addr_of_mut!((*out).len);
    length.write(0);
    if abi != super::ABI || words.is_null() || plan.owner == 0 || plan.argc > 9 {
        return 0;
    }
    let mut src = Stream { words, bound, index: start };
    let args = core::ptr::addr_of_mut!((*out).args).cast::<Arg>();
    let cells = core::ptr::addr_of_mut!((*out).cells).cast::<Cell>();
    let mut len = 0;
    for (i, &delim) in plan.delims.iter().take(plan.argc as usize).enumerate() {
        let mut arg = Arg { start: len, len: 0, strip: 0 };
        let mut depth = 0;
        let mut items = 0;
        loop {
            if len == CAPACITY {
                return 0;
            }
            let Some(node) = src.take() else { return 0 };
            cells.add(len as usize).write(node);
            len += 1;
            let t = node.word.value;
            if depth == 0 {
                if delim != 0 && t == delim {
                    break;
                }
                if delim == 0 && t == SPACE {
                    arg.start += 1;
                    continue;
                }
                items += 1;
            }
            if (LEFT..RIGHT).contains(&t) {
                depth += 1;
            } else if (RIGHT..MATH).contains(&t) {
                if depth == 0 {
                    return 0;
                }
                depth -= 1;
                if depth == 0 {
                    arg.strip = 1;
                }
            } else if !(t == SPACE || (LETTER..MATCH).contains(&t) || t > CS) {
                return 0;
            }
            arg.len += 1;
            if delim == 0 && depth == 0 {
                break;
            }
        }
        if items != 1 {
            arg.strip = 0;
        }
        args.add(i).write(arg);
    }
    length.write(len);
    1
}

#[cfg(test)]
mod tests {
    use super::*;

    fn words(tokens: &[i32]) -> Vec<Word> {
        tokens.iter().enumerate().map(|(i, &value)| Word {
            value, next: if i+1 == tokens.len() { 0 } else { (i+1) as i32 }
        }).collect()
    }

    #[test]
    fn no_partial_definition_or_bad_links() {
        unsafe {
            let mut p: Plan = core::mem::zeroed();
            for values in [vec![0, 0, MATCH], vec![0, 0, LETTER, END],
                           vec![0, 0, MATCH, LETTER, LETTER, END], vec![MATCH; 15]] {
                let v = words(&values);
                assert_eq!(nv2_compile(super::super::ABI, v.as_ptr(), v.len(), 1, &mut p), 0);
                assert_eq!(p.owner, 0);
            }
            let mut v = words(&[0, 0, END, LETTER]);
            for next in [3, 77, -1] {
                v[3].next = next;
                assert_eq!(nv2_compile(super::super::ABI, v.as_ptr(), v.len(), 1, &mut p), 0);
            }
        }
    }

    #[test]
    fn uninitialized_output_and_exact_capacity() {
        use core::{mem::{align_of, size_of, MaybeUninit}, ptr};
        assert_eq!((size_of::<Batch>(), align_of::<Batch>()), (1264, 4));
        // Keep this type assertion: merely calling through an uninitialized
        // reference would already violate the ABI, even if the test passed.
        let scan: unsafe extern "C" fn(u32, *const Word, usize, i32, &Plan, *mut Batch) -> i32 = nv2_scan;
        unsafe {
            let abi = super::super::ABI;
            let mut p: Plan = core::mem::zeroed();
            let def = words(&[0, 0, MATCH, LETTER, END]);
            assert_eq!(nv2_compile(abi, def.as_ptr(), def.len(), 1, &mut p), 1);
            let mut v = words(&[LETTER+1; 98]);
            let mut storage = MaybeUninit::<Batch>::uninit();
            let out = storage.as_mut_ptr();
            assert_eq!(scan(abi, v.as_ptr(), v.len(), 1, &p, ptr::null_mut()), 0);
            assert_eq!(scan(abi, v.as_ptr(), v.len(), 1, &p, out.cast::<u8>().add(1).cast()), 0);
            v[97].value = LETTER;
            assert_eq!(scan(abi, v.as_ptr(), v.len(), 1, &p, out), 0);
            assert_eq!(ptr::addr_of!((*out).len).read(), 0);
            let mut fresh = MaybeUninit::<Batch>::uninit();
            let out = fresh.as_mut_ptr();
            v[96].value = LETTER;
            assert_eq!(scan(abi, v.as_ptr(), v.len(), 1, &p, out), 1);
            assert_eq!(ptr::addr_of!((*out).len).read(), 96);
            assert_eq!(ptr::addr_of!((*out).args[0].len).read(), 95);
            assert_eq!(ptr::addr_of!((*out).cells[95].index).read(), 96);
            assert_eq!(scan(abi, v.as_ptr(), 96, 1, &p, out), 0);
            assert_eq!(ptr::addr_of!((*out).len).read(), 0);
        }
    }

    #[test]
    fn consume_complete_arguments_or_decline() {
        unsafe {
            let mut p: Plan = core::mem::zeroed();
            let mut b: Batch = core::mem::zeroed();
            let abi = super::super::ABI;
            let d = LETTER + 10;
            let v = words(&[0, 0, END+1, MATCH, d, MATCH, END, CS+1]);
            assert_eq!(nv2_compile(abi, v.as_ptr(), v.len(), 1, &mut p), 1);
            assert_eq!((p.argc, p.body, p.len), (2, 5, 6));
            for bad in [vec![0, RIGHT], vec![0, d, SPACE], vec![0, d, 0xa00001],
                        vec![0, LEFT, d], vec![0, d, LEFT, RIGHT, RIGHT][..3].to_vec(),
                        vec![LETTER; 102]] {
                let w = words(&bad);
                assert_eq!(nv2_scan(abi, w.as_ptr(), w.len(), 1, &p, &mut b), 0);
            }
            let w = words(&[0, LEFT, d, RIGHT, d, SPACE, LEFT, LEFT, RIGHT, RIGHT, LETTER]);
            assert_eq!(nv2_scan(abi, w.as_ptr(), w.len(), 1, &p, &mut b), 1);
            assert_eq!(b.len, 9);
            assert_eq!((b.args[0].len, b.args[0].strip), (3, 1));
            assert_eq!((b.args[1].start, b.args[1].len, b.args[1].strip), (5, 4, 1));
        }
    }
}
