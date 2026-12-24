import Lean

namespace Spatial

def encloses (valid centre sides corners repair : Bool) :=
  valid && !centre && sides && (corners || repair)

def Enclosure := ∀ valid centre sides corners repair : Bool,
  encloses valid centre sides corners repair = true ↔
    valid = true ∧ centre = false ∧ sides = true ∧ (corners = true ∨ repair = true)

theorem enclosure : Enclosure := by
  intro v c s k r
  simp [encloses, and_assoc]

def assign (closed : Bool) (old next : Nat) : Nat × Nat :=
  if closed then (if old = 0 then (next, next+1) else (old,next)) else (0,next)

def Identity := ∀ c : Bool, ∀ old next : Nat, old < next →
  let (id, following) := assign c old next
  id < following ∧ next ≤ following ∧ following ≤ next + 1 ∧
  (id > 0 ↔ c = true) ∧ (id = next ↔ c = true ∧ old = 0) ∧
  (c = true → old ≠ 0 → id = old)

theorem identity : Identity := by
  intro c old next bound
  cases c <;> by_cases h : old = 0 <;> simp [assign,h] <;> omega

def rankTwice (ahead count : Nat) := 2 * ahead + count + 1

def RelativeRank := ∀ ahead ties total : Nat, 0 < ties → ahead + ties ≤ total →
  let value := rankTwice ahead ties
  2 ≤ value ∧ value ≤ 2*total ∧ value = (ahead+1) + (ahead+ties) ∧
  (value = 2*total ↔ ties = 1 ∧ ahead+1 = total)

theorem tiedRank : RelativeRank := by
  intro a t n positive valid
  dsimp [rankTwice]
  omega

def squared (square : Bool) (x y : Nat) := if square then max (x*x) (y*y) else x*x+y*y
def band (square : Bool) (x y inner outer : Nat) :=
  let d := squared square x y
  decide (inner*inner < d ∧ d ≤ outer*outer)

def Neighbour := ∀ square : Bool, ∀ x y inner outer : Nat,
  (band square x y inner outer = band square y x inner outer) ∧
  (band square 0 0 inner outer = false) ∧
  (band square x y inner outer = true ↔
     inner*inner < squared square x y ∧ squared square x y ≤ outer*outer)

theorem neighbours : Neighbour := by
  intro square x y i r
  cases square <;> simp [band, squared, Nat.max_comm, Nat.add_comm]

def hit (threshold : Int) (v : Option Int) := v.any (fun x => decide (x < threshold))

def first (t : Int) : List (Option Int) → Option Nat
  | [] => none
  | v::rest => if hit t v then some 0 else (first t rest).map Nat.succ

def Crossing := ∀ t xs n, first t xs = some n →
  hit t (xs[n]?.join) = true ∧ ∀ i, i < n → hit t (xs[i]?.join) = false

theorem earliest : Crossing := by
  intro t xs
  induction xs with
  | nil => simp [first]
  | cons v rest ih =>
    intro n found
    cases h : hit t v with
    | true =>
      simp [first, h] at found
      subst n
      simp [h]
    | false =>
      simp [first, h] at found
      obtain ⟨j, previous, rfl⟩ := found
      have proof := ih j previous
      constructor
      · simpa using proof.left
      · intro i lower
        cases i with
        | zero => simpa using h
        | succ q => simpa using proof.right q (by omega)

def NoneBelow := ∀ t xs, first t xs = none ↔ ∀ x ∈ xs, hit t x = false

theorem absent : NoneBelow := by
  intro t xs
  induction xs with
  | nil => simp [first]
  | cons x ys ih =>
    cases h : hit t x <;> simp [first,h,ih]

def cells (h w k : Nat) := (1 + (h-1) / k) * (1 + (w-1) / k)

def search (h w budget lo hi : Nat) : Nat :=
  if lo < hi then
    let mid := lo + (hi-lo) / 2
    if cells h w mid ≤ budget then search h w budget lo mid
    else search h w budget (mid+1) hi
  else lo
termination_by hi-lo
decreasing_by all_goals omega

