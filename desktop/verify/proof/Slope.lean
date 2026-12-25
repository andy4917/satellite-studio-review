/- desktop/ui/src/map/land.ts의 slopes. 한 방향으로 이웃한 세 높이에서 기울기를 구한다. 나눗셈을 피하려고 두 배로 적는다. -/
namespace Slope

def twice (less : Option Int) (own : Int) (more : Option Int) : Int :=
  match less, more with
  | none, none => 0
  | none, some m => 2 * (m - own)
  | some l, none => 2 * (own - l)
  | some l, some m => m - l

/-- 고른 비탈에서는 이웃 한쪽을 몰라도 그 비탈의 기울기 그대로다. 자료의 가장자리와 빈 칸 옆에 가짜 그늘이 지지 않는다. -/
theorem even (own rise : Int) (less more : Option Int) (l : less = none ∨ less = some (own - rise))
    (m : more = none ∨ more = some (own + rise)) (known : less ≠ none ∨ more ≠ none) :
    twice less own more = 2 * rise := by
  rcases l with rfl | rfl <;> rcases m with rfl | rfl <;> simp [twice] at known ⊢ <;> omega

/-- 땅 전체를 같은 만큼 올리거나 내려도 기울기는 같다. -/
theorem lifted (own by_ : Int) (less more : Option Int) :
    twice (less.map (· + by_)) (own + by_) (more.map (· + by_)) = twice less own more := by
  cases less <;> cases more <;> simp [twice] <;> omega

/-- 두 이웃의 높이가 정한 테두리를 넘지 않으면 기울기도 넘지 않는다. -/
theorem bounded (own most : Int) (less more : Option Int) (le : 0 ≤ most)
    (l : ∀ v, less = some v → v - own ≤ most ∧ own - v ≤ most) (m : ∀ v, more = some v → v - own ≤ most ∧ own - v ≤ most) :
    twice less own more ≤ 2 * most ∧ -(2 * most) ≤ twice less own more := by
  cases less with
  | none => cases more with
    | none => simp [twice]; omega
    | some b => have := m b rfl; simp [twice]; omega
  | some a => cases more with
    | none => have := l a rfl; simp [twice]; omega
    | some b => have := l a rfl; have := m b rfl; simp [twice]; omega

def heights : List (Option Int) := [none, some (-3), some 0, some 1, some 4]
def says : Option Int → String
  | none => "x"
  | some v => toString v

end Slope

#print axioms Slope.even
#print axioms Slope.lifted
#print axioms Slope.bounded

open Slope in
def main : IO Unit := do
  for less in heights do
    for own in [(-3 : Int), 0, 1, 4] do
      for more in heights do
        IO.println s!"s {says less},{own},{says more} {twice less own more}"
