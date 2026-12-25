import Lean

namespace WorkspaceIndex

inductive Scope where
  | projects | jobs | both

structure Rows where
  project : Nat
  job : Nat

def refresh (old fresh : Rows) : Scope → Rows
  | .projects => ⟨fresh.project, old.job⟩
  | .jobs => ⟨old.project, fresh.job⟩
  | .both => fresh

def publish (old fresh : Rows) (scope : Scope) (abort : Bool) :=
  if abort then old else refresh old fresh scope

def hit (old fresh : Nat) := old != 0 && old == fresh

def useIndex (large writing : Bool) := large && !writing

def history (projects jobs : Nat) (counts : List Nat) : Bool × Nat :=
  if counts.length ≥ projects then (false, 0)
  else
    let left := counts.foldl (· - ·) jobs
    (left != 0, jobs - left)

theorem remaining (counts : List Nat) (jobs : Nat) :
    counts.foldl (· - ·) jobs = jobs - counts.sum := by
  induction counts generalizing jobs with
  | nil => simp
  | cons n tail ih => simp [ih, Nat.sub_sub]

def BoundedHistory : Prop := ∀ projects jobs counts,
  ((history projects jobs counts).1 = true ↔ counts.length < projects ∧ counts.sum < jobs) ∧
  (history projects jobs counts).2 = (if counts.length ≥ projects then 0 else min jobs counts.sum)

theorem bounded : BoundedHistory := by
  intro projects jobs counts
  by_cases h : counts.length ≥ projects
  · simp [history, h, Nat.not_lt.mpr h]
  · simp [history, h, remaining, Nat.lt_of_not_ge h]
    omega

def Ordered : Prop := ∀ large writing, useIndex large writing = true ↔ large = true ∧ writing = false
theorem noInversion : Ordered := by
  intro large writing
  cases large <;> cases writing <;> decide

def NoCommit : Prop := ∀ old fresh scope, publish old fresh scope true = old
theorem rollback : NoCommit := by intro old fresh scope; rfl

def KeepJobs : Prop := ∀ old fresh, (publish old fresh .projects false).job = old.job
theorem projectOnly : KeepJobs := by intro old fresh; rfl

def KeepProjects : Prop := ∀ old fresh, (publish old fresh .jobs false).project = old.project
theorem jobOnly : KeepProjects := by intro old fresh; rfl

def FullScan : Prop := ∀ old fresh, publish old fresh .both false = fresh
theorem exact : FullScan := by intro old fresh; rfl

def Current : Prop := ∀ old fresh, hit old fresh = true ↔ fresh ≠ 0 ∧ old = fresh
theorem reuse : Current := by
  intro old fresh
  simp [hit]
  omega

def Idempotent : Prop := ∀ old fresh scope,
  refresh (refresh old fresh scope) fresh scope = refresh old fresh scope
theorem repeatScan : Idempotent := by
  intro old fresh scope
  cases scope <;> rfl

def finishRead (seen visible opening stopped : Bool) : Bool × Bool × Bool :=
  if stopped then (false, false, seen)
  else if visible && opening then (true, true, true)
  else (true, false, seen)

def VisitPolicy : Prop := ∀ seen visible opening stopped,
  let r := finishRead seen visible opening stopped
  r.1 = !stopped ∧ r.2.1 = (!stopped && opening && visible) ∧ r.2.2 = (seen || r.2.1)

theorem recordCompletedOpen : VisitPolicy := by
  intro seen visible opening stopped
  cases seen <;> cases visible <;> cases opening <;> cases stopped <;> exact ⟨rfl, rfl, rfl⟩

end WorkspaceIndex

open Lean WorkspaceIndex in
elab "auditWorkspaceIndex" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``bounded, ``BoundedHistory, [``history, ``remaining]),
    (``noInversion, ``Ordered, [``useIndex]),
    (``rollback, ``NoCommit, [``publish]),
    (``projectOnly, ``KeepJobs, [``publish, ``refresh]),
    (``jobOnly, ``KeepProjects, [``publish, ``refresh]),
    (``exact, ``FullScan, [``publish, ``refresh]),
    (``reuse, ``Current, [``hit]),
    (``repeatScan, ``Idempotent, [``refresh]),
    (``recordCompletedOpen, ``VisitPolicy, [``finishRead])]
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

open WorkspaceIndex

private def historyCases : IO Unit := do
  let check := fun counts => do
    let (small, visited) := history 64 256 counts
    IO.println s!"H {counts.length} {counts.sum} {small.toNat} {visited}"
  let sizes := [0,1,127,128,255,256,257]
  check []
  for a in sizes do
    check [a]
    for b in sizes do
      check [a,b]
      for c in sizes do check [a,b,c]
  for n in [63,64,65] do
    check (List.replicate n 0)
    check (List.replicate n 1)
  let mut seed := 4917
  for _ in [:512] do
    seed := seed * 48271 % 2147483647
    let mut counts := []
    for _ in [:seed % 70] do
      seed := seed * 48271 % 2147483647
      counts := (if seed % 41 == 0 then 257 else seed % 9) :: counts
    check counts.reverse

private def play (actions : List Nat) : IO Unit := do
  let mut state : Rows := ⟨0, 0⟩
  for key in actions do
    let scope := if key < 3 then Scope.projects else if key < 6 then Scope.jobs else Scope.both
    let pair : Rows := match key with
      | 1 => ⟨1, 0⟩
      | 2 => ⟨2, 0⟩
      | 4 => ⟨0, 1⟩
      | 5 => ⟨0, 2⟩
      | 6 => ⟨1, 2⟩
      | 8 => ⟨2, 1⟩
      | _ => ⟨0, 0⟩
    let reused := (hit state.project pair.project).toNat + (hit state.job pair.job).toNat
    let loaded := (pair.project != 0).toNat + (pair.job != 0).toNat - reused
    state := publish state pair scope (key == 8)
    IO.println s!"{key} {state.project} {state.job} {reused} {loaded}"

private def visitCases (visible : Bool) : IO Unit := do
  let check := fun (actions : List Nat) => do
    let mut seen := false
    for a in actions do
      let (ok, wrote, next) := finishRead seen visible (a % 2 == 1) (a ≥ 2)
      IO.println s!"V {a} {ok.toNat} {wrote.toNat} {next.toNat}"
      seen := next
  for a in [:4] do
    check [a]
    for b in [:4] do
      check [a,b]
      for c in [:4] do check [a,b,c]
  let mut seed := 4917
  for _ in [:2] do
    let mut trace := []
    for _ in [:128] do
      seed := seed * 48271 % 2147483647
      trace := (seed / 4096 % 4) :: trace
    check trace.reverse

def main : IO Unit := do
  IO.eprintln auditWorkspaceIndex
  historyCases
  for large in [false, true] do
    for writing in [false, true] do
      IO.println s!"{large.toNat} {writing.toNat} {(useIndex large writing).toNat}"
  for visible in [true, false, false] do visitCases visible
  for a in [:9] do
    play [a]
    for b in [:9] do
      play [a,b]
      for c in [:9] do play [a,b,c]
  let mut seed := 4917
  for _ in [:2] do
    let mut trace := []
    for _ in [:512] do
      seed := seed * 48271 % 2147483647
      trace := seed % 9 :: trace
    play trace.reverse