private theorem shrinking {h w a b : Nat} (positive : 0 < a) (ordered : a ≤ b) :
    cells h w b ≤ cells h w a := by
  exact Nat.mul_le_mul (Nat.add_le_add_left (Nat.div_le_div_left ordered positive) 1)
    (Nat.add_le_add_left (Nat.div_le_div_left ordered positive) 1)

private theorem least (h w budget lo hi : Nat) : 0 < lo → lo ≤ hi → cells h w hi ≤ budget →
    let k := search h w budget lo hi
    lo ≤ k ∧ k ≤ hi ∧ cells h w k ≤ budget ∧ ∀ i, lo ≤ i → i < k → budget < cells h w i := by
  induction lo, hi using search.induct h w budget with
  | case1 lo hi lt mid fits ih =>
    intro pos bound _
    have step : search h w budget lo hi = search h w budget lo mid := by
      rw [search.eq_1 h w budget lo hi, if_pos lt]
      exact if_pos fits
    simp only [step]
    obtain ⟨a,b,c,d⟩ := ih pos (by dsimp [mid]; omega) fits
    exact ⟨a, Nat.le_trans b (by dsimp [mid]; omega), c, d⟩
  | case2 lo hi lt mid no ih =>
    intro pos bound fits
    have step : search h w budget lo hi = search h w budget (mid+1) hi := by
      rw [search.eq_1 h w budget lo hi, if_pos lt]
      exact if_neg no
    simp only [step]
    obtain ⟨a,b,c,d⟩ := ih (by omega) (by dsimp [mid]; omega) fits
    refine ⟨Nat.le_trans (by dsimp [mid]; omega) a,b,c,?_⟩
    intro i first second
    by_cases lower : i ≤ mid
    · exact Nat.lt_of_lt_of_le (Nat.lt_of_not_le no) (shrinking (by omega) lower)
    · exact d i (by omega) second
  | case3 lo hi stop =>
    intro pos bound useful
    have eq : lo = hi := by omega
    subst hi
    simp [search.eq_1 h w budget lo lo, useful]
    intros; omega

def SampleBudget := ∀ h w b : Nat, 0 < h → 0 < w → 0 < b →
    let k := search h w b 1 (max h w)
    1 ≤ k ∧ k ≤ max h w ∧ cells h w k ≤ b ∧ ∀ i, 1 ≤ i → i < k → b < cells h w i

theorem sampled : SampleBudget := by
  intro h w b hp wp bp
  have a : h - 1 < max h w := by omega
  have c : w - 1 < max h w := by omega
  apply least h w b 1 (max h w) (by decide) (by omega)
  simp [cells,Nat.div_eq_of_lt a,Nat.div_eq_of_lt c]
  omega

def face (a b c gap : Bool) := !gap && a && b && c
def SurfaceSupport := ∀ a b c g : Bool, face a b c g = true ↔
    g = false ∧ a = true ∧ b = true ∧ c = true
theorem noHole : SurfaceSupport := by
  intro a b c g
  simp [face, and_assoc]

inductive Mode | auto | colour | components | lift deriving DecidableEq

def resolve (available rate vector pair : Bool) (request : Mode) : Option Mode :=
  let mode := if request = .auto then
    if vector && !rate then Mode.components else Mode.colour
    else request
  if mode ≠ .colour ∧ (!available || rate) then none
  else if mode = .components ∧ !vector then none
  else if mode = .lift ∧ pair then none
  else some mode

def DisplaySafety := (∀ a v p m, resolve a true v p m = none ∨ resolve a true v p m = some .colour) ∧
  (∀ p m, resolve true false false p m ≠ some .components) ∧
  (∀ vector pair, resolve true false vector pair .auto ≠ none) ∧
  resolve true false true true .auto = some .components
theorem rateSafe : DisplaySafety := by
  refine ⟨?_,?_,?_,rfl⟩
  · intro a v p m; cases m <;> simp [resolve]
  · intro p m; cases m <;> simp [resolve]
  · intro v p; cases v <;> simp [resolve]

def adjust (mode : Mode) (x z dx dz heightScale motionScale : Int) :=
  (x + if mode = .components then dx * motionScale else 0,
   z * heightScale + if mode = .components ∨ mode = .lift then dz * motionScale else 0)

