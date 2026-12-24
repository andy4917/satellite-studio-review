import Lean

namespace ScienceModel

inductive Quality where
  | Missing | Outside | Retrieval | Surface | Unknown | Recommended
  deriving Repr, DecidableEq

def classify (inside valid : Bool) (retrieval : Option Bool) (surface : Bool) : Quality :=
  if !inside then .Outside else if !valid then .Missing else
  if retrieval == some false then .Retrieval else if !surface then .Surface else
  if retrieval == none then .Unknown else .Recommended

def available (q : Quality) (filter : Bool) : Bool :=
  match q with
  | .Outside | .Missing => false
  | .Recommended => true
  | _ => !filter

def QualityPolicy : Prop :=
  ∀ inside valid retrieval surface filter, let q := classify inside valid retrieval surface
  (available q filter ↔ inside ∧ valid ∧ (filter → retrieval = some true ∧ surface)) ∧
  (q = .Outside ↔ ¬inside) ∧ (q = .Missing ↔ inside ∧ ¬valid) ∧
  (q = .Retrieval ↔ inside ∧ valid ∧ retrieval = some false) ∧
  (q = .Surface ↔ inside ∧ valid ∧ retrieval ≠ some false ∧ ¬surface) ∧
  (q = .Unknown ↔ inside ∧ valid ∧ retrieval = none ∧ surface)

theorem policy : QualityPolicy := by
  intro inside valid retrieval surface filter
  cases retrieval with
  | none => cases inside <;> cases valid <;> cases surface <;> cases filter <;> decide
  | some r => cases inside <;> cases valid <;> cases surface <;> cases filter <;> cases r <;> decide

inductive State where
  | Accepted | Running | Successful | Failed | Dismissed
  deriving Repr, DecidableEq

inductive Decision where | Unavailable | Mismatch | Ready deriving Repr, DecidableEq

def checkpoint (state : State) (processor loaded same : Bool) : Decision :=
  if state == .Successful && processor && loaded then (if same then .Ready else .Mismatch)
  else .Unavailable

def Continuation : Prop := ∀ state processor loaded same,
  let decision := checkpoint state processor loaded same
  (decision = .Ready ↔ state = .Successful ∧ processor ∧ loaded ∧ same) ∧
  (decision = .Mismatch ↔ state = .Successful ∧ processor ∧ loaded ∧ ¬same) ∧
  (decision = .Unavailable ↔ state ≠ .Successful ∨ ¬processor ∨ ¬loaded)

theorem resume : Continuation := by
  intro state processor loaded same
  cases state <;> cases processor <;> cases loaded <;> cases same <;> decide

def rebase (index offset length : Int) : Option Int :=
  if 0 ≤ offset ∧ offset ≤ index ∧ index - offset < length then some (index - offset) else none

def ExactCoordinates : Prop :=
  (∀ i o n j, rebase i o n = some j ↔ 0 ≤ o ∧ 0 ≤ j ∧ j < n ∧ i = o + j) ∧
  (∀ i o n j, rebase i o n = some j → n ≤ 2147483647 → j < 2147483647)

theorem coordinates : ExactCoordinates := by
  constructor
  · intro i o n j
    unfold rebase
    split <;> simp <;> omega
  · intro i o n j h hn
    unfold rebase at h
    split at h <;> simp at h <;> omega

end ScienceModel

open Lean ScienceModel in
elab "checkScience" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``policy, ``QualityPolicy, [``classify, ``available]),
    (``resume, ``Continuation, [``checkpoint]),
    (``coordinates, ``ExactCoordinates, [``rebase])]
  for (proof, law, core) in required do
    let some (.thmInfo info) := env.checked.get.find? proof | throwError "missing proof {proof}"
    unless info.type == mkConst law do throwError "wrong specification for {proof}"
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

open ScienceModel
private def tag [Repr α] (v : α) := ((reprStr v).splitOn ".").getLast!
private def digit (v : Bool) := if v then "1" else "0"
private def text (n : Option Int) := (n.map toString).getD "NA"
private def line (fields : List String) := IO.println (String.intercalate "\t" fields)

def main : IO Unit := do
  IO.eprintln checkScience
  let bits := [false, true]
  for a in bits do for b in bits do
    for c in [none, some false, some true] do for d in bits do for e in bits do
      let q := classify a b c d
      line ["quality", digit a, digit b, (c.map digit).getD "NA", digit d, digit e, tag q, digit (available q e)]
  for state in [State.Accepted, .Running, .Successful, .Failed, .Dismissed] do
    for p in bits do for l in bits do for s in bits do
      line ["checkpoint", tag state, digit p, digit l, digit s, tag (checkpoint state p l s)]
  let edges : List Int := [-2147483648, -1, 0, 1, 2, 3, 254, 255, 256, 257, 2147483646, 2147483647]
  for i in edges do for o in edges do for n in edges do
    line ["location", toString i, toString o, toString n, text (rebase i o n)]
  let mut seed : Nat := 1225
  for _ in [:4096] do
    seed := (seed * 48271) % 2147483647
    let i := Int.ofNat seed
    seed := (seed * 48271) % 2147483647
    let o := Int.ofNat seed
    seed := (seed * 48271) % 2147483647
    let n := Int.ofNat seed
    line ["location", toString i, toString o, toString n, text (rebase i o n)]
