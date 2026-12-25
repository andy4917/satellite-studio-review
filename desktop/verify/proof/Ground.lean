namespace Ground

structure State where
  enabled : Bool
  newest : Bool
  waiting : Nat

structure Result where
  state : State
  write : Nat
  warn : Bool

def answer (s : State) (last ok : Bool) : Result :=
  if s.waiting = 0 then ⟨s, 0, false⟩
  else if s.newest && (last || s.waiting == 1) then
    ⟨⟨ok || s.enabled, false, s.waiting - 1⟩, if ok then 0 else 1 + s.enabled.toNat, !ok⟩
  else ⟨{s with waiting := s.waiting - 1}, 0, false⟩

def step (s : State) : Nat → Result
  | 0 => ⟨⟨s.enabled, true, s.waiting + 1⟩, 2, false⟩
  | 1 => ⟨⟨false, false, s.waiting⟩, 1, false⟩
  | n => answer s (n < 4) (n % 2 == 0)

theorem waits (s : State) : (step s 0).state.enabled = s.enabled := rfl

theorem disables (s : State) : (step s 1).state.enabled = false ∧
    (step s 1).state.newest = false ∧ (step s 1).write = 1 := by exact ⟨rfl, rfl, rfl⟩

theorem revoked (s : State) (last ok : Bool) :
    (answer (step s 1).state last ok).state.enabled = false := by
  simp [step, answer]; split <;> rfl

theorem refused (s : State) (last : Bool) :
    (answer s last false).state.enabled = s.enabled := by
  unfold answer
  split
  · rfl
  · split <;> rfl

theorem only_latest (s : State) (last ok : Bool) (h : s.enabled = false)
    (valid : (answer s last ok).state.enabled = true) :
    ok = true ∧ s.newest = true ∧ s.waiting ≠ 0 ∧ (last = true ∨ s.waiting = 1) := by
  unfold answer at valid
  split at valid
  · simp [h] at valid
  · rename_i pending
    split at valid
    · rename_i current
      simp [h] at valid
      simp at current
      exact ⟨valid, current.1, pending, current.2⟩
    · simp [h] at valid

end Ground

#print axioms Ground.waits
#print axioms Ground.disables
#print axioms Ground.revoked
#print axioms Ground.refused
#print axioms Ground.only_latest

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let mut s : Ground.State := ⟨false, false, 0⟩
    for event in line.trim.toList do
      let n := event.toNat - '0'.toNat
      if n > 5 then throw (IO.userError "GROUND_EVENT")
      let r := Ground.step s n
      s := r.state
      IO.println s!"{s.enabled.toNat},{s.waiting},{r.write},{r.warn.toNat}"
