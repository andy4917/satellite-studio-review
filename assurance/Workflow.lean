import Lean

namespace Workflow

def interpolate (a b budget : Int) : Bool := decide (0 < a ∧ 0 < b ∧ a + b ≤ budget)

def BoundedGap : Prop := ∀ a b budget : Int,
  interpolate a b budget = true ↔ a > 0 ∧ a < a + b ∧ a + b ≤ budget

theorem gap : BoundedGap := by
  intro a b n
  simp only [interpolate, decide_eq_true_eq]
  omega

def bin (x bins size : Nat) := x * bins / size

def ScreenBounds : Prop := ∀ x bins size : Nat, x < size → 0 < bins →
  size ≤ 2147483647 → bins ≤ 512 →
  bin x bins size < bins ∧ x * bins ≤ 9223372036854775807

theorem screen : ScreenBounds := by
  intro x bins size hx hb hs hn
  constructor
  · unfold bin
    rw [Nat.div_lt_iff_lt_mul (by omega)]
    rw [Nat.mul_comm bins size]
    exact Nat.mul_lt_mul_of_pos_right hx hb
  · have h := Nat.mul_le_mul (Nat.le_trans (Nat.le_of_lt hx) hs) hn
    omega

def retry (status : Nat) (lost : Bool) :=
  status == 3 || status == 4 || (status == 2 && lost)

def RetryOnly : Prop := ∀ status lost, retry status lost = true ↔
  status = 3 ∨ status = 4 ∨ (status = 2 ∧ lost = true)

theorem rerun : RetryOnly := by
  intro status lost
  simp [retry, or_assoc]

def day (inside selected endpoints : Bool) : Nat :=
  if !inside then 1 else if selected then 0 else if endpoints then 3 else 2

def UsedDay : Prop := ∀ a b c, (day a b c = 0 ↔ a = true ∧ b = true) ∧
  (day a b c = 3 ↔ a = true ∧ b = false ∧ c = true)

theorem endpoint : UsedDay := by
  intro a b c
  cases a <;> cases b <;> cases c <;> decide

def usedSamples (available : Nat) (result : Option Int) : Nat :=
  if result.isSome then available else 0

def CountUsed : Prop := ∀ available result,
  usedSamples available result ≤ available ∧
  (usedSamples available result = 0 ↔ available = 0 ∨ result = none) ∧
  (∀ value, result = some value → usedSamples available result = available)

theorem samples : CountUsed := by
  intro available result
  cases result <;> simp [usedSamples]

def includeCell (filter source target : Nat) : Bool :=
  match filter with
  | 0 => source != target
  | 1 => source != 0 && target == 0
  | 2 => source == 0 && target != 0
  | _ => true

def Movement : Prop := ∀ s t, (includeCell 1 s t = includeCell 2 t s) ∧
  (includeCell 1 s t = true → includeCell 0 s t = true ∧ includeCell 2 s t = false) ∧ includeCell 3 s t = true

theorem support : Movement := by
  intro s t
  simp [includeCell, Bool.and_comm]
  all_goals intros <;> omega

inductive Stage where
  | fresh | active | hidden | removed
  deriving DecidableEq, Repr

open Stage

structure State where
  stage : Stage
  revision : Nat
  deriving DecidableEq, Repr

def transition (s : State) (action : Nat) : State × Nat :=
  match action with
  | 0 => (s, if s.stage = removed then 1 else 0)
  | 1 => (if s.stage = fresh then { s with stage := hidden } else s, 0)
  | 2 => if s.stage = removed then (s, 1) else (⟨removed, s.revision + 1⟩, 0)
  | 3 => if s.stage = hidden ∨ s.stage = removed then (⟨active, s.revision + 1⟩, 0) else (s, 2)
  | 4 => if s.stage = removed then (s, 1) else (⟨active, s.revision + 1⟩, 0)
  | 5 => (s, if s.stage = removed then 1 else 3)
  | _ => (if s.stage = fresh then { s with stage := active } else s, 0)

def run (s : State) : List Nat → State
  | [] => s
  | a :: rest => run (transition s a).1 rest

def Reversible : Prop := ∀ r,
  run ⟨fresh,r⟩ [0,1] = ⟨hidden,r⟩ ∧
  run ⟨fresh,r⟩ [0,1,3] = ⟨active,r+1⟩ ∧
  run ⟨active,r⟩ [0,1] = ⟨active,r⟩ ∧
  run ⟨active,r⟩ [2,3] = ⟨active,r+2⟩

theorem recoverable : Reversible := by
  intro r
  exact ⟨rfl,rfl,rfl,rfl⟩

def FailClosed : Prop := ∀ s a, (transition s a).2 ≠ 0 → (transition s a).1 = s

theorem rejection : FailClosed := by
  intro s a
  unfold transition
  split <;> simp <;> split <;> simp

def NoReturn : Prop := ∀ s actions, s.stage ≠ fresh → (run s actions).stage ≠ fresh

theorem stable : NoReturn := by
  intro s actions
  induction actions generalizing s with
  | nil => simp [run]
  | cons a more ih =>
    intro seen
    apply ih
    unfold transition
    split <;> simp [seen] <;> split <;> simp [seen]

inductive Draft where
  | absent | pending | kept | attached
  deriving DecidableEq, Repr

def publish (s : Draft) (action : Nat) : Draft × Nat :=
  match action with
  | 0 => (if s = .absent then .pending else s, 0)
  | 1 => (s, 0)
  | 2 => if s = .absent then (s, 1) else (.attached, 0)
  | 3 => (if s = .pending then .absent else s, 0)
  | 4 => (if s = .attached then s else .kept, 0)
  | _ => (s, if s = .absent then 1 else 2)

