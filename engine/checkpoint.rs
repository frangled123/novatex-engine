// SPDX-License-Identifier: GPL-2.0-or-later
//! A live stack, never a deserializable cache. A slot is useful only while
//! its suspended engine is alive. The caller owns a single non-shared Ledger.
use std::collections::{BTreeMap, BTreeSet};
use std::slice;

type Bytes = Vec<u8>;

#[derive(Default, Debug)]
struct Inputs {
    context: Bytes,
    main: Bytes,
    others: BTreeMap<Bytes, Bytes>,
}

struct Point {
    generation: u64,
    pos: usize,
    reads: BTreeSet<Bytes>,
}

#[derive(Default)]
pub struct Ledger {
    epoch: u64,
    active: Inputs,
    staged: Option<Inputs>,
    points: Vec<Point>,
    reads: BTreeSet<Bytes>,
}

impl Ledger {
    fn select(&mut self, next: Inputs) -> usize {
        self.epoch += 1;
        let old = &self.active;
        let common = old.main.iter().zip(&next.main).take_while(|(a, b)| a == b).count();
        // Includes the whole ordered lookup scope. A new name can turn a miss
        // into a hit or shadow a positive match, even when the bytes agree.
        if old.context != next.context || old.others.keys().ne(next.others.keys()) {
            self.points.clear();
        } else {
            let valid = self.points.iter().take_while(|p| {
                p.generation == self.epoch - 1 && p.pos <= common &&
                    p.reads.iter().all(|k| old.others.get(k) == next.others.get(k))
            }).count();
            self.points.truncate(valid);
            for p in &mut self.points {
                p.generation = self.epoch;
            }
        }
        self.active = next;
        self.reads.clear();
        self.points.len()
    }

    fn save(&mut self, pos: usize) -> bool {
        if self.epoch == 0 || self.points.len() >= 6 ||
           pos <= self.points.last().map_or(0, |p| p.pos) ||
           pos >= self.active.main.len() || self.active.main[pos-1] != b'\n' ||
           self.staged.is_some() {
            return false;
        }
        if let Some(p) = self.points.last() {
            self.reads.extend(p.reads.iter().cloned());
        }
        self.points.push(Point { generation: self.epoch, pos, reads: std::mem::take(&mut self.reads) });
        true
    }
}

#[no_mangle]
pub extern "C" fn cp_create() -> *mut Ledger {
    Box::into_raw(Box::default())
}

// SAFETY: only the owner may pass this live handle, exactly once to cp_drop.
// Input slices are borrowed for the call only. No output reference crosses
// the ABI. Python passes valid, disjoint immutable byte ranges.
#[no_mangle]
pub unsafe extern "C" fn cp_drop(ptr: *mut Ledger) {
    if !ptr.is_null() {
        drop(Box::from_raw(ptr));
    }
}

#[no_mangle]
pub unsafe extern "C" fn cp_step(ptr: *mut Ledger, op: u32, key: *const u8,
                                 n: usize, val: *const u8, m: usize, pos: usize) -> i64 {
    if ptr.is_null() || key.is_null() || val.is_null() || n > 16 << 20 || m > 16 << 20 {
        return -1;
    }
    let ledger = &mut *ptr;
    let k = slice::from_raw_parts(key, n);
    let v = slice::from_raw_parts(val, m);
    match op {
        0 if ledger.staged.is_none() => {
            ledger.staged = Some(Inputs { context: k.to_vec(), main: v.to_vec(), ..Inputs::default() });
        }
        1 => match ledger.staged.as_mut() {
            Some(s) if !s.others.contains_key(k) => { s.others.insert(k.to_vec(), v.to_vec()); }
            _ => return -1,
        },
        2 => match ledger.staged.take() {
            Some(s) => return ledger.select(s) as i64,
            None => return -1,
        },
        3 if ledger.active.others.contains_key(k) => { ledger.reads.insert(k.to_vec()); }
        4 => return if ledger.save(pos) { ledger.points.len() as i64 } else { -1 },
        5 => return ledger.epoch as i64,
        _ => return -1,
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    fn revision(main: &[u8], extra: u8) -> Inputs {
        Inputs { context: vec![9], main: main.to_vec(),
                 others: [(vec![1], vec![extra])].into() }
    }

    #[test]
    fn changed_prefix_and_negative_lookups_pop_descendants() {
        let mut l = Ledger::default();
        assert_eq!(l.select(revision(b"a\nb\nc", 1)), 0);
        assert!(!l.save(0) && !l.save(1) && !l.save(5));
        assert!(l.save(2) && !l.save(2) && l.save(4));
        assert_eq!(l.select(revision(b"a\nb\nd", 1)), 2);
        assert_eq!(l.select(revision(b"a\ne\nd", 1)), 1);
        let mut new = revision(b"a\ne\nd", 1);
        new.others.insert(vec![2], vec![]);
        assert_eq!(l.select(new), 0);
    }

    #[test]
    fn actual_read_not_whole_job_decides_where_to_resume() {
        let mut l = Ledger::default();
        l.select(revision(b"a\nb\nc", 1));
        assert!(l.save(2));
        l.reads.insert(vec![1]);
        assert!(l.save(4));
        assert_eq!(l.select(revision(b"a\nb\nc", 2)), 1);
        let mut other = revision(b"a\nb\nc", 2);
        other.context[0] += 1;
        assert_eq!(l.select(other), 0);
        assert_eq!(l.epoch, 3);
    }
}
