import Lean

namespace Rank

/-- IEEE 754 magnitude bits, with the sign removed. -/
def magnitude (wide : Bool) (x : Nat) : Nat :=
  x % (if wide then 0x8000000000000000 else 0x80000000)

def missing (wide : Bool) (x : Nat) : Bool :=
  decide (magnitude wide x > if wide then 0x7ff0000000000000 else 0x7f800000)

/-- Zero is reserved for NaNs. Both signed zeros have the same positive score. -/
def score (wide : Bool) (x : Nat) : Nat :=
  if missing wide x then 0 else magnitude wide x + 1

def top (wide : Bool) : Nat := if wide then 281474976710656 else 65536

def key (wide : Bool) (x : Nat) : Nat :=
  if missing wide x then 0 else
    let hi := x / top wide % 32768 + 1
    let low := x % 65536
    if wide then
      ((hi * 65536 + x / 4294967296 % 65536) * 65536 + x / 65536 % 65536) * 65536 + low
    else hi * 65536 + low

def Encoding : Prop := ∀ w x,
  key w x = if missing w x then 0 else magnitude w x + top w

theorem encoded : Encoding := by
  intro w x
  unfold key
  split
  · rfl
  · cases w <;> simp only [magnitude, top, Bool.false_eq_true, if_false, if_true] <;> omega

def Precision : Prop := ∀ w a b, key w a ≤ key w b ↔ score w a ≤ score w b

theorem exactOrder : Precision := by
  intro w a b
  rw [encoded w a, encoded w b]
  unfold score
  have h : 0 < top w := by cases w <;> decide
  split <;> split <;> omega

def StableStep : Prop := ∀ (a b x y place : Nat), x < place → y < place →
  (a * place + x ≥ b * place + y ↔ a > b ∨ a = b ∧ x ≥ y)

theorem significantFirst : StableStep := by
  intro a b x y place hx hy
  have bound (c d t : Nat) (hcd : c < d) (h : t < place) : c * place + t < d * place :=
    calc c * place + t < c * place + place := Nat.add_lt_add_left h _
      _ = (c + 1) * place := (Nat.succ_mul c place).symm
      _ ≤ d * place := Nat.mul_le_mul_right place hcd
  rcases Nat.lt_trichotomy a b with ab|ab|ab
  · have := bound a b x ab hx
    omega
  · subst b
    omega
  · have := bound b a y ab hy
    omega

abbrev Cell := Nat × Nat
def precedes (wide : Bool) (a b : Cell) : Bool :=
  decide (key wide a.1 > key wide b.1 ∨ key wide a.1 = key wide b.1 ∧ a.2 ≤ b.2)

def ranked (wide : Bool) (xs : List Nat) := xs.zipIdx.mergeSort (precedes wide)

def Covers : Prop := ∀ w xs, ((ranked w xs).map Prod.snd).Perm (List.range' 0 xs.length)

theorem permutation : Covers := by
  intro w xs
  have h := (List.mergeSort_perm xs.zipIdx (precedes w)).map Prod.snd
  rw [List.zipIdx_map_snd] at h
  exact h

def Sorted : Prop := ∀ w xs,
  (ranked w xs).Pairwise (fun a b =>
    score w a.1 > score w b.1 ∨ score w a.1 = score w b.1 ∧ a.2 ≤ b.2)

theorem sorted : Sorted := by
  intro w xs
  have h := List.pairwise_mergeSort (le := precedes w)
    (by intro a b c; simp only [precedes, decide_eq_true_eq]; omega)
    (by intro a b; simp only [precedes, Bool.or_eq_true, decide_eq_true_eq]; omega) xs.zipIdx
  refine h.imp ?_
  intro a b hab
  simp only [precedes, decide_eq_true_eq] at hab
  have := exactOrder w a.1 b.1
  have := exactOrder w b.1 a.1
  omega

end Rank

open Lean Rank in
elab "auditRank" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``encoded, ``Encoding, [``key, ``magnitude]), (``exactOrder, ``Precision, [``key, ``score]),
    (``significantFirst, ``StableStep, []), (``permutation, ``Covers, [``ranked]),
    (``sorted, ``Sorted, [``ranked, ``precedes, ``key, ``score])]
  for (proof, law, core) in required do
    let some (.thmInfo info) := env.checked.get.find? proof | throwError "missing proof {proof}"
    unless info.type == mkConst law do throwError "expected {proof} to prove {law}"
    let audit := (((CollectAxioms.collect proof).run env).run {}).2
    unless core.all audit.visited.contains do throwError "incomplete dependencies for {proof}"
    for n in audit.visited.toList.filter (fun n => (env.getModuleIdxFor? n).isNone) do
      let some decl := env.checked.get.find? n | throwError "missing declaration {n}"
      if decl.isUnsafe || (Compiler.getImplementedBy? env n).isSome || isExtern env n then
        throwError "non-kernel replacement for {n}"
    unless audit.axioms.all #[``Quot.sound, ``Classical.choice, ``propext].contains do
      throwError "unapproved assumptions for {proof}: {audit.axioms}"
    let names := (proof :: law :: core ++ audit.axioms.toList).map toString
    findings := findings.push (String.intercalate " " names)
  return mkStrLit (String.intercalate "\n" findings.toList)

def main : IO Unit := do
  IO.eprintln auditRank
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let width :: words := line.trim.splitOn " " | throw (IO.userError "rank input")
    if width != "32" && width != "64" then throw (IO.userError "rank width")
    let some bits := words.mapM String.toNat? | throw (IO.userError "rank value")
    let order := Rank.ranked (width == "64") bits
    IO.println ("rank " ++ String.intercalate "," (order.map fun x => toString x.2))
