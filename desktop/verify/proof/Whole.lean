/- desktop/ui/src/map/hold.ts의 규칙. 지도, 숫자, 그래프는 다 읽은 한 벌만 화면에 나온다. -/
namespace Whole

def hold {α : Type} (shown wanted : Option α) (ready : Bool) : Option α :=
  if ready && wanted.isSome then wanted else shown

structure Turn (α : Type) where
  wanted : Option α
  ready : Bool

def run {α : Type} (shown : Option α) (turns : List (Turn α)) : Option α :=
  turns.foldl (fun shown turn => hold shown turn.wanted turn.ready) shown

/-- 다 읽었을 때만 ready라고 하면, 어떤 차례로 조건을 바꾸어도 화면에는 다 읽은 것만 나온다. -/
theorem shown_whole {α : Type} (whole : α → Prop) (turns : List (Turn α)) (shown : Option α)
    (before : ∀ x, shown = some x → whole x)
    (honest : ∀ turn ∈ turns, turn.ready = true → ∀ x, turn.wanted = some x → whole x) :
    ∀ x, run shown turns = some x → whole x := by
  induction turns generalizing shown with
  | nil => simpa [run] using before
  | cons turn rest ih =>
    have next := ih (hold shown turn.wanted turn.ready) ?_ (fun t ht => honest t (List.mem_cons_of_mem _ ht))
    · simpa [run] using next
    · intro x hx
      unfold hold at hx
      split at hx
      · rename_i h
        exact honest turn List.mem_cons_self (by simp_all) x hx
      · exact before x hx

/-- 한 번 보인 다음에는 빈 화면으로 돌아가지 않는다. -/
theorem shown_stays {α : Type} (turns : List (Turn α)) (shown : Option α) (h : shown.isSome = true) :
    (run shown turns).isSome = true := by
  induction turns generalizing shown with
  | nil => simpa [run] using h
  | cons turn rest ih =>
    have next := ih (hold shown turn.wanted turn.ready) (by unfold hold; split <;> simp_all)
    simpa [run] using next

inductive Phase where
  | first | next | failed | whole
  deriving Repr, DecidableEq

def phaseOf (shown current failed : Bool) : Phase :=
  if shown && current then .whole else if failed then .failed else if shown then .next else .first

/-- 원하는 것이 보일 때만 다 됐다고 한다. -/
theorem whole_current (shown current failed : Bool) : phaseOf shown current failed = .whole ↔ shown = true ∧ current = true := by
  cases shown <;> cases current <;> cases failed <;> simp [phaseOf]

/-- 읽지 못했으면 기다리는 화면에 머물지 않는다. -/
theorem failed_rests (shown current : Bool) : phaseOf shown current true ≠ .first ∧ phaseOf shown current true ≠ .next := by
  cases shown <;> cases current <;> simp [phaseOf]

/-- 처음 읽는 화면은 보일 것이 없을 때만 나온다. -/
theorem first_empty (shown current failed : Bool) (h : phaseOf shown current failed = .first) : shown = false := by
  cases shown <;> cases current <;> cases failed <;> simp_all [phaseOf]

def turnsOf : Nat → List (List (Turn Nat))
  | 0 => [[]]
  | n + 1 => (turnsOf n).flatMap fun rest => [none, some 1, some 2].flatMap fun wanted => [false, true].map fun ready => ⟨wanted, ready⟩ :: rest

def says : Option Nat → String
  | none => "0"
  | some n => toString n

def name : Phase → String
  | .first => "first"
  | .next => "next"
  | .failed => "failed"
  | .whole => "whole"

end Whole

#print axioms Whole.shown_whole
#print axioms Whole.shown_stays
#print axioms Whole.whole_current
#print axioms Whole.failed_rests
#print axioms Whole.first_empty

open Whole in
def main : IO Unit := do
  for length in [1, 2, 3, 4, 5] do
    for turns in turnsOf length do
      IO.println s!"s {",".intercalate (turns.map fun turn => says turn.wanted ++ (if turn.ready then "r" else "w"))} {says (run none turns)}"
  for shown in [false, true] do for current in [false, true] do for failed in [false, true] do
    IO.println s!"q {if shown then 1 else 0},{if current then 1 else 0},{if failed then 1 else 0} {name (phaseOf shown current failed)}"
