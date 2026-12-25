import Lean

namespace PlaneBlock

def grow (prior count limit : Nat) :=
  if count ≤ prior then prior else max count (min limit (prior * 2))

def Capacity : Prop :=
  ∀ prior count limit, prior ≤ limit → count ≤ limit →
    count ≤ grow prior count limit ∧ grow prior count limit ≤ limit ∧
    (grow prior count limit = prior ↔ count ≤ prior)

theorem buffer : Capacity := by
  intro prior count limit hp hc
  unfold grow
  split <;> omega

def offset (width y x : Nat) := y * width + x

def Bounded : Prop :=
  ∀ h w y x n, y < h → x + n ≤ w → offset w y x + n ≤ h * w

theorem address : Bounded := by
  intro h w y x n hy hx
  calc
    offset w y x + n = y * w + (x + n) := Nat.add_assoc _ _ _
    _ ≤ y * w + w := Nat.add_le_add_left hx _
    _ = (y + 1) * w := by rw [Nat.add_mul, Nat.one_mul]
    _ ≤ h * w := Nat.mul_le_mul_right w hy

def Injective : Prop :=
  ∀ w y x v u, x < w → u < w → offset w y x = offset w v u → y = v ∧ x = u

theorem unique : Injective := by
  intro w y x v u hx hu he
  have hy : y = v := by
    rcases Nat.lt_trichotomy y v with h | h | h
    · have bound := address v w y x 1 h hx
      unfold offset at he bound
      omega
    · exact h
    · have bound := address y w v u 1 h hu
      unfold offset at he bound
      omega
  subst v
  unfold offset at he
  omega

def left (start spanLen k : Nat) := max start (k * spanLen)
def right (stop spanLen k : Nat) := min stop ((k + 1) * spanLen)

def Intersection : Prop :=
  ∀ start stop size k, 0 < size → start < stop → start / size ≤ k → k ≤ (stop-1) / size →
    start ≤ left start size k ∧ left start size k < right stop size k ∧ right stop size k ≤ stop

theorem clipped : Intersection := by
  intro start stop size k hz good lo hi
  have h1 := (Nat.div_lt_iff_lt_mul hz).mp (show start / size < k + 1 by omega)
  have h2 := (Nat.le_div_iff_mul_le hz).mp hi
  have h3 : k * size < (k + 1) * size := by rw [Nat.add_mul, Nat.one_mul]; omega
  unfold left right
  omega

end PlaneBlock

open Lean PlaneBlock in
elab "auditPlaneBlock" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``buffer, ``Capacity, [``grow]),
    (``address, ``Bounded, [``offset]),
    (``unique, ``Injective, [``offset]),
    (``clipped, ``Intersection, [``left, ``right])]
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

open PlaneBlock

def play (limit : Nat) (sizes : List Nat) : IO Unit := do
  let mut prior := 0
  for n in sizes do
    let next := grow prior n limit
    IO.println s!"{prior} {n} {next}"
    prior := next

def readBlock (y x h w rows columns : Nat) : IO Unit := do
  for byIndex in [y / rows : (y+h-1) / rows + 1] do
    for bxIndex in [x / columns : (x+w-1) / columns + 1] do
      let col := left x columns bxIndex
      let n := right (x+w) columns bxIndex - col
      for r in [left y rows byIndex : right (y+h) rows byIndex] do
        IO.println s!"{r} {col} {offset w (r-y) (col-x)} {n}"

def main : IO Unit := do
  IO.eprintln auditPlaneBlock
  let sizes := [1, 2, 3, 65535, 65536, 65537, 262144]
  for a in sizes do for b in sizes do for c in sizes do play 262144 [a,b,c]
  let mut seed := 4917
  for limit in [1, 16, 255, 65535, 65536, 65537, 131072, 262144] do
    let mut calls := []
    for _ in [:512] do
      seed := seed * 48271 % 2147483647
      calls := (1 + seed % limit) :: calls
    play limit calls.reverse
  for y in [:2] do for x in [:2] do
    for h in [1:5] do for w in [1:5] do
      for rows in [1:5] do for cols in [1:5] do readBlock y x h w rows cols
  readBlock 2147483643 2147483640 4 7 3 5
  for _ in [:1024] do
    seed := seed * 48271 % 2147483647
    let y := seed % 8190
    let h := 1 + seed % 7
    let rows := 1 + seed % 17
    seed := seed * 48271 % 2147483647
    readBlock y (seed % 8190) h (1 + seed % 13) rows (1 + seed % 23)
