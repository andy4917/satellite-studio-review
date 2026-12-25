/- desktop/ui/src/map/lay.ts의 두 규칙. 조각의 번호와 글자의 자리는 정수로 다룬다. -/
namespace Lay

structure Tiles where
  z : Nat
  x0 : Nat
  x1 : Nat
  y0 : Nat
  y1 : Nat

def count (t : Tiles) : Nat := (t.x1 - t.x0 + 1) * (t.y1 - t.y0 + 1)

def fitting (most : Nat) : Nat → Nat → Nat → Nat → Nat → Tiles
  | 0, x0, x1, y0, y1 => ⟨0, x0, x1, y0, y1⟩
  | z + 1, x0, x1, y0, y1 =>
    if (x1 - x0 + 1) * (y1 - y0 + 1) ≤ most then ⟨z + 1, x0, x1, y0, y1⟩
    else fitting most z (x0 / 2) (x1 / 2) (y0 / 2) (y1 / 2)

/-- 한 번에 받을 만큼이거나, 온 세상을 담은 맨 위 단계다. -/
theorem fitting_few (most z : Nat) : ∀ x0 x1 y0 y1, count (fitting most z x0 x1 y0 y1) ≤ most ∨ (fitting most z x0 x1 y0 y1).z = 0 := by
  induction z with
  | zero => intros; right; rfl
  | succ z ih =>
    intro x0 x1 y0 y1
    simp only [fitting]
    split
    · left; simpa [count] using ‹_›
    · exact ih _ _ _ _

/-- 처음 단계의 어느 조각이든, 고른 단계에서 그것을 덮는 조각이 들어 있다. -/
theorem fitting_covers (most z : Nat) : ∀ x0 x1 y0 y1 x y, x0 ≤ x → x ≤ x1 → y0 ≤ y → y ≤ y1 →
    let t := fitting most z x0 x1 y0 y1
    t.z ≤ z ∧ t.x0 ≤ x / 2 ^ (z - t.z) ∧ x / 2 ^ (z - t.z) ≤ t.x1 ∧ t.y0 ≤ y / 2 ^ (z - t.z) ∧ y / 2 ^ (z - t.z) ≤ t.y1 := by
  induction z with
  | zero => intro x0 x1 y0 y1 x y a b c d; simpa [fitting] using ⟨a, b, c, d⟩
  | succ z ih =>
    intro x0 x1 y0 y1 x y a b c d
    simp only [fitting]
    split
    · simpa using ⟨a, b, c, d⟩
    · obtain ⟨h, p, q, r, s⟩ := ih (x0 / 2) (x1 / 2) (y0 / 2) (y1 / 2) (x / 2) (y / 2) (Nat.div_le_div_right a) (Nat.div_le_div_right b) (Nat.div_le_div_right c) (Nat.div_le_div_right d)
      generalize fitting most z (x0 / 2) (x1 / 2) (y0 / 2) (y1 / 2) = t at h p q r s ⊢
      have e : z + 1 - t.z = (z - t.z) + 1 := by omega
      have half (n : Nat) : n / 2 ^ (z + 1 - t.z) = n / 2 / 2 ^ (z - t.z) := by rw [e, Nat.pow_succ, Nat.mul_comm, Nat.div_div_eq_div_mul]
      exact ⟨by omega, by rw [half]; exact p, by rw [half]; exact q, by rw [half]; exact r, by rw [half]; exact s⟩

structure Room where
  left : Int
  top : Int
  right : Int
  bottom : Int
  gap : Int
deriving DecidableEq

def clear (a b : Room) : Prop := a.left - a.gap ≥ b.right ∨ b.left ≥ a.right + a.gap ∨ a.top - a.gap ≥ b.bottom ∨ b.top ≥ a.bottom + a.gap
instance (a b : Room) : Decidable (clear a b) := by unfold clear; infer_instance

def apart (placed : List Room) : List Room → List Room
  | [] => placed
  | room :: rest => apart (if ∀ other ∈ placed, clear room other then placed ++ [room] else placed) rest

