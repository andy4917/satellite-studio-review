import Lean

namespace Tiles

def stride (side size i : Nat) := min side (size - i / side * side)

def offset (side w y x : Nat) := y % side * stride side w x + x % side

def Bounded : Prop := ∀ s h w y x, 0 < s → y < h → x < w →
  offset s w y x < stride s h y * stride s w x

theorem bounded : Bounded := by
  intro s h w y x hs hy hx
  have inside (n i : Nat) (hi : i < n) : i % s < stride s n i := by
    unfold stride
    have hx := Nat.mod_lt i hs
    have h := Nat.mod_add_div i s
    rw [Nat.mul_comm] at h
    omega
  calc
    offset s w y x < y % s * stride s w x + stride s w x := Nat.add_lt_add_left (inside w x hx) _
    _ = (y % s + 1) * stride s w x := (Nat.succ_mul _ _).symm
    _ ≤ stride s h y * stride s w x := Nat.mul_le_mul_right _ (inside h y hy)

def compact (xs : List Nat) : List Nat :=
  match xs with
  | [] => []
  | x :: tail => if tail.all (· == x) then [x] else xs

def readSlot (xs : List Nat) (i : Nat) := xs[if xs.length = 1 then 0 else i]?

def RoundTrip : Prop := ∀ xs i, i < xs.length → readSlot (compact xs) i = xs[i]?

theorem unchanged : RoundTrip := by
  intro xs i hi
  cases xs with
  | nil => simp at hi
  | cons a tail =>
    by_cases uniform : tail.all (· == a) = true
    · simp only [compact, uniform, if_true]
      change some a = (a :: tail)[i]?
      rw [List.getElem?_eq_getElem hi]
      have eq : ∀ n ∈ a :: tail, n = a := by
        intro n hn
        rcases List.mem_cons.mp hn with h | h
        · exact h
        · exact eq_of_beq (List.all_eq_true.mp uniform n h)
      exact congrArg some (eq _ (List.getElem_mem hi)).symm
    · simp only [compact, if_neg uniform, readSlot]
      by_cases h : (a :: tail).length = 1
      · have hz : i = 0 := by omega
        simp [hz]
      · rw [if_neg h]

def frequency (n key : Nat) (xs : List Nat) :=
  ((List.range n).map (readSlot xs)).count (some key)

def Histogram : Prop := ∀ (xs : List Nat) key,
  frequency xs.length key (compact xs) = frequency xs.length key xs

theorem counts : Histogram := by
  intro xs key
  have same : (List.range xs.length).map (readSlot (compact xs)) =
      (List.range xs.length).map (readSlot xs) := by
    apply List.map_congr_left
    intro i hi
    have bound := List.mem_range.mp hi
    rw [unchanged xs i bound]
    unfold readSlot
    split
    · have hz : i = 0 := by omega
      rw [hz]
    · rfl
  unfold frequency
  rw [same]

def admitColumn (cells bytes size : Nat) : Bool :=
  decide (size = bytes ∨ size = cells * bytes)

def Shape : Prop := ∀ cells bytes size, 0 < cells → 0 < bytes → admitColumn cells bytes size = true →
  0 < size ∧ size ≤ cells * bytes ∧ size % bytes = 0

theorem shape : Shape := by
  intro cells bytes size hc hb ok
  have bound : bytes ≤ cells * bytes := by simpa using Nat.mul_le_mul_right bytes hc
  simp only [admitColumn, decide_eq_true_eq] at ok
  rcases ok with rfl|rfl
  · simp [bound, hb]
  · simp [Nat.mul_pos hc hb]

abbrev Blocks := Nat → List Nat

def put (b : Blocks) (t : Nat) (xs : List Nat) : Blocks :=
  fun j => if t = j then compact xs else b j

def Published : Prop := ∀ b t xs i, i < xs.length → readSlot (put b t xs t) i = xs[i]?

theorem published : Published := by
  intro b t xs i hi
  simpa [put] using unchanged xs i hi

def Untouched : Prop := ∀ b t xs j, t ≠ j → put b t xs j = b j

theorem untouched : Untouched := by
  intro b t xs j h
  simp [put, h]

def scratch (n lower upper : Nat) :=
  if lower * upper ≤ n then lower * upper * 4 else n * 6

def Budget : Prop := ∀ n lower upper, scratch n lower upper ≤ n * 6

theorem budget : Budget := by
  intro n l u
  unfold scratch
  split <;> omega

def ranking (version cached : Nat) (size : Bool) : Nat × Bool :=
  if size then (version, cached != version) else (cached, false)

def Current : Prop := ∀ v c,
  (ranking v c true).1 = v ∧
  ((ranking v c true).2 = true ↔ c ≠ v) ∧
  ranking v c false = (c, false) ∧
  ranking v (ranking v c true).1 true = (v, false) ∧
  ranking (v + 1) (ranking v c true).1 true = (v + 1, true)

