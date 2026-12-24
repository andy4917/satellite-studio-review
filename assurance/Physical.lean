import Lean

namespace Physical

def decode (raw marker factor offset : Int) : Option Int :=
  if raw = marker then none else some (raw * factor + offset)

def RawDomain : Prop := ∀ raw marker factor offset,
  (decode raw marker factor offset = none ↔ raw = marker) ∧
  (∀ y, decode raw marker factor offset = some y ↔ raw ≠ marker ∧ y = raw * factor + offset)

theorem unpack : RawDomain := by
  intro raw marker factor offset
  by_cases h : raw = marker <;> simp [decode, h, eq_comm]

def limit (days : Nat) : Nat :=
  if days < 2 then 0 else (536870912 - 33554432 - 12 * days) / (16 * days + 41)

def Allocation : Prop := ∀ days cells : Nat, 0 < cells →
  (cells ≤ limit days ↔ 2 ≤ days ∧
   cells * (16 * days + 41) + 12 * days + 33554432 ≤ 536870912)

theorem capacity : Allocation := by
  intro days cells pos
  unfold limit
  split
  · omega
  · rw [Nat.le_div_iff_mul_le (by omega)]
    have : 0 < cells * (16 * days + 41) := Nat.mul_pos pos (by omega)
    omega

def epoch (n ref step : Nat) : Nat :=
  if step = n - 1 then ref else if step < ref then step else step + 1

def ReferenceLast : Prop := ∀ n ref : Nat, ref < n →
  (∀ s, s < n → epoch n ref s < n ∧ (epoch n ref s = ref ↔ s + 1 = n)) ∧
  (∀ a b, a < n → b < n → epoch n ref a = epoch n ref b → a = b) ∧
  (∀ t, t < n → ∃ s, s < n ∧ epoch n ref s = t)

theorem order : ReferenceLast := by
  intro n ref valid
  refine ⟨?_, ?_, ?_⟩
  · intro s h
    unfold epoch
    repeat' split
    all_goals omega
  · intro a b ha hb same
    unfold epoch at same
    repeat' split at same
    all_goals omega
  · intro t ht
    refine ⟨if t = ref then n - 1 else if t < ref then t else t - 1, ?_⟩
    unfold epoch
    repeat' split
    all_goals omega

end Physical

open Lean Physical in
elab "auditPhysical" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``unpack, ``RawDomain, [``decode]),
    (``capacity, ``Allocation, [``limit]),
    (``order, ``ReferenceLast, [``epoch])]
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

open Physical

private def checkDates (n ref : Nat) : IO Unit := do
  for i in [:n] do
    let t := epoch n ref i
    IO.println s!"E {n} {ref} {i} {t} {Int.ofNat ref - Int.ofNat t}"

def main : IO Unit := do
  IO.eprintln auditPhysical
  let values : List Int := [-32768, -3, -1, 0, 1, 2, 32767]
  for raw in values do for marker in values do
    for factor in [-5, -1, 1, 2, 1000] do for offset in values do
      let sample := ((decode raw marker factor offset).map toString).getD "NA"
      IO.println s!"D {raw} {marker} {factor} {offset} {sample}"
  for n in [0, 1, 2, 3, 40, 3652059, 41943040, 2147483647] do
    IO.println s!"B {n} {limit n}"
  for n in [2:13] do for r in [:n] do checkDates n r
  let mut seed := 429810
  for _ in [:32] do
    seed := seed * 48271 % 2147483647
    let n := 256 + seed % 257
    seed := seed * 48271 % 2147483647
    checkDates n (seed % n)
