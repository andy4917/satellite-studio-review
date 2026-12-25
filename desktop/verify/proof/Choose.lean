/- desktop/ui/src/state/choose.ts와 map/atlas.ts의 규칙. 남은 차이는 정수로, 나눗셈은 내림으로 다룬다. -/
namespace Choose

structure Score where
  k : Int
  sse : Int
  deriving Repr, DecidableEq

def depth (first last s : Score) : Int :=
  (first.sse - s.sse) * (last.k - first.k) - (first.sse - last.sse) * (s.k - first.k)

def step (first last : Score) (best : Int × Int) (s : Score) : Int × Int :=
  if depth first last s > best.2 then (s.k, depth first last s) else best

def elbow (first last : Score) (scores : List Score) : Int :=
  (scores.foldl (step first last) (first.k, 0)).1

theorem fold_spec (first last : Score) : ∀ (scores : List Score) (b : Int × Int),
    let r := scores.foldl (step first last) b
    b.2 ≤ r.2 ∧ (∀ s ∈ scores, depth first last s ≤ r.2) ∧
    (r = b ∨ ∃ s ∈ scores, r = (s.k, depth first last s)) := by
  intro scores
  induction scores with
  | nil => intro b; simp
  | cons s rest ih =>
    intro b
    have h := ih (step first last b s)
    simp only [List.foldl_cons]
    obtain ⟨h1, h2, h3⟩ := h
    by_cases hd : depth first last s > b.2
    · have e : step first last b s = (s.k, depth first last s) := by simp [step, hd]
      rw [e] at h1 h2 h3 ⊢
      simp only at h1
      refine ⟨by omega, ?_, ?_⟩
      · intro t ht
        rcases List.mem_cons.mp ht with rfl | ht
        · exact h1
        · exact h2 t ht
      · rcases h3 with h3 | ⟨t, ht, h3⟩
        · exact Or.inr ⟨s, List.mem_cons_self, h3⟩
        · exact Or.inr ⟨t, List.mem_cons_of_mem _ ht, h3⟩
    · have e : step first last b s = b := by simp [step, hd]
      rw [e] at h1 h2 h3 ⊢
      refine ⟨h1, ?_, ?_⟩
      · intro t ht
        rcases List.mem_cons.mp ht with rfl | ht
        · omega
        · exact h2 t ht
      · rcases h3 with h3 | ⟨t, ht, h3⟩
        · exact Or.inl h3
        · exact Or.inr ⟨t, List.mem_cons_of_mem _ ht, h3⟩

/-- 고른 구역 수는 언제나 비교한 것 가운데 하나다. -/
theorem elbow_offered (first last : Score) (rest : List Score) :
    ∃ s ∈ first :: rest, elbow first last (first :: rest) = s.k := by
  have h := (fold_spec first last (first :: rest) (first.k, 0)).2.2
  rcases h with h | ⟨s, hs, h⟩
  · exact ⟨first, List.mem_cons_self, by simp only [elbow]; rw [h]⟩
  · exact ⟨s, hs, by simp only [elbow]; rw [h]⟩

/-- 고른 곳보다 더 깊이 꺾인 곳은 없다. -/
theorem elbow_deepest (first last : Score) (scores : List Score) :
    ∃ d, (∀ s ∈ scores, depth first last s ≤ d) ∧
      ((elbow first last scores = first.k ∧ d = 0) ∨ ∃ s ∈ scores, elbow first last scores = s.k ∧ depth first last s = d) := by
  have h := fold_spec first last scores (first.k, 0)
  refine ⟨(scores.foldl (step first last) (first.k, 0)).2, h.2.1, ?_⟩
  rcases h.2.2 with e | ⟨s, hs, e⟩
  · exact Or.inl ⟨by simp only [elbow]; rw [e], by rw [e]⟩
  · exact Or.inr ⟨s, hs, by simp only [elbow]; rw [e], by rw [e]⟩

structure Window where
  row : Nat
  column : Nat
  height : Nat
  width : Nat
  deriving Repr, DecidableEq

/-- root는 most의 제곱근을 내린 값이다. 아래 정리는 root가 무엇이든 1 이상 most 이하이면 성립한다. -/
def middle (tall wide most root : Nat) : Window :=
  let across := min wide (max root (most / tall))
  let down := min tall (most / across)
  { row := (tall - down) / 2, column := (wide - across) / 2, height := down, width := across }

