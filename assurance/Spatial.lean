import Lean

namespace Spatial

def encloses (valid centre sides corners repair : Bool) :=
  valid && !centre && sides && (corners || repair)

def Enclosure := ∀ valid centre sides corners repair : Bool,
  encloses valid centre sides corners repair = true ↔
    valid = true ∧ centre = false ∧ sides = true ∧ (corners = true ∨ repair = true)

theorem enclosure : Enclosure := by
  intro v c s k r
  simp [encloses, and_assoc]

def assign (closed : Bool) (old next : Nat) : Nat × Nat :=
  if closed then (if old = 0 then (next, next+1) else (old,next)) else (0,next)

def Identity := ∀ c : Bool, ∀ old next : Nat, old < next →
  let (id, following) := assign c old next
  id < following ∧ next ≤ following ∧ following ≤ next + 1 ∧
  (id > 0 ↔ c = true) ∧ (id = next ↔ c = true ∧ old = 0) ∧
  (c = true → old ≠ 0 → id = old)

theorem identity : Identity := by
  intro c old next bound
  cases c <;> by_cases h : old = 0 <;> simp [assign,h] <;> omega

def rankTwice (ahead count : Nat) := 2 * ahead + count + 1

def RelativeRank := ∀ ahead ties total : Nat, 0 < ties → ahead + ties ≤ total →
  let value := rankTwice ahead ties
  2 ≤ value ∧ value ≤ 2*total ∧ value = (ahead+1) + (ahead+ties) ∧
  (value = 2*total ↔ ties = 1 ∧ ahead+1 = total)

theorem tiedRank : RelativeRank := by
  intro a t n positive valid
  dsimp [rankTwice]
  omega

def squared (square : Bool) (x y : Nat) := if square then max (x*x) (y*y) else x*x+y*y
def band (square : Bool) (x y inner outer : Nat) :=
  let d := squared square x y
  decide (inner*inner < d ∧ d ≤ outer*outer)

def Neighbour := ∀ square : Bool, ∀ x y inner outer : Nat,
  (band square x y inner outer = band square y x inner outer) ∧
  (band square 0 0 inner outer = false) ∧
  (band square x y inner outer = true ↔
     inner*inner < squared square x y ∧ squared square x y ≤ outer*outer)

theorem neighbours : Neighbour := by
  intro square x y i r
  cases square <;> simp [band, squared, Nat.max_comm, Nat.add_comm]

def hit (threshold : Int) (v : Option Int) := v.any (fun x => decide (x < threshold))

def first (t : Int) : List (Option Int) → Option Nat
  | [] => none
  | v::rest => if hit t v then some 0 else (first t rest).map Nat.succ

def Crossing := ∀ t xs n, first t xs = some n →
  hit t (xs[n]?.join) = true ∧ ∀ i, i < n → hit t (xs[i]?.join) = false

theorem earliest : Crossing := by
  intro t xs
  induction xs with
  | nil => simp [first]
  | cons v rest ih =>
    intro n found
    cases h : hit t v with
    | true =>
      simp [first, h] at found
      subst n
      simp [h]
    | false =>
      simp [first, h] at found
      obtain ⟨j, previous, rfl⟩ := found
      have proof := ih j previous
      constructor
      · simpa using proof.left
      · intro i lower
        cases i with
        | zero => simpa using h
        | succ q => simpa using proof.right q (by omega)

def NoneBelow := ∀ t xs, first t xs = none ↔ ∀ x ∈ xs, hit t x = false

theorem absent : NoneBelow := by
  intro t xs
  induction xs with
  | nil => simp [first]
  | cons x ys ih =>
    cases h : hit t x <;> simp [first,h,ih]

end Spatial

open Lean Spatial in
elab "assertSpatial" : term => do
  let env ← getEnv
  let required := [
    (``enclosure, ``Enclosure, [``encloses]),
    (``identity, ``Identity, [``assign]),
    (``tiedRank, ``RelativeRank, [``rankTwice]),
    (``neighbours, ``Neighbour, [``band, ``squared]),
    (``earliest, ``Crossing, [``first, ``hit]),
    (``absent, ``NoneBelow, [``first, ``hit])]
  let mut findings := #[]
  for (proof, law, core) in required do
    let some (.thmInfo info) := env.checked.get.find? proof | throwError "missing {proof}"
    unless info.type == mkConst law do throwError "{proof} must prove {law}"
    let audit := (((CollectAxioms.collect proof).run env).run {}).2
    unless core.all audit.visited.contains do throwError "missing dependency of {proof}"
    for n in audit.visited.toList.filter (fun n => (env.getModuleIdxFor? n).isNone) do
      let some decl := env.checked.get.find? n | throwError "missing declaration {n}"
      if decl.isUnsafe || (Compiler.getImplementedBy? env n).isSome || isExtern env n then
        throwError "non-kernel replacement for {n}"
    unless audit.axioms.all #[``Quot.sound, ``Classical.choice, ``propext].contains do
      throwError "unexpected axioms {audit.axioms}"
    findings := findings.push s!"{proof} {law} {core} {audit.axioms}"
  return mkStrLit (String.intercalate "\n" findings.toList)

open Spatial

private def out (fields : List Nat) := IO.println (String.intercalate " " (fields.map toString))

private def region (mask : Nat) (valid repair : Bool) (old next : Nat) : IO (Nat × Nat) := do
  let sides := [1,3,5,7].all (fun i => mask.testBit i)
  let corners := [0,2,6,8].filter (fun i => !mask.testBit i)
  let closed := encloses valid (mask.testBit 4) sides corners.isEmpty repair
  let (id,following) := assign closed old next
  out [mask, id, following, if closed && repair then corners.length else 0]
  return (id,following)

private def trace (actions : List Nat) : IO Unit := do
  let mut mask := 495
  let mut id := 1
  let mut next := 2
  for action in actions do
    let i := [0,1,4][action / 2]!
    let paint := action % 2 == 1
    if mask.testBit i != paint then
      mask := if paint then mask + 2^i else mask - 2^i
    let pair ← region mask true false id next
    id := pair.1
    next := pair.2

private def asNumber (digit : Nat) : Option Int :=
  if digit == 4 then none else some (Int.ofNat digit - 2)

private def ordinal (xs : List Nat) (ascending : Bool) (v : Nat) : Nat :=
  if v == 4 then 0 else
  let ahead := xs.countP (fun z => if ascending then z < v else v < z)
  rankTwice ahead (xs.count v)

def main : IO Unit := do
  IO.eprintln assertSpatial
  for mask in [:512] do for valid in [false,true] do for repair in [false,true] do
    discard <| region mask valid repair 0 1
  for i in [:6] do for j in [:6] do for k in [:6] do trace [i,j,k]
  let mut seed := 84321
  for _ in [:16] do
    let mut sequence := []
    for _ in [:256] do
      seed := seed * 48271 % 2147483647
      sequence := (seed % 6) :: sequence
    trace sequence.reverse
  for code in [:625] do
    let digits := [code%5, (code/5)%5, (code/25)%5, code/125]
    let good := digits.filter (· != 4)
    for ascending in [false,true] do
      out (code :: good.length :: digits.map (ordinal good ascending))
    out [code, (first 0 (digits.map asNumber)).getD 4]
  for square in [false,true] do for x in [:6] do for y in [:6] do
    for inner in [:5] do for outer in [1:7] do
      out [if square then 1 else 0, x, y, inner, outer, if band square x y inner outer then 1 else 0]
