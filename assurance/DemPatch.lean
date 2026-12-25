import Lean

namespace DemPatch

structure Axis where
  lo : Nat
  hi : Nat
  deriving Inhabited

def bucket (i : Nat) := i / 255
def interval (k : Nat) (a : Axis) := k * 255 ≤ a.lo ∧ a.lo ≤ a.hi ∧ a.hi ≤ k * 255 + 255
def length (a : Axis) := a.hi - a.lo + 1
def inside (a : Axis) (i : Nat) := a.lo ≤ i ∧ i ≤ a.hi
def grow (a b : Axis) : Axis := ⟨min a.lo b.lo, max a.hi b.hi⟩
def offset (r c : Axis) (y x : Nat) := (y - r.lo) * length c + (x - c.lo)

def Bounds : Prop :=
  ∀ i edge, edge ≤ 1 → interval (bucket i) ⟨i, i + edge⟩ ∧ length ⟨i, i + edge⟩ ≤ 256

theorem bounded : Bounds := by
  intro i edge h
  simp [bucket, interval, length]
  omega

def Contains : Prop :=
  ∀ k a b, interval k a → interval k b →
    interval k (grow a b) ∧ ∀ i, (inside a i ∨ inside b i) → inside (grow a b) i

theorem preserved : Contains := by
  intro k a b ha hb
  simp only [interval, inside, grow] at *
  constructor
  · omega
  · intro i h
    omega

def ReadLimit : Prop :=
  ∀ y x r c, interval (bucket y) r → interval (bucket x) c → length r * length c ≤ 65536

theorem capacity : ReadLimit := by
  intro y x r c hr hc
  have hy : length r ≤ 256 := by unfold length; unfold interval at hr; omega
  have hx : length c ≤ 256 := by unfold length; unfold interval at hc; omega
  exact Nat.mul_le_mul hy hx

def Within : Prop :=
  ∀ r c y x, inside r y → inside c x → offset r c y x < length r * length c

theorem address : Within := by
  intro r c y x hy hx
  have a : x - c.lo < length c := by unfold inside at hx; unfold length; omega
  have b : y - r.lo + 1 ≤ length r := by unfold inside at hy; unfold length; omega
  calc
    offset r c y x < (y - r.lo) * length c + length c := Nat.add_lt_add_left a _
    _ = (y - r.lo + 1) * length c := by rw [Nat.add_mul, Nat.one_mul]
    _ ≤ length r * length c := Nat.mul_le_mul_right _ b

def separate (cells count : Nat) := decide (cells > count * 1024)
def cost (cells count gathered : Nat) := if separate cells count then gathered else cells
def WorkBound : Prop :=
  ∀ cells count gathered, gathered ≤ 4 * count → cost cells count gathered ≤ 1024 * count

theorem boundedWork : WorkBound := by
  intro cells count gathered h
  unfold cost separate
  split <;> simp_all <;> omega

def extent (odd : Bool) : Nat := if odd then 2 else 1
def footprint (p : Bool × Bool) := extent p.1 * extent p.2
def packed (ps : List (Bool × Bool)) := (ps.map footprint).sum

theorem four (ps : List (Bool × Bool)) : packed ps ≤ 4 * ps.length := by
  induction ps with
  | nil => simp [packed]
  | cons p rest ih =>
    have h : footprint p ≤ 4 := by
      rcases p with ⟨a,b⟩
      cases a <;> cases b <;> decide
    simp only [packed, List.map_cons, List.sum_cons, List.length_cons] at *
    omega

def GatherLimit : Prop :=
  ∀ (before after : List (Bool × Bool)) p, (before ++ p :: after).length ≤ 256 →
    packed before + footprint p ≤ packed (before ++ p :: after) ∧
      packed (before ++ p :: after) ≤ 1024

theorem fits : GatherLimit := by
  intro before after p h
  have bound := four (before ++ p :: after)
  constructor
  · simp [packed]
  · omega

end DemPatch

open Lean DemPatch in
elab "auditDemPatch" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``bounded, ``Bounds, [``bucket, ``interval, ``length]),
    (``preserved, ``Contains, [``inside, ``grow]),
    (``capacity, ``ReadLimit, [``length, ``bucket, ``interval]),
    (``address, ``Within, [``offset, ``inside, ``length]),
    (``boundedWork, ``WorkBound, [``separate, ``cost]),
    (``fits, ``GatherLimit, [``extent, ``footprint, ``packed])]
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
    findings := findings.push s!"{proof} proves {law} using {core} with axioms {audit.axioms}"
  return mkStrLit (String.intercalate "\n" findings.toList)

open DemPatch

def play (inputs : List (Nat × Nat)) : IO Unit := do
  let mut entries : Std.HashMap (Nat × Nat) (Axis × Axis × Nat × Nat) := {}
  let mut i := 0
  for (y,x) in inputs do
    let key := (bucket (y/2), bucket (x/2))
    let r : Axis := ⟨y/2,(y+1)/2⟩
    let c : Axis := ⟨x/2,(x+1)/2⟩
    let (pr,pc,previous,count) := entries.getD key (r,c,0,0)
    let v := grow pr r
    let u := grow pc c
    entries := entries.insert key (v,u,i+1,count+1)
    IO.println s!"{key.1} {key.2} {previous} {i+1} {v.lo} {u.lo} {length v} {length u} {separate (length v * length u) (count+1)}"
    i := i + 1

def main : IO Unit := do
  IO.eprintln auditDemPatch
  let points := [(0,0),(509,0),(510,0),(0,509),(509,509),(510,510),(1020,1021),(4294967292,4294967291)]
  for a in points do for b in points do for c in points do play [a,b,c]
  play [(0,0),(62,126),(0,0),(509,509)]
  play [(0,0),(64,126)]
  let mut seed := 4917
  for _ in [:16] do
    let mut steps := []
    for _ in [:512] do
      seed := seed * 48271 % 2147483647
      let y := seed % 2150
      seed := seed * 48271 % 2147483647
      steps := (y, seed % 2150) :: steps
    play steps.reverse