theorem middle_fits (tall wide most root : Nat) (ht : 0 < tall) (hw : 0 < wide) (hr : 0 < root) (hm : root ≤ most) :
    let w := middle tall wide most root
    0 < w.height ∧ 0 < w.width ∧ w.row + w.height ≤ tall ∧ w.column + w.width ≤ wide ∧ w.height * w.width ≤ most := by
  simp only [middle]
  have hq : most / tall ≤ most := Nat.div_le_self _ _
  have ha : 0 < min wide (max root (most / tall)) := by omega
  have hle : min wide (max root (most / tall)) ≤ most := by omega
  have hd : 0 < most / min wide (max root (most / tall)) := Nat.div_pos hle ha
  refine ⟨by omega, ha, by omega, by omega, ?_⟩
  exact Nat.le_trans (Nat.mul_le_mul_right _ (Nat.min_le_right _ _)) (Nat.div_mul_le_self _ _)

/-- 다 들어가면 전체를 연다. -/
theorem middle_whole (tall wide most root : Nat) (ht : 0 < tall) (hw : 0 < wide) (h : tall * wide ≤ most) :
    middle tall wide most root = { row := 0, column := 0, height := tall, width := wide } := by
  have h1 : wide ≤ most / tall := (Nat.le_div_iff_mul_le ht).mpr (by rw [Nat.mul_comm]; exact h)
  have h2 : min wide (max root (most / tall)) = wide := by omega
  have h3 : tall ≤ most / wide := (Nat.le_div_iff_mul_le hw).mpr h
  have h4 : min tall (most / wide) = tall := by omega
  simp [middle, h2, h4]

theorem split {t q r q' r' : Nat} (h : r < t) (h' : r' < t) (e : q * t + r = q' * t + r') : q = q' ∧ r = r' := by
  have a : (q * t + r) / t = q := by rw [Nat.mul_comm, Nat.mul_add_div (by omega), Nat.div_eq_of_lt h]; rfl
  have b : (q' * t + r') / t = q' := by rw [Nat.mul_comm, Nat.mul_add_div (by omega), Nat.div_eq_of_lt h']; rfl
  have c : q = q' := by rw [← a, ← b, e]
  subst c
  exact ⟨rfl, by omega⟩

/-- 칸이 놓인 텍스처의 자리. wide는 한 줄의 조각 수, across는 텍스처 한 줄의 조각 수다. -/
def texel (t wide across row column : Nat) : Nat × Nat :=
  let i := row / t * wide + column / t
  (i % across * t + column % t, i / across * t + row % t)