theorem current : Current := by
  intro v c
  simp [ranking]

structure Pool where
  nextSlot : Nat
  place : Nat → Option Nat

def assign (pool : Pool) (tile : Nat) : Pool × Nat :=
  match pool.place tile with
  | some atSlot => (pool, atSlot)
  | none => (⟨pool.nextSlot + 1, fun i => if i = tile then some pool.nextSlot else pool.place i⟩, pool.nextSlot)

def Stable : Prop := ∀ p t,
  let result := assign p t
  result.1.place t = some result.2 ∧ assign result.1 t = result ∧
  ∀ j, j ≠ t → result.1.place j = p.place j

theorem stable : Stable := by
  intro p t
  cases h : p.place t with
  | some x => simp [assign, h]
  | none =>
    simp [assign, h]
    intro j hj
    simp [hj]

def Fresh : Prop := ∀ p t, p.place t = none →
  (∀ j a, p.place j = some a → a < p.nextSlot) →
  (assign p t).1.nextSlot = p.nextSlot + 1 ∧
  ∀ j, p.place j ≠ some (assign p t).2

theorem fresh : Fresh := by
  intro p t h bound
  simp only [assign, h]
  refine ⟨True.intro, ?_⟩
  intro j incorrect
  exact Nat.lt_irrefl _ (bound j _ incorrect)

def origin (side across index : Nat) :=
  (index % across * side, index / across * side)

def space (side across slots : Nat) :=
  (slots * side, ((slots + across - 1) / across) * side)

def Contained : Prop := ∀ s a n i x y, 0 < a → i < n → x < s → y < s →
  (origin s a i).1 + x < (space s a n).1 ∧
  (origin s a i).2 + y < (space s a n).2

theorem contained : Contained := by
  intro s a n i x y ha hi hx hy
  have col : i % a < n := Nat.lt_of_le_of_lt (Nat.mod_le i a) hi
  have row : i / a + 1 ≤ (n + a - 1) / a := by
    apply (Nat.le_div_iff_mul_le ha).mpr
    rw [Nat.succ_mul]
    have := Nat.div_mul_le_self i a
    omega
  have cell (u v d : Nat) (pos : u < v) (small : d < s) : u*s + d < v*s := by
    calc u*s + d < u*s + s := Nat.add_lt_add_left small _
      _ = (u+1)*s := (Nat.succ_mul _ _).symm
      _ ≤ v*s := Nat.mul_le_mul_right _ pos
  exact ⟨cell _ _ _ col hx, cell _ _ _ row hy⟩

end Tiles

open Lean Tiles in
elab "auditTiles" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``bounded, ``Bounded, [``stride, ``offset]),
    (``unchanged, ``RoundTrip, [``compact, ``readSlot]),
    (``counts, ``Histogram, [``frequency, ``readSlot, ``compact]),
    (``shape, ``Shape, [``admitColumn]),
    (``published, ``Published, [``put, ``compact]),
    (``untouched, ``Untouched, [``put]),
    (``budget, ``Budget, [``scratch]),
    (``stable, ``Stable, [``assign]), (``fresh, ``Fresh, [``assign]),
    (``contained, ``Contained, [``Tiles.origin, ``space]),
    (``Tiles.current, ``Tiles.Current, [``ranking])]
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

open Tiles in
def main : IO Unit := do
  IO.eprintln auditTiles
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let mut b : Blocks := fun _ => []
    let mut version := 1
    let mut cached := 0
    let mut pool : Pool := ⟨0, fun _ => none⟩
    for event in line.trim.splitOn " " do
      let some args := (event.splitOn ",").mapM String.toNat? | throw (IO.userError "TILES_INPUT")
      match args with
      | [0,s,h,w,y,x] =>
        IO.println s!"g {stride s h y} {stride s w x} {offset s w y x}"
      | [1,n,u,z] => IO.println s!"v {(admitColumn n u z).toNat}"
      | 2 :: side :: t :: i :: data =>
        if !data.isEmpty then b := put b t data
        let flag := fun n => (!(b n).isEmpty).toNat
        let hits := frequency side 4 (b 0) + frequency 2 4 (b 1)
        IO.println s!"s {hits} {flag 0 + flag 1} {(b t).length} {(readSlot (b t) i).getD 0} {(readSlot (b (1-t)) 0).getD 0}"
      | [3,n,l,u] => IO.println s!"m {scratch n l u}"
      | [4,i] =>
        let r := assign pool i
        pool := r.1
        IO.println s!"a {r.2} {pool.nextSlot}"
      | [5,s,a,n,i,w,h] =>
        let xy := origin s a i
        let dims := space s a n
        IO.println s!"p {xy.1} {xy.2} {min w dims.1} {min h dims.2}"
      | [6,write,size] =>
        version := version + write
        let response := ranking version cached (size == 1)
        cached := response.1
        IO.println s!"r {version} {response.1} {response.2.toNat}"
      | _ => throw (IO.userError "TILES_EVENT")