def persisted (s : Draft) := s == .kept || s == .attached

def Deferred := ∀ s a, persisted (publish s a).1 = true ↔
  persisted s = true ∨ a = 4 ∨ (a = 2 ∧ s = .pending)

theorem deferUntilUse : Deferred := by
  intro s a
  cases s <;> unfold publish <;> split <;> simp_all [persisted]

def DraftSafe := ∀ s a, ((publish s a).2 ≠ 0 → (publish s a).1 = s) ∧
  (persisted s = true → persisted (publish s a).1 = true) ∧
  (publish (publish Draft.pending 1).1 3).1 = Draft.absent

theorem draftSafety : DraftSafe := by
  intro s a
  refine ⟨?_, ?_, rfl⟩
  all_goals cases s <;> unfold publish <;> split <;> simp_all [persisted]

end Workflow

open Lean Workflow in
elab "checkWorkflow" : term => do
  let env ← getEnv
  let required := [
    (``gap, ``BoundedGap, [``interpolate]),
    (``screen, ``ScreenBounds, [``bin]),
    (``rerun, ``RetryOnly, [``retry]),
    (``endpoint, ``UsedDay, [``day]),
    (``samples, ``CountUsed, [``usedSamples]),
    (``support, ``Movement, [``includeCell]),
    (``recoverable, ``Reversible, [``transition, ``run]),
    (``rejection, ``FailClosed, [``transition]),
    (``stable, ``NoReturn, [``transition, ``run]),
    (``deferUntilUse, ``Deferred, [``publish, ``persisted]),
    (``draftSafety, ``DraftSafe, [``publish, ``persisted])]
  let mut report := #[]
  for (proof, law, core) in required do
    let some (.thmInfo info) := env.checked.get.find? proof | throwError "missing {proof}"
    unless info.type == mkConst law do throwError "wrong statement for {proof}"
    let result := (((CollectAxioms.collect proof).run env).run {}).2
    unless core.all result.visited.contains do throwError "missing decision in {proof}"
    for n in result.visited.toList.filter (fun n => (env.getModuleIdxFor? n).isNone) do
      let some decl := env.checked.get.find? n | throwError "unknown dependency {n}"
      if decl.isUnsafe || (Compiler.getImplementedBy? env n).isSome || isExtern env n then
        throwError "replacement definition {n}"
    unless result.axioms.all #[``propext, ``Classical.choice, ``Quot.sound].contains do
      throwError "unexpected axioms {result.axioms} in {proof}"
    report := report.push s!"{proof} {law} {core} {result.axioms}"
  return mkStrLit (String.intercalate "\n" report.toList)

open Workflow

def trace (start : Stage) (actions : List Nat) : IO Unit := do
  let mut s : State := ⟨start, 1⟩
  for action in actions do
    let (next, result) := transition s action
    let changed := s.revision != next.revision || (s.stage == .fresh && next.stage == .hidden)
    s := next
    let kind := match s.stage with | .fresh | .active => 0 | .hidden => 1 | .removed => 2
    IO.println s!"T {action} {result} {kind} {s.revision} {changed.toNat}"

def draftTrace (actions : List Nat) : IO Unit := do
  let mut s := Draft.absent
  for a in actions do
    let (t, result) := publish s a
    let kind := match t with | .absent => 0 | .pending => 1 | .kept => 2 | .attached => 3
    let write := persisted t && s != t
    IO.println s!"P {a} {result} {kind} {(persisted t).toNat} {write.toNat}"
    s := t

def main : IO Unit := do
  IO.eprintln checkWorkflow
  let v : List Int := [-2147483648,-1,0,1,2,30,31,365,2147483647]
  for a in v do for b in v do for c in v do
    IO.println s!"I {a} {b} {c} {(interpolate a b c).toNat}"
  for bins in [1,2,3,17,128,512] do for size in [1,2,3,17,128,513,20000000,2147483647] do
    for x in [0,size/2,size-1] do IO.println s!"B {x} {bins} {size} {bin x bins size}"
  for st in [:5] do for lost in [false,true] do
    IO.println s!"R {st} {lost.toNat} {(retry st lost).toNat}"
  for a in [false,true] do for b in [false,true] do for c in [false,true] do
    IO.println s!"D {a.toNat} {b.toNat} {c.toNat} {day a b c}"
  for n in [0,1,2,3,4,65536,2147483647] do
    for (v, i) in [none, some (-1), some 0, some 1].zipIdx do
      IO.println s!"U {n} {i} {usedSamples n v}"
  for f in [:4] do for s in [:8] do for t in [:8] do
    IO.println s!"S {f} {s} {t} {(includeCell f s t).toNat}"
  for start in [Stage.fresh,.active] do for a in [:7] do for b in [:7] do for c in [:7] do
    trace start [a,b,c]
  let mut seed := 240418
  for start in [Stage.fresh,.active] do
    let mut actions := #[]
    for _ in [:512] do
      seed := (seed * 48271) % 2147483647
      actions := actions.push (seed % 7)
    trace start actions.toList
  for a in [:6] do for b in [:6] do for c in [:6] do draftTrace [a,b,c]
  for _ in [:8] do
    let mut actions := #[]
    for _ in [:128] do
      seed := (seed * 48271) % 2147483647
      actions := actions.push (seed % 6)
    draftTrace actions.toList
