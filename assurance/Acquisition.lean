import Lean

namespace Orders

inductive State where
  | unknown | accepted | rejected
  deriving DecidableEq, Repr

def mayPost (approved sameOwner quote current covered duplicate : Bool) : Bool :=
  approved && sameOwner && quote && current && covered && !duplicate

def resolve (s : State) (confirmed denied : Bool) : State :=
  match s, confirmed, denied with
  | .unknown, true, false => .accepted
  | .unknown, false, true => .rejected
  | _, _, _ => s

def reserved (s : State) (terminal : Bool) : Bool :=
  match s with
  | .unknown => true
  | .accepted => !terminal
  | .rejected => false

def canAppend (kept expected first last total : Int) (sameEntity : Bool) : Bool :=
  sameEntity && decide (0 < kept) && decide (kept < expected) &&
    decide (expected = total) && decide (first = kept) && decide (last = expected - 1)

def Approval : Prop := ∀ a o q c b d, mayPost a o q c b d = true ↔
  a = true ∧ o = true ∧ q = true ∧ c = true ∧ b = true ∧ d = false

theorem approval : Approval := by
  intro a o q c b d
  simp [mayPost, and_assoc]

def Reservation : Prop :=
  (∀ x y t, reserved (resolve .unknown x y) t = false ↔
    (x = false ∧ y = true) ∨ (x = true ∧ y = false ∧ t = true)) ∧
  ∀ x y, resolve .accepted x y = .accepted ∧ resolve .rejected x y = .rejected

theorem reservation : Reservation := by
  constructor
  · intro x y t
    cases x <;> cases y <;> cases t <;> simp [reserved, resolve]
  · intro x y
    cases x <;> cases y <;> exact ⟨rfl, rfl⟩

def Recovery : Prop :=
  (∀ (events : List (Bool × Bool)), (∀ e ∈ events, e.1 = e.2) →
     events.foldl (fun s e => resolve s e.1 e.2) .unknown = .unknown) ∧
  (mayPost true true true true true false = true ∧
    resolve .unknown true false = .accepted ∧ reserved .accepted false = true)

theorem recovery : Recovery := by
  constructor
  · intro events
    induction events with
    | nil => intro; rfl
    | cons e rest ih =>
      intro a
      have same := a e (List.mem_cons_self)
      have next : resolve .unknown e.1 e.2 = .unknown := by
        rw [same]; cases e.2 <;> rfl
      rw [List.foldl_cons, next]
      exact ih (fun x hx => a x (List.mem_cons_of_mem e hx))
  · exact ⟨rfl, rfl, rfl⟩

def ByteRange : Prop :=
  (∀ k n f l t s, canAppend k n f l t s = true →
    s = true ∧ 0 < k ∧ k ≤ l ∧ k = f ∧ l + 1 = n ∧ t = n ∧ k + (l - f + 1) = n) ∧
  (∀ k n : Int, 0 < k → k < n → canAppend k n k (n - 1) n true = true)

theorem byteRange : ByteRange := by
  constructor
  · intro k n f l t s h
    simp only [canAppend, Bool.and_eq_true, decide_eq_true_eq] at h
    exact ⟨h.1.1.1.1.1, by omega, by omega, by omega, by omega, by omega, by omega⟩
  · intro k n positive less; simp [canAppend, positive, less]

def grant (allowed identity scope unchanged current : Bool) : Bool :=
  allowed && identity && scope && unchanged && current

def disclose (peer live sameProject included : Bool) : Bool :=
  peer && live && sameProject && included

def ShareScope : Prop := ∀ a i s u c p l r w,
  disclose p (l && grant a i s u c) r w = true ↔
    p = true ∧ l = true ∧ a = true ∧ i = true ∧ s = true ∧
    u = true ∧ c = true ∧ r = true ∧ w = true

theorem shareScope : ShareScope := by
  intro a i s u c p l r w
  simp [grant, disclose, and_assoc]

end Orders

open Lean Orders in
elab "auditAcquisition" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``approval, ``Approval, [``mayPost]),
    (``reservation, ``Reservation, [``Orders.resolve, ``reserved]),
    (``recovery, ``Recovery, [``Orders.resolve, ``reserved, ``mayPost]),
    (``byteRange, ``ByteRange, [``canAppend]),
    (``shareScope, ``ShareScope, [``Orders.grant, ``disclose])]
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

open Orders
private def bit (n shift : Nat) : Bool := n.testBit shift
private def flag (b : Bool) := if b then "1" else "0"
private def number : State → Nat | .unknown => 0 | .accepted => 1 | .rejected => 2

private def replay (initial : State) (events : List Nat) : IO Unit := do
  let mut s := initial
  for e in events do
    let next := Orders.resolve s (bit e 0) (bit e 1)
    IO.println s!"R {number s} {e} {number next} {flag (reserved next (bit e 2))}"
    s := next

def main : IO Unit := do
  IO.eprintln auditAcquisition
  for i in [:64] do
    let ok := mayPost (bit i 0) (bit i 1) (bit i 2) (bit i 3) (bit i 4) (bit i 5)
    IO.println s!"A {i} {flag ok}"
  let mut seed := 7093451
  for s in [State.unknown, .accepted, .rejected] do
    for a in [:8] do for b in [:8] do for c in [:8] do replay s [a, b, c]
    for _ in [:12] do
      let mut events := []
      for _ in [:256] do
        seed := seed * 48271 % 2147483647
        events := (seed % 8) :: events
      replay s events.reverse
  let limits : List Int := [-9223372036854775808, -1, 0, 1, 2, 3, 9223372036854775806, 9223372036854775807]
  for k in limits do for n in limits do
    for f in [k, 0, 1] do for l in [n, n - 1, 0, 1] do for t in [n, 0] do
      if l < -9223372036854775808 then continue
      for s in [false, true] do
        IO.println s!"B {k} {n} {f} {l} {t} {flag s} {flag (canAppend k n f l t s)}"
  for i in [:512] do
    let allow := grant (bit i 0) (bit i 1) (bit i 2) (bit i 3) (bit i 4)
    let read := disclose (bit i 5) (bit i 6 && allow) (bit i 7) (bit i 8)
    IO.println s!"C {i} {flag allow} {flag read}"