def IndependentScale :=
  (∀ x z dx dz h, adjust .components x z dx dz h 0 = (x,z*h)) ∧
  (∀ x z dx dz h m, adjust .colour x z dx dz h m = (x,z*h)) ∧
  (∀ x z dx dz h m, adjust .lift x z dx dz h m = (x,z*h + dz*m)) ∧
  (∀ x z dx dz h m, adjust .components x z dx dz h m = (x + dx*m,z*h + dz*m))

theorem scales : IndependentScale := by simp [IndependentScale,adjust]

def extent (width lo hi : Nat) := (lo / width, hi / width + 1)

def RowCoverage := ∀ w h lo hi i : Nat, 0 < w → lo ≤ i → i ≤ hi → hi < h * w →
  let bounds := extent w lo hi
  bounds.1 * w ≤ i ∧ i < bounds.2 * w ∧ bounds.2 ≤ h ∧
    bounds.1 * w + (i - bounds.1 * w) = i

theorem rowCoverage : RowCoverage := by
  intro w h lo hi i hw _ _ hh
  dsimp [extent]
  have a := Nat.div_mul_le_self lo w
  have b : hi / w < h := (Nat.div_lt_iff_lt_mul hw).mpr hh
  have c : hi < (hi / w + 1) * w :=
    (Nat.div_lt_iff_lt_mul hw).mp (Nat.lt_succ_self _)
  omega

def skip (n start stop : Nat) (active : List Nat) : Bool :=
  decide (start ≤ stop ∧ stop ≤ n) && active.all fun i => decide (i < start ∨ stop ≤ i)

def NoDroppedCell := ∀ n a b active, skip n a b active = true ↔
  a ≤ b ∧ b ≤ n ∧ ∀ i ∈ active, ¬(a ≤ i ∧ i < b)

theorem noDroppedCell : NoDroppedCell := by
  intro n a b active
  simp only [skip, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, and_assoc]
  have h : ∀ i : Nat, (i < a ∨ b ≤ i) ↔ ¬(a ≤ i ∧ i < b) := by intro i; omega
  simp only [h]

end Spatial

open Lean Spatial in
elab "assertSpatial" : term => do
  let env ← getEnv
  let required := [
    (``enclosure, ``Enclosure, [``encloses]),
    (``identity, ``Identity, [``assign]),
    (``tiedRank, ``RelativeRank, [``rankTwice]),
    (``neighbours, ``Neighbour, [``band, ``squared]),
    (``earliest, ``Crossing, [``first, ``hit]),
    (``absent, ``NoneBelow, [``first, ``hit]),
    (``sampled, ``SampleBudget, [``Spatial.search, ``cells]),
    (``noHole, ``SurfaceSupport, [``face]),
    (``rateSafe, ``DisplaySafety, [``resolve]),
    (``scales, ``IndependentScale, [``adjust]),
    (``rowCoverage, ``RowCoverage, [``extent]),
    (``noDroppedCell, ``NoDroppedCell, [``skip])]
  let mut findings := #[]
  for (proof, law, core) in required do
    let some (.thmInfo info) := env.checked.get.find? proof | throwError "missing {proof}"
    unless info.type == mkConst law do throwError "{proof} must prove {law}"
    let audit := (((CollectAxioms.collect proof).run env).run {}).2
    unless core.all audit.visited.contains do throwError "missing dependency of {proof}"
    for n in audit.visited.toList.filter (fun n => (env.getModuleIdxFor? n).isNone) do
      let some decl := env.checked.get.find? n | throwError "missing declaration {n}"
      if decl.isUnsafe || (Compiler.getImplementedBy? env n).isSome || isExtern env n then
        throwError "non-kernel replacement for {n}"
    unless audit.axioms.all #[``Quot.sound, ``Classical.choice, ``propext].contains do
      throwError "unexpected axioms {audit.axioms}"
    findings := findings.push s!"{proof} {law} {core} {audit.axioms}"
  return mkStrLit (String.intercalate "\n" findings.toList)

open Spatial

private def out (fields : List Nat) := IO.println (String.intercalate " " (fields.map toString))

