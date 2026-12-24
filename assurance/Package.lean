import Lean

namespace ProjectPackage

inductive Status | accepted | running | successful | failed | dismissed
inductive Handling | busy | omit | keep

def classify (s : Status) (download includeSources : Bool) : Handling :=
  match s with
  | .accepted | .running => .busy
  | .successful => if download && !includeSources then .omit else .keep
  | .failed | .dismissed => .keep

def Selection := ∀ s d i,
  (classify s d i = .busy ↔ s = .accepted ∨ s = .running) ∧
  (classify s d i = .omit ↔ s = .successful ∧ d = true ∧ i = false) ∧
  (classify s d i = .keep ↔
    s = .failed ∨ s = .dismissed ∨ s = .successful ∧ (d = false ∨ i = true))

theorem selected : Selection := by
  intro s d i
  cases s <;> cases d <;> cases i <;> simp [classify]

def remaining (budget read : Int) : Option Int :=
  if 0 ≤ read ∧ read ≤ budget then some (budget - read) else none

def ByteBudget := (∀ n r x, remaining n r = some x ↔ 0 ≤ r ∧ 0 ≤ x ∧ x + r = n) ∧
  (∀ n r, remaining n r = none ↔ r < 0 ∨ n < r)

theorem conserved : ByteBudget := by
  constructor
  · intro n r x
    unfold remaining
    split <;> simp <;> omega
  · intro n r
    unfold remaining
    split <;> simp <;> omega

inductive Outcome | published | cancelled | stale | occupied
structure Result where
  outcome : Outcome
  target : Option Nat
  staged : Bool

def publish (original : Option Nat) (incoming : Nat) (changed cancelled : Bool) : Result :=
  if cancelled then ⟨.cancelled,original,true⟩
  else if changed then ⟨.stale,original,true⟩
  else if original.isSome then ⟨.occupied,original,true⟩
  else ⟨.published,some incoming,false⟩

def Commit := ∀ t payload changed cancelled, let r := publish t payload changed cancelled
  (r.outcome = .published ↔ t = none ∧ changed = false ∧ cancelled = false) ∧
  (r.outcome = .published → r.target = some payload ∧ r.staged = false) ∧
  (r.outcome ≠ .published → r.target = t ∧ r.staged = true)

theorem atomic : Commit := by
  intro t p changed cancelled
  cases t <;> cases changed <;> cases cancelled <;> simp [publish]

def Reject := ∀ t p changed cancelled, let r := publish t p changed cancelled
  (r.outcome = .cancelled ↔ cancelled = true) ∧
  (r.outcome = .stale ↔ cancelled = false ∧ changed = true) ∧
  (r.outcome = .occupied ↔ cancelled = false ∧ changed = false ∧ t ≠ none)

theorem rejected : Reject := by
  intro t p changed cancelled
  cases t <;> cases changed <;> cases cancelled <;> simp [publish]

def replay (t : Option Nat) (actions : List (Nat × Bool × Bool)) : Option Nat :=
  match actions with
  | [] => t
  | (v,x,c) :: more => replay (publish t v x c).target more

def Preserve := ∀ t actions, replay (some t) actions = some t

theorem noOverwrite : Preserve := by
  intro t actions
  induction actions with
  | nil => rfl
  | cons a rest ih =>
    obtain ⟨v,x,c⟩ := a
    cases x <;> cases c <;> exact ih

def Retry := ∀ discarded payload rest,
  replay none ((discarded,false,true) :: (payload,false,false) :: rest) = some payload

theorem canRetry : Retry := by
  intro discarded payload rest
  exact noOverwrite payload rest

end ProjectPackage

open Lean ProjectPackage in
elab "assertProjectPackage" : term => do
  let env ← getEnv
  let required := [
    (``selected, ``Selection, [``classify]),
    (``conserved, ``ByteBudget, [``remaining]),
    (``atomic, ``Commit, [``publish]),
    (``rejected, ``Reject, [``publish]),
    (``noOverwrite, ``Preserve, [``replay, ``publish]),
    (``canRetry, ``Retry, [``replay, ``publish])]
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

open ProjectPackage

private def handle : Handling → Nat
  | .busy => 0 | .omit => 1 | .keep => 2

private def answer : Outcome → Nat
  | .published => 0 | .cancelled => 1 | .stale => 2 | .occupied => 3

private def trace (start : Option Nat) (actions : List Nat) : IO Unit := do
  let mut target := start
  let mut count := 0
  for a in actions do
    count := count + 1
    let r := publish target count (a.testBit 0) (a.testBit 1)
    IO.println s!"{a} {answer r.outcome} {r.target.getD 0} {r.staged.toNat}"
    target := r.target

def main : IO Unit := do
  IO.eprintln assertProjectPackage
  for s in [Status.accepted,.running,.successful,.failed,.dismissed] do
    for d in [false,true] do for i in [false,true] do IO.println (handle (classify s d i))
  let budgets : List Int := [-1,0,1,5,131072,2147483647,4294967296,9223372036854775807]
  let sizes : List Int := [-2147483648,-1,0,1,3,5,131071,131072,131073,2147483647]
  for n in budgets do for r in sizes do
    IO.println s!"{n} {r} {(remaining n r).getD (-1)}"
  for _ in [:2] do for previous in [none, some 91, some 92] do
    for a in [:4] do for b in [:4] do for c in [:4] do trace previous [a,b,c]
  let mut seed := 73433
  for _ in [:8] do
    let mut actions := []
    for _ in [:128] do
      seed := seed * 48271 % 2147483647
      actions := (seed % 4) :: actions
    trace none actions.reverse
