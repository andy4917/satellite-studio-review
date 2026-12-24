/- desktop/ui/src/state/choose.ts의 두 규칙. 남은 차이는 정수로, 나눗셈은 내림으로 다룬다. -/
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

end Choose

#print axioms Choose.elbow_offered
#print axioms Choose.elbow_deepest
#print axioms Choose.middle_fits
#print axioms Choose.middle_whole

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
