/- desktop/ui/src/engine/epoch.ts의 규칙. 앞 엔진이 끝났다는 알림이 언제 와도 지금 엔진이 멈춘 것으로 보지 않는다. -/
namespace Epoch

structure Epochs where
  running : Option Nat
  ended : Nat
  deriving Repr, DecidableEq

inductive Event where
  | asked
  | answered (n : Nat)
  | exited (n : Nat)

def step (now : Epochs) : Event → Epochs
  | .asked => { now with running := none }
  | .answered n => { now with running := some n }
  | .exited n => { now with ended := max now.ended n }

def run (now : Epochs) (events : List Event) : Epochs := events.foldl step now

def lost (now : Epochs) : Bool :=
  match now.running with
  | none => false
  | some n => decide (n ≤ now.ended)

theorem exits (ends : List Nat) (now : Epochs) (n : Nat) :
    (run now (ends.map .exited)).running = now.running ∧
    (n ≤ (run now (ends.map .exited)).ended ↔ n ≤ now.ended ∨ ∃ m ∈ ends, n ≤ m) := by
  induction ends generalizing now with
  | nil => simp [run]
  | cons first rest ih =>
    have next := ih (step now (.exited first))
    simp only [run, List.map_cons, List.foldl_cons] at next ⊢
    refine ⟨next.1, next.2.trans ?_⟩
    simp only [step, List.mem_cons, exists_eq_or_imp]
    constructor
    · rintro (h | h)
      · by_cases low : n ≤ now.ended
        · exact .inl low
        · exact .inr (.inl (by omega))
      · exact .inr (.inr h)
    · rintro (h | h | h)
      · exact .inl (by omega)
      · exact .inl (by omega)
      · exact .inr h

/-- 답을 기다리는 동안에는 무엇이 끝났다고 와도 멈춘 것이 아니다. -/
theorem asked_waits (now : Epochs) (ends : List Nat) :
    lost (run (step now .asked) (ends.map .exited)) = false := by
  have h := (exits ends (step now .asked) 0).1
  simp only [step] at h
  simp only [lost, step, h]

/-- 답 앞뒤로 알림이 어떻게 섞여도, 지금 엔진의 번호가 끝났을 때만 멈춘 것이다. -/
theorem lost_only_running (now : Epochs) (before after : List Nat) (n : Nat) (newer : now.ended < n)
    (known : ∀ m ∈ before ++ after, m ≤ n) :
    lost (run (step (run (step now .asked) (before.map .exited)) (.answered n)) (after.map .exited)) = true ↔
      n ∈ before ∨ n ∈ after := by
  have early := exits before (step now .asked) n
  have late := exits after (step (run (step now .asked) (before.map .exited)) (.answered n)) n
  have running := late.1
  simp only [step] at running
  simp only [lost, step, running, decide_eq_true_eq]
  have ends := late.2
  simp only [step] at ends early
  rw [ends, early.2]
  constructor
  · rintro ((h | ⟨m, at_, h⟩) | ⟨m, at_, h⟩)
    · omega
    · have := known m (List.mem_append_left _ at_)
      exact .inl (by have : m = n := by omega
                     exact this ▸ at_)
    · have := known m (List.mem_append_right _ at_)
      exact .inr (by have : m = n := by omega
                     exact this ▸ at_)
  · rintro (h | h)
    · exact .inl (.inr ⟨n, h, Nat.le_refl n⟩)
    · exact .inr ⟨n, h, Nat.le_refl n⟩

def all : Nat → List (List Event)
  | 0 => [[]]
  | n + 1 => (all n).flatMap fun rest =>
      [.asked, .answered 1, .answered 2, .answered 3, .exited 1, .exited 2, .exited 3].map (· :: rest)

def says : Event → String
  | .asked => "q0"
  | .answered n => s!"a{n}"
  | .exited n => s!"x{n}"

end Epoch

#print axioms Epoch.exits
#print axioms Epoch.asked_waits
#print axioms Epoch.lost_only_running

open Epoch in
def main : IO Unit := do
  for length in [1, 2, 3, 4, 5] do
    for events in all length do
      IO.println s!"p {",".intercalate (events.map says)} {if lost (run ⟨none, 0⟩ events) then 1 else 0}"
