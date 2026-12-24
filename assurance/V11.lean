import Lean

namespace V11Model

inductive Module where | Insar | Nisar | Moran | Unsupported deriving Repr, DecidableEq
inductive Scope where | Project | External | Invalid deriving Repr, DecidableEq
inductive State where
  | Ready | ExternalSelectionRequired | Missing | BlockedPath | Unavailable | InvalidEntry
  | UnsupportedModule | UnsupportedFormat | NotTimeSeries | LinkedStorage | InvalidSeries | NoSamples
  deriving Repr, DecidableEq, Inhabited

def refusal (m : Module) (s : Scope) (supported selected : Bool) : Option State :=
  if m == .Unsupported then some .UnsupportedModule else
  if s == .Invalid then some .InvalidEntry else
  if !supported then some .UnsupportedFormat else
  if s == .External && !selected then some .ExternalSelectionRequired else none

def AccessLaw : Prop := ∀ m s supported selected,
  (refusal m s supported selected = none ↔
    m ≠ .Unsupported ∧ supported ∧ (s = .Project ∨ (s = .External ∧ selected))) ∧
  (refusal m s supported selected = some .ExternalSelectionRequired ↔
    m ≠ .Unsupported ∧ supported ∧ s = .External ∧ ¬selected)

theorem access : AccessLaw := by
  intro m s supported selected
  cases m <;> cases s <;> cases supported <;> cases selected <;> decide

def accept (state : State) (current unique : Bool) : Bool :=
  state == .Ready && current && unique

def SelectionLaw : Prop := ∀ state current unique, accept state current unique ↔
  state = .Ready ∧ current ∧ unique

theorem selection : SelectionLaw := by
  intro state current unique
  cases state <;> cases current <;> cases unique <;> decide

structure Entry where
  state : State
  current : Bool
  unique : Bool

def eligible (records : List Entry) : Bool :=
  !records.isEmpty && records.all fun e => accept e.state e.current e.unique

def BatchLaw : Prop := ∀ records, eligible records ↔
  records ≠ [] ∧ ∀ e ∈ records, e.state = .Ready ∧ e.current ∧ e.unique

theorem batch : BatchLaw := by
  intro records
  have nonempty : (!records.isEmpty) = true ↔ records ≠ [] := by cases records <;> simp
  have checked : ∀ e : Entry, accept e.state e.current e.unique ↔
      e.state = .Ready ∧ e.current ∧ e.unique := fun e => selection e.state e.current e.unique
  simp only [eligible, Bool.and_eq_true, nonempty, List.all_eq_true, checked]

end V11Model

open Lean V11Model in
elab "checkV11" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``access, ``AccessLaw, [``refusal]),
    (``selection, ``SelectionLaw, [``accept]),
    (``batch, ``BatchLaw, [``eligible, ``selection, ``accept])]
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

open V11Model

private def tag [Repr α] (v : α) := ((reprStr v).splitOn ".").getLast!
private def digit (v : Bool) := if v then "1" else "0"
private def line (fields : List String) := IO.println (String.intercalate "\t" fields)

def main : IO Unit := do
  IO.eprintln checkV11
  let bits := [false,true]
  for m in [V11Model.Module.Insar, .Nisar, .Moran, .Unsupported] do
    for s in [Scope.Project, .External, .Invalid] do
      for f in bits do for p in bits do
        line ["access", tag m, tag s, digit f, digit p, ((refusal m s f p).map tag).getD "inspect"]
  let states := #[State.Ready, .ExternalSelectionRequired, .Missing, .BlockedPath, .Unavailable, .InvalidEntry,
    .UnsupportedModule, .UnsupportedFormat, .NotTimeSeries, .LinkedStorage, .InvalidSeries, .NoSamples]
  for s in states do for c in bits do for u in bits do
    line ["selection", tag s, digit c, digit u, digit (accept s c u)]
  let mut seed : Nat := 112211
  let mut records : List Entry := []
  line ["batch", digit (eligible records)]
  for _ in [:4096] do
    seed := seed * 48271 % 2147483647
    if seed % 8 == 0 then records := []
    let state := if seed % 5 == 0 then states[(seed / 5) % states.size]! else State.Ready
    let e : Entry := ⟨state, seed % 7 != 0, seed % 11 != 0⟩
    records := e :: records
    line ["batch", tag state, digit e.current, digit e.unique, toString records.length, digit (eligible records)]