private def region (mask : Nat) (valid repair : Bool) (old next : Nat) : IO (Nat × Nat) := do
  let sides := [1,3,5,7].all (fun i => mask.testBit i)
  let corners := [0,2,6,8].filter (fun i => !mask.testBit i)
  let closed := encloses valid (mask.testBit 4) sides corners.isEmpty repair
  let (id,following) := assign closed old next
  out [mask, id, following, if closed && repair then corners.length else 0]
  return (id,following)

private def trace (actions : List Nat) : IO Unit := do
  let mut mask := 495
  let mut id := 1
  let mut next := 2
  for action in actions do
    let i := [0,1,4][action / 2]!
    let paint := action % 2 == 1
    if mask.testBit i != paint then
      mask := if paint then mask + 2^i else mask - 2^i
    let pair ← region mask true false id next
    id := pair.1
    next := pair.2

private def asNumber (digit : Nat) : Option Int :=
  if digit == 4 then none else some (Int.ofNat digit - 2)

private def ordinal (xs : List Nat) (ascending : Bool) (v : Nat) : Nat :=
  if v == 4 then 0 else
  let ahead := xs.countP (fun z => if ascending then z < v else v < z)
  rankTwice ahead (xs.count v)

private def modeId : Mode → Nat
  | .auto => 0 | .colour => 1 | .components => 2 | .lift => 3

private def terrainChecks : IO Unit := do
  for h in [1:9] do for w in [1:9] do for b in [1:17] do
    out [h,w,b,Spatial.search h w b 1 (max h w)]
  let limits := [1,511,65536,2147483647]
  for h in limits do for w in limits do for b in [1,4096,1000000] do
    out [h,w,b,Spatial.search h w b 1 (max h w)]
  for code in [:16] do
    let ok := face (code.testBit 0) (code.testBit 1) (code.testBit 2) (code.testBit 3)
    out [code,if ok then 1 else 0]
  for kind in [:5] do for rate in [false,true] do
    if kind != 0 || !rate then
      for m in [Mode.auto,.colour,.components,.lift] do
        let result := resolve (kind != 0) rate (kind >= 2) (kind == 4) m
        out [kind, if rate then 1 else 0, modeId m, (result.map modeId).getD 4]
  let values : List Int := [-2,0,4]
  let scales : List Int := [0,1,3]
  for m in [Mode.colour,.components,.lift] do
    for z in [-3,0,7] do for dx in values do for dz in values do
      for h in scales do for d in scales do
        let (x,y) := adjust m 0 z dx dz h d
        IO.println s!"{modeId m} {z} {dx} {dz} {h} {d} {x} {y}"

def main : IO Unit := do
  IO.eprintln assertSpatial
  for mask in [:512] do for valid in [false,true] do for repair in [false,true] do
    discard <| region mask valid repair 0 1
  for i in [:6] do for j in [:6] do for k in [:6] do trace [i,j,k]
  let mut seed := 84321
  for _ in [:16] do
    let mut sequence := []
    for _ in [:256] do
      seed := seed * 48271 % 2147483647
      sequence := (seed % 6) :: sequence
    trace sequence.reverse
  for code in [:625] do
    let digits := [code%5, (code/5)%5, (code/25)%5, code/125]
    let good := digits.filter (· != 4)
    for ascending in [false,true] do
      out (code :: good.length :: digits.map (ordinal good ascending))
    out [code, (first 0 (digits.map asNumber)).getD 4]
  for square in [false,true] do for x in [:6] do for y in [:6] do
    for inner in [:5] do for outer in [1:7] do
      out [if square then 1 else 0, x, y, inner, outer, if band square x y inner outer then 1 else 0]
  terrainChecks
  let mut rng := 19121
  for k in [:4608] do
    rng := rng * 48271 % 2147483647
    let n := if k < 512 then 9 else 64
    let bits := if k < 512 then k else rng * 2147483647 + k
    let active := (List.range n).filter bits.testBit
    let w := if n == 9 then 3 else 2 ^ (k % 7)
    let (top,stop) := if active.isEmpty then (0,n/w) else
      extent w active.head! active.getLast!
    let a := (bits / 4) % (n+2)
    let b := (bits / 128) % (n+2)
    out [k,w,top,stop,a,b,if skip n a b active then 1 else 0]
