import Lean

namespace History

structure View where
  dataset : Nat
  plan : Nat
  point : Option Nat
  depth : Nat

inductive Action where
  | pick (point : Option Nat)
  | reopen (dataset plan : Nat) (point : Option Nat)

structure Result where
  view : View
  persist : Bool
  reload : Bool
  request : Option Nat

def step (v : View) : Action → Result
  | .pick p =>
    if p.isSome && p == v.point then ⟨v, false, false, none⟩
    else ⟨{ v with point := p }, true, false, p⟩
  | .reopen d plan p =>
    ⟨⟨d, plan, p, if d = v.dataset then v.depth + 1 else 0⟩, true, d != v.dataset, p⟩

def Restore : Prop := ∀ v d plan p,
  let t := step v (.reopen d plan p)
  t.view.dataset = d ∧ t.view.plan = plan ∧ t.view.point = p ∧ t.persist = true

theorem restores : Restore := by
  intro v d plan p
  exact ⟨rfl, rfl, rfl, rfl⟩

def Request : Prop := ∀ v d plan p, (step v (.reopen d plan p)).request = p

theorem requests : Request := by
  intro v d plan p
  rfl

def Reset : Prop := ∀ v d plan p,
  let t := step v (.reopen d plan p)
  (t.reload = true ↔ d ≠ v.dataset) ∧
  (d = v.dataset → t.view.depth = v.depth + 1) ∧ (d ≠ v.dataset → t.view.depth = 0)

theorem resets : Reset := by
  intro v d plan p
  by_cases h : d = v.dataset <;> simp [step, h]

def Independent : Prop := ∀ v a d plan p,
  let t := step (step v a).view (.reopen d plan p)
  t.view.point = p ∧ t.view.plan = plan ∧ t.request = p

theorem lastWins : Independent := by
  intro v a d plan p
  exact ⟨rfl, rfl, rfl⟩

def Selection : Prop := ∀ v p,
  let t := step v (.pick p)
  t.view.point = p ∧ t.view.dataset = v.dataset ∧ t.view.plan = v.plan ∧ t.reload = false

theorem selects : Selection := by
  intro v p
  simp only [step]
  split
  · next h => exact ⟨(eq_of_beq (Bool.and_eq_true_iff.mp h).2).symm, rfl, rfl, rfl⟩
  · exact ⟨rfl, rfl, rfl, rfl⟩

end History

open Lean History in
elab "auditHistory" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``restores, ``Restore, [``step]), (``requests, ``Request, [``step]),
    (``resets, ``Reset, [``step]), (``lastWins, ``Independent, [``step]),
    (``selects, ``Selection, [``step])]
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

private def cell (n : Nat) := if n = 0 then none else some (n - 1)

def main : IO Unit := do
  IO.eprintln auditHistory
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let mut v : History.View := ⟨0, 0, cell 3, 0⟩
    for event in line.trim.splitOn " " do
      let some args := (event.splitOn ",").mapM String.toNat? | throw (IO.userError "HISTORY_INPUT")
      let op ← match args with
        | [p] => pure (History.Action.pick (cell p))
        | [d, plan, p] => pure (History.Action.reopen d plan (cell p))
        | _ => throw (IO.userError "HISTORY_EVENT")
      let t := History.step v op
      v := t.view
      let row := [v.dataset, v.plan, v.point.elim 0 Nat.succ, v.depth,
        t.persist.toNat, t.reload.toNat, t.request.elim 0 Nat.succ]
      IO.println (String.intercalate "," (row.map toString))
