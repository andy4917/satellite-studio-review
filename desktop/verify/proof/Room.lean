/- desktop/ui/src/screens/rows.ts, screens/names.ts와 ui/room.ts의 규칙. 길이는 정수 픽셀로 다룬다. -/
namespace Room

def clamp (value low high : Int) : Int := min high (max low value)

def reach (top room row rows : Int) : Int :=
  let at' := row * 34
  if at' ≥ top ∧ at' + 34 ≤ top + room then top
  else
    let near := if at' < top then at' else at' + 34 - room
    clamp (if near - top > room ∨ top - near > room then at' - (room - 34) / 2 else near) 0 (max 0 (rows * 34 - room))

/-- 옮긴 자리에서는 고른 줄이 온전히 보인다. -/
theorem reach_shows (top room row rows : Int) (hr : 34 ≤ room) (h0 : 0 ≤ row) (h1 : row < rows) (ht : 0 ≤ top) :
    reach top room row rows ≤ row * 34 ∧ row * 34 + 34 ≤ reach top room row rows + room := by
  simp only [reach, clamp]
  split
  · omega
  · split <;> split <;> omega

/-- 이미 보이면 움직이지 않는다. -/
theorem reach_stays (top room row rows : Int) (h : top ≤ row * 34 ∧ row * 34 + 34 ≤ top + room) : reach top room row rows = top := by
  simp only [reach]
  split
  · rfl
  · omega

/-- 스크롤할 수 있는 자리 안에 머문다. -/
theorem reach_inside (top room row rows : Int) (ht : 0 ≤ top) (hm : top ≤ max 0 (rows * 34 - room)) :
    0 ≤ reach top room row rows ∧ reach top room row rows ≤ max 0 (rows * 34 - room) := by
  simp only [reach, clamp]
  split
  · omega
  · split <;> split <;> omega

def drawn (top room rows : Int) : Int × Int := (max 0 (top / 34 - 10), min rows ((top + room + 33) / 34 + 10))

/-- 조금이라도 보이는 줄은 모두 그린다. -/
theorem drawn_covers (top room rows row : Int) (h0 : 0 ≤ row) (h1 : row < rows) (seen : row * 34 < top + room ∧ top < row * 34 + 34) :
    (drawn top room rows).1 ≤ row ∧ row < (drawn top room rows).2 := by
  simp only [drawn]
  omega

def holding (base rank total most : Int) : Int :=
  if rank ≥ base ∧ rank < base + most then base else clamp (rank - most / 2) 0 (max 0 (total - most))

/-- 잘라 보이는 조각에 고른 줄이 들어 있다. -/
theorem holding_has (base rank total most : Int) (hm : 0 < most) (h0 : 0 ≤ rank) (h1 : rank < total) :
    holding base rank total most ≤ rank ∧ rank < holding base rank total most + most := by
  simp only [holding, clamp]
  split <;> omega

def nav (width : Int) (folded : Bool) : Int := if width < 1200 ∨ folded = true then 56 else 216
def side (width : Int) (merged : Bool) : Int :=
  if merged then clamp (width * 4 / 25 + 104) 264 296 else max (clamp (width / 5 + 68) 268 320) (min (width / 5) 400)
def middle (width : Int) (folded : Bool) : Int := width - nav width folded - side width false
def deep (height : Int) : Int := clamp (height * 9 / 25 - 156) 96 208
def chart (free : Int) : Int := clamp free 80 224

/-- 폭이 1000 이상이면 지도의 자리는 폭 1000일 때보다 좁아지지 않는다. -/
theorem middle_least (width : Int) (folded : Bool) (h : 1000 ≤ width) : 676 ≤ middle width folded := by
  simp only [middle, nav, side, clamp]
  split <;> simp <;> omega

/-- 메뉴의 이름이 펼쳐지는 1200을 빼면 창이 넓어질 때 지도의 자리가 줄지 않는다. -/
theorem middle_grows (width : Int) (folded : Bool) (h : width + 1 ≠ 1200 ∨ folded = true) : middle width folded ≤ middle (width + 1) folded := by
  cases folded <;> simp only [middle, nav, side, clamp] <;> simp at h ⊢ <;> (try split) <;> (try split) <;> omega

/-- 오른쪽 칸과 그래프는 창이 1픽셀 달라질 때 1픽셀 넘게 달라지지 않는다. -/
theorem steps_small (size : Int) (merged : Bool) :
    (side size merged ≤ side (size + 1) merged ∧ side (size + 1) merged ≤ side size merged + 1) ∧
    (deep size ≤ deep (size + 1) ∧ deep (size + 1) ≤ deep size + 1) ∧ (chart size ≤ chart (size + 1) ∧ chart (size + 1) ≤ chart size + 1) := by
  cases merged <;> simp only [side, deep, chart, clamp] <;> simp <;> omega

/-- 자리가 아무리 모자라도 그래프가 사라지지 않는다. -/
theorem chart_stays (free : Int) : 80 ≤ chart free ∧ chart free ≤ 224 := by
  simp only [chart, clamp]
  omega

def differs (group : List (Nat → Nat)) (key : Nat) : Bool := group.any fun a => group.any fun b => a key != b key
def shown (group : List (Nat → Nat)) (keys : List Nat) (one : Nat → Nat) : List Nat := (keys.filter (differs group)).map one

/-- 이름이 같은 두 기록의 조건이 하나라도 다르면 덧붙인 글도 다르다. -/
theorem shown_apart (group : List (Nat → Nat)) (keys : List Nat) (a b : Nat → Nat) (ha : a ∈ group) (hb : b ∈ group)
    (h : ∃ key ∈ keys, a key ≠ b key) : shown group keys a ≠ shown group keys b := by
  obtain ⟨key, hk, ne⟩ := h
  intro same
  refine ne (List.map_inj_left.mp same key (List.mem_filter.mpr ⟨hk, ?_⟩))
  simp only [differs, List.any_eq_true, bne_iff_ne]
  exact ⟨a, ha, b, hb, ne⟩

end Room

#print axioms Room.reach_shows
#print axioms Room.reach_stays
#print axioms Room.reach_inside
#print axioms Room.drawn_covers
#print axioms Room.holding_has
#print axioms Room.middle_least
#print axioms Room.middle_grows
#print axioms Room.steps_small
#print axioms Room.chart_stays
#print axioms Room.shown_apart

open Room in
def main : IO Unit := do
  for rows in [1, 2, 5, 11, 40] do
    for room in [34, 60, 101, 340, 700] do
      for row in List.range rows do
        for top in List.range 24 do
          let t : Int := min (top * 57) (max 0 ((rows : Int) * 34 - room))
          IO.println s!"r {t},{room},{row},{rows} {reach t room row rows}"
          let d := drawn t room rows
          IO.println s!"d {t},{room},{rows} {d.1},{d.2}"
  for total in [1, 7, 12] do
    for most in [1, 4, 5, 20] do
      for rank in List.range total do
        for base in List.range (max 1 (total - most + 1)) do
          IO.println s!"h {base},{rank},{total},{most} {holding base rank total most}"
  for width in List.range 3400 do
    IO.println s!"w {width + 600} {nav (width + 600) false},{nav (width + 600) true},{side (width + 600) false},{side (width + 600) true}"
  for height in List.range 2000 do
    IO.println s!"g {height} {deep height},{chart ((height : Int) - 500)}"