/-- 놓인 것은 서로 닿지 않는다. 뒤의 것이 앞의 것과 자기 간격만큼 떨어진다. -/
theorem apart_clear (rooms : List Room) : ∀ placed : List Room, placed.Pairwise (fun a b => clear b a) → (apart placed rooms).Pairwise (fun a b => clear b a) := by
  induction rooms with
  | nil => intro placed h; exact h
  | cons room rest ih =>
    intro placed h
    simp only [apart]
    split
    · rename_i free
      exact ih _ (List.pairwise_append.mpr ⟨h, List.pairwise_singleton _ _, fun a ha b hb => by rw [List.mem_singleton.mp hb]; exact free a ha⟩)
    · exact ih _ h

/-- 이미 놓인 것은 끝까지 남는다. -/
theorem apart_keeps (rooms : List Room) : ∀ (placed : List Room) (a : Room), a ∈ placed → a ∈ apart placed rooms := by
  induction rooms with
  | nil => intro _ _ h; exact h
  | cons room rest ih =>
    intro placed a h
    simp only [apart]
    split
    · exact ih _ _ (List.mem_append_left _ h)
    · exact ih _ _ h

/-- 빠진 것은 놓인 것 가운데 하나에 닿기 때문이다. 자리가 있는데 빠지는 이름은 없다. -/
theorem apart_full (rooms : List Room) : ∀ (placed : List Room) (a : Room), a ∈ rooms → a ∈ apart placed rooms ∨ ∃ b ∈ apart placed rooms, ¬ clear a b := by
  induction rooms with
  | nil => intro _ _ h; cases h
  | cons room rest ih =>
    intro placed a h
    simp only [apart]
    rcases List.mem_cons.mp h with rfl | h
    · split
      · left; exact apart_keeps _ _ _ (List.mem_append_right _ (List.mem_singleton.mpr rfl))
      · rename_i blocked
        have ⟨b, hb⟩ := Classical.not_forall.mp blocked
        have ⟨mem, touch⟩ := Classical.not_imp.mp hb
        right; exact ⟨b, apart_keeps _ _ _ mem, touch⟩
    · exact ih _ _ h

def rand (seed : Nat) : Nat := seed * 48271 % 2147483647

def trace (seed length : Nat) : List Room × Nat := Id.run do
  let mut s := seed
  let mut rooms := []
  for _ in [0:length] do
    let mut parts : List Int := []
    for size in [300, 200, 60, 14, 24] do
      s := rand s
      parts := parts ++ [Int.ofNat (s % size)]
    match parts with
    | [x, y, w, h, g] => rooms := rooms ++ [⟨x, y, x + w + 1, y + h + 1, g⟩]
    | _ => pure ()
  return (rooms, s)

end Lay

open Lay in
def main : IO Unit := do
  for z in [0:4] do for most in [1, 3, 4, 9] do
    for x0 in [0:2 ^ z] do for x1 in [x0:2 ^ z] do for y0 in [0:2 ^ z] do for y1 in [y0:2 ^ z] do
      let t := fitting most z x0 x1 y0 y1
      IO.println s!"f {z},{x0},{x1},{y0},{y1},{most} {t.z},{t.x0},{t.x1},{t.y0},{t.y1}"
  let mut seed := 7
  for length in [0, 1, 2, 3, 5, 8, 40, 120, 400] do for _ in [0:20] do
    let (rooms, next) := trace seed length
    seed := next
    let show' := fun (r : Room) => s!"{r.left}:{r.top}:{r.right}:{r.bottom}:{r.gap}"
    IO.println s!"p {";".intercalate (rooms.map show')} {";".intercalate ((apart [] rooms).map show')}"

#print axioms Lay.fitting_few
#print axioms Lay.fitting_covers
#print axioms Lay.apart_clear
#print axioms Lay.apart_keeps
#print axioms Lay.apart_full
