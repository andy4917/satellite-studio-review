import Lean

namespace RegionEvidenceModel

def adjacent (queen : Bool) (dy dx own other : Int) : Bool :=
  decide (0 < own ∧ own = other ∧ -1 ≤ dy ∧ dy ≤ 1 ∧ -1 ≤ dx ∧ dx ≤ 1 ∧
    (dy ≠ 0 ∨ dx ≠ 0) ∧ (queen = true ∨ dy = 0 ∨ dx = 0))

def Geometry : Prop := ∀ q y x a b,
  adjacent q y x a b = true ↔
    0 < a ∧ a = b ∧ (y.natAbs + x.natAbs = 1 ∨
      (q = true ∧ y.natAbs = 1 ∧ x.natAbs = 1))

theorem neighbourhood : Geometry := by
  intro q y x a b
  simp only [adjacent, decide_eq_true_eq]
  cases q <;> simp <;> omega

def Symmetric : Prop := ∀ q y x a b, adjacent q y x a b = adjacent q (-y) (-x) b a

theorem symmetry : Symmetric := by
  intro q y x a b
  apply Bool.eq_iff_iff.mpr
  rw [neighbourhood q y x a b, neighbourhood q (-y) (-x) b a]
  cases q <;> simp <;> omega

inductive Cause where
  | included | mask | coherence | missing | disconnected | incomplete
  deriving Repr, DecidableEq

def reason (network exclusion : Nat) (gap : Bool) : Cause :=
  if exclusion = 1 then .mask
  else if exclusion = 2 then .coherence
  else if network = 2 then .missing
  else if network = 3 then .disconnected
  else if gap then .incomplete else .included

def Eligibility : Prop := ∀ n e g, n < 5 → e < 3 →
  (reason n e g = .included ↔ e = 0 ∧ n ≠ 2 ∧ n ≠ 3 ∧ g = false) ∧
  (reason n e g = .mask ↔ e = 1) ∧ (reason n e g = .coherence ↔ e = 2) ∧
  (reason n e g = .missing ↔ e = 0 ∧ n = 2) ∧
  (reason n e g = .disconnected ↔ e = 0 ∧ n = 3) ∧
  (reason n e g = .incomplete ↔ e = 0 ∧ n ≠ 2 ∧ n ≠ 3 ∧ g = true)

theorem support : Eligibility := by
  intro n e g hn he
  have h : e = 0 ∨ e = 1 ∨ e = 2 := by omega
  rcases h with rfl | rfl | rfl <;> cases g <;> simp [reason] <;>
    (by_cases h2 : n = 2 <;> by_cases h3 : n = 3 <;> simp [h2,h3] <;> omega)

end RegionEvidenceModel

open Lean RegionEvidenceModel in
elab "auditRegion" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``neighbourhood, ``Geometry, [``adjacent]),
    (``symmetry, ``Symmetric, [``adjacent]),
    (``support, ``Eligibility, [``reason])]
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
    findings := findings.push s!"{proof} proves {law} using {core} with axioms {audit.axioms}"
  return mkStrLit (String.intercalate "\n" findings.toList)

open RegionEvidenceModel

private def edge (q : Bool) (dy dx own other : Int) : IO Unit := do
  let linked := adjacent q dy dx own other
  IO.println s!"N {q} {dy} {dx} {own} {other} {linked}"

def main : IO Unit := do
  IO.eprintln auditRegion
  let ends : List Int := [-2147483648,-2,-1,0,1,2,2147483647]
  for q in [false,true] do
    for y in ends do for x in ends do
      for a in ends do for b in ends do edge q y x a b
  for n in [:5] do for e in [:3] do for g in [false,true] do
    IO.println s!"S {n} {e} {g} {((reprStr (reason n e g)).splitOn ".").getLast!}"
  let mut seed := 4917
  for _ in [:2048] do
    seed := seed * 48271 % 2147483647
    let b := seed
    seed := seed * 48271 % 2147483647
    edge (seed.testBit 0) (Int.ofNat (seed % 7) - 3) (Int.ofNat (seed % 5) - 2)
      b (if seed.testBit 5 then b else seed)