/-- 서로 다른 칸은 서로 다른 자리에 놓인다. -/
theorem texel_unique (t wide across r c r' c' : Nat) (ht : 0 < t) (hc : c / t < wide) (hc' : c' / t < wide)
    (e : texel t wide across r c = texel t wide across r' c') : r = r' ∧ c = c' := by
  simp only [texel, Prod.mk.injEq] at e
  obtain ⟨ex, ey⟩ := e
  have x := split (Nat.mod_lt c ht) (Nat.mod_lt c' ht) ex
  have y := split (Nat.mod_lt r ht) (Nat.mod_lt r' ht) ey
  have i : r / t * wide + c / t = r' / t * wide + c' / t := by
    rw [← Nat.div_add_mod (r / t * wide + c / t) across, ← Nat.div_add_mod (r' / t * wide + c' / t) across, x.1, y.1]
  have z := split hc hc' i
  constructor
  · rw [← Nat.div_add_mod r t, ← Nat.div_add_mod r' t, z.1, y.2]
  · rw [← Nat.div_add_mod c t, ← Nat.div_add_mod c' t, z.2, x.2]

/-- 모든 칸이 텍스처 안에 놓인다. -/
theorem texel_inside (t tall wide across r c : Nat) (ht : 0 < t) (ha : 0 < across) (hr : r / t < tall) (hc : c / t < wide) :
    (texel t wide across r c).1 < across * t ∧ (texel t wide across r c).2 < ((tall * wide + across - 1) / across) * t := by
  have i : r / t * wide + c / t < tall * wide := by
    have h := Nat.mul_le_mul_right wide (Nat.succ_le_of_lt hr)
    rw [Nat.succ_mul] at h
    omega
  have place {q r m : Nat} (hq : q < m) (hr : r < t) : q * t + r < m * t := by
    have h := Nat.mul_le_mul_right t (Nat.succ_le_of_lt hq)
    rw [Nat.succ_mul] at h
    omega
  refine ⟨place (Nat.mod_lt _ ha) (Nat.mod_lt _ ht), place ?_ (Nat.mod_lt _ ht)⟩
  rw [Nat.div_lt_iff_lt_mul ha]
  have h := Nat.div_add_mod (tall * wide + across - 1) across
  have m := Nat.mod_lt (tall * wide + across - 1) ha
  rw [Nat.mul_comm] at h
  omega

/-- 한 방향의 k번째 창은 k * side에서 시작하고 남은 만큼만 잡는다. -/
def covers (side all k at' : Nat) : Prop := k * side < all ∧ k * side ≤ at' ∧ at' < k * side + min side (all - k * side)

/-- 격자의 자리마다 그것을 덮는 창이 꼭 하나 있다. 가로와 세로에 따로 쓴다. -/
theorem window_once (side all at' : Nat) (hs : 0 < side) (h : at' < all) :
    covers side all (at' / side) at' ∧ ∀ k, covers side all k at' → k = at' / side := by
  have d := Nat.div_add_mod at' side
  have m := Nat.mod_lt at' hs
  rw [Nat.mul_comm] at d
  refine ⟨⟨by omega, by omega, by omega⟩, ?_⟩
  intro k ⟨_, h1, h2⟩
  have e : k * side + (at' - k * side) = at' / side * side + at' % side := by omega
  exact (split (by omega) m e).1

/-- 창 하나는 한도를 넘지 않는다. -/
theorem window_fits (side most tall wide k l : Nat) (h : side * side ≤ most) :
    min side (tall - k * side) * min side (wide - l * side) ≤ most :=
  Nat.le_trans (Nat.mul_le_mul (Nat.min_le_left _ _) (Nat.min_le_left _ _)) h

def leap (y : Nat) : Bool := (y % 4 == 0 && y % 100 != 0) || y % 400 == 0
/-- month는 0에서 11. -/
def lengthOf (year month : Nat) : Nat := if month = 1 then (if leap year then 29 else 28) else if month = 3 ∨ month = 5 ∨ month = 8 ∨ month = 10 then 30 else 31
def back (year month day months : Nat) : Nat × Nat × Nat :=
  let all := year * 12 + month - months
  (all / 12, all % 12, min day (lengthOf (all / 12) (all % 12)))

/-- 꼭 그만큼 앞의 달이고, 그 달에 있는 날이며, 원래 날보다 늦지 않다. -/
theorem back_exact (year month day months : Nat) (hd : 0 < day) (hm : months ≤ year * 12 + month) :
    let b := back year month day months
    b.1 * 12 + b.2.1 + months = year * 12 + month ∧ b.2.1 < 12 ∧ 0 < b.2.2 ∧ b.2.2 ≤ day ∧ b.2.2 ≤ lengthOf b.1 b.2.1 := by
  simp only [back]
  have p : ∀ y m, 0 < lengthOf y m := by
    intro y m
    unfold lengthOf
    split
    · split <;> omega
    · split <;> omega
  have q := p ((year * 12 + month - months) / 12) ((year * 12 + month - months) % 12)
  refine ⟨by omega, by omega, by omega, by omega, by omega⟩

end Choose

#print axioms Choose.elbow_offered
#print axioms Choose.elbow_deepest
#print axioms Choose.middle_fits
#print axioms Choose.middle_whole
#print axioms Choose.texel_unique
#print axioms Choose.texel_inside
#print axioms Choose.window_once
#print axioms Choose.window_fits
#print axioms Choose.back_exact

open Choose in
def isqrt (n : Nat) : Nat := Id.run do
  let mut r := 0
  while (r + 1) * (r + 1) ≤ n do r := r + 1
  return r

/- 세 값에서 여섯 값까지의 모든 짧은 줄과, 작은 격자의 모든 크기를 적는다. TypeScript가 같은 줄을 계산해 견준다. -/
def words : Nat → List (List Int)
  | 0 => [[]]
  | n + 1 => (words n).flatMap fun w => [0, 1, 2, 4, 7].map (· :: w)
open Choose in
def main : IO Unit := do
  for n in [1, 2, 3, 4, 5] do
    for w in words n do
      let s := (w.zipIdx).map fun (e, i) => ({ k := i + 2, sse := e } : Score)
      match s with
      | [] => pure ()
      | f :: _ => IO.println s!"e {",".intercalate (w.map toString)} {elbow f (s.getLast?.getD f) s}"
  for t in List.range 14 do
    for w in List.range 14 do
      for m in List.range 60 do
        let r := middle (t + 1) (w + 1) (m + 1) (isqrt (m + 1))
        IO.println s!"m {t + 1},{w + 1},{m + 1} {r.row},{r.column},{r.height},{r.width}"
  for wide in [1, 2, 5] do
    for across in [1, 2, 3, 7] do
      for r in [0, 1, 255, 256, 511, 700, 1279] do
        for c in [0, 1, 255] do
          for k in List.range wide do
            let s := texel 256 wide across r (c + 256 * k)
            IO.println s!"t {wide},{across},{r},{c + 256 * k} {s.1},{s.2}"
  for y in [1900, 2000, 2023, 2024] do
    for m in List.range 12 do
      for d in [1, 28, 29, 30, 31] do
        if d ≤ lengthOf y m then
          for n in [1, 3, 6, 12, 13, 24, 36, 60] do
            let b := back y m d n
            IO.println s!"b {y},{m + 1},{d},{n} {b.1},{b.2.1 + 1},{b.2.2}"
