import Lean

/- Post-filter integer metres. NA covers values already excluded by a raster mask.
   Connectivity also applies at the public sample boundary, even without an offset. -/
namespace Desk

inductive Link where
  | Unknown | Connected | Missing | Disconnected | NotApplicable
  deriving Repr, DecidableEq

def read (link : Link) (v : Option Int) :=
  match link with | .Missing | .Disconnected => none | _ => v
def offset (on : Bool) (a b : Option Int) :=
  if on then a.bind fun x => b.map (x - ·) else a
def adjust (point date : Bool) (x p y r : Option Int) :=
  offset date (offset point x p) (offset point y r)
def cell (s t : Link) (point date : Bool) (x p y r : Option Int) :=
  adjust point date (read s x) (read t p) (read s y) (read t r)

def Available (n : Link) (v : Option Int) := n ≠ .Missing ∧ n ≠ .Disconnected ∧ v.isSome = true
def Domain : Prop := ∀ s t b d x p y r,
  (cell s t b d x p y r).isSome = true ↔
    (Available s x ∧ (b = true → Available t p)) ∧ (d = true → Available s y ∧ (b = true → Available t r))
theorem support : Domain := by
  have present (n v) : (read n v).isSome = true ↔ Available n v := by cases n <;> simp [Available, read]
  have use (b u v) : (offset b u v).isSome = true ↔ u.isSome = true ∧ (b = true → v.isSome = true) := by
    cases b <;> cases u <;> cases v <;> simp [offset]
  simp only [Domain, cell, adjust, use, present, iff_self, implies_true]

-- A successful adjustment uses no default for a required observation (Domain).
def Amount : Prop :=
  (∀ n x, n ≠ .Missing → n ≠ .Disconnected → read n x = x) ∧
  ∀ b d x p y r z, adjust b d x p y r = some z →
  z = x.getD 0 - (if b then p.getD 0 else 0) - (if d then y.getD 0 - (if b then r.getD 0 else 0) else 0)
theorem subtraction : Amount := by
  constructor
  · intro n x; cases n <;> simp [read]
  intro b d x p y r z
  cases b <;> cases d <;> cases x <;> cases p <;> cases y <;> cases r <;> simp [adjust, offset, eq_comm]

inductive Source where | Current | Changed | Unavailable deriving Repr, DecidableEq
inductive Review where
  | Ready | NeedsReview | NoObservations | EarlierSettings | SourceChanged | SourceUnavailable
  deriving Repr, DecidableEq

def review (observed caution : Bool) (source : Source) (same : Bool) : Review :=
  match source, same, observed, caution with
  | .Unavailable, _, _, _ => .SourceUnavailable
  | .Changed, _, _, _ => .SourceChanged
  | _, false, _, _ => .EarlierSettings
  | _, _, false, _ => .NoObservations
  | _, _, _, true => .NeedsReview
  | _, _, _, _ => .Ready
def accepts (a : Review) := a == .Ready || a == .NeedsReview

def Approval : Prop := ∀ o w s m, let a := review o w s m
  (accepts a = true ↔ s = .Current ∧ m ∧ o) ∧
  (accepts a = true → a = if w then .NeedsReview else .Ready) ∧
  (a = .NoObservations ↔ s = .Current ∧ m ∧ ¬o) ∧ (a = .EarlierSettings ↔ s = .Current ∧ ¬m) ∧
  (a = .SourceChanged ↔ s = .Changed) ∧ (a = .SourceUnavailable ↔ s = .Unavailable)
theorem admission : Approval := by
  intro o w s m
  cases s <;> cases m <;> cases o <;> cases w <;> decide

inductive Fault where | none | cancelled | error deriving Repr, DecidableEq
inductive EndState where | Successful | Dismissed | Failed deriving Repr, DecidableEq

def finish (stop : Bool) (fault : Fault) (outputs : Bool) : EndState :=
  match fault, stop, outputs with
  | .error, _, _ => .Failed
  | _, true, _ => .Dismissed
  | .none, _, true => .Successful
  | _, _, _ => .Failed
def publishes (a : EndState) := a == .Successful

def Publication : Prop := ∀ c f h, let a := finish c f h
  (publishes a = true ↔ a = .Successful) ∧ (a = .Successful ↔ ¬c ∧ f = .none ∧ h) ∧
  (a = .Dismissed ↔ c ∧ f ≠ .error) ∧ (f = .error → a = .Failed)
theorem release : Publication := by
  intro c f h
  cases c <;> cases f <;> cases h <;> decide

inductive Gate where | None | Mask | Coherence deriving Repr, DecidableEq
inductive Reason where
  | Observed | MaskExcluded | CoherenceExcluded | NetworkMissing | NetworkDisconnected
  | ReferenceUnavailable | NoObservation | InsufficientObservations
  deriving Repr, DecidableEq

def explain (visible : Bool) (gate : Gate) (link : Link) (raw samples : Bool) : Reason :=
  if visible then .Observed else
  match gate with
  | .Mask => .MaskExcluded
  | .Coherence => .CoherenceExcluded
  | .None => match link with
    | .Missing => .NetworkMissing
    | .Disconnected => .NetworkDisconnected
    | _ => if raw then .ReferenceUnavailable else
           if samples then .InsufficientObservations else .NoObservation

def Attribution : Prop := ∀ v g n r s,
  let a := explain v g n r s
  let usable := ¬v ∧ g = .None ∧ n ≠ .Missing ∧ n ≠ .Disconnected
  (a = .Observed ↔ v) ∧ (a = .MaskExcluded ↔ ¬v ∧ g = .Mask) ∧
  (a = .CoherenceExcluded ↔ ¬v ∧ g = .Coherence) ∧
  (a = .NetworkMissing ↔ ¬v ∧ g = .None ∧ n = .Missing) ∧
  (a = .NetworkDisconnected ↔ ¬v ∧ g = .None ∧ n = .Disconnected) ∧
  (a = .ReferenceUnavailable ↔ usable ∧ r) ∧
  (a = .NoObservation ↔ usable ∧ ¬r ∧ ¬s) ∧
  (a = .InsufficientObservations ↔ usable ∧ ¬r ∧ s)

theorem reasons : Attribution := by
  intro v g n r s
  cases v <;> cases g <;> cases n <;> cases r <;> cases s <;> decide

-- A window includes its first cell and excludes its end. The machine subtraction
-- is reached only when the length is positive and at most the dimension.
def within (start length limit : Int) : Bool :=
  decide (0 ≤ start ∧ 0 < length ∧ length ≤ limit ∧ start ≤ limit - length)

def Containment : Prop := ∀ start length limit : Int, limit ≤ 2147483647 →
  (within start length limit = true ↔ 0 ≤ start ∧ 0 < length ∧ start + length ≤ limit) ∧
  (0 < length → length ≤ limit → 0 ≤ limit - length ∧ limit - length ≤ 2147483647) ∧
  (within start length limit = true → 0 < start + length ∧ start + length ≤ 2147483647)

theorem bounds : Containment := by
  intro start length limit h
  simp only [within, decide_eq_true_eq]
  omega

-- A profile is a set of requested cells, never the bounding box of the path.
def adjacent (row col height width y x : Int) : Bool :=
  decide (height = 1 ∧ row = y ∧ col + width = x)

def RowExtension : Prop := ∀ row col height width y x limit : Int,
  within col width limit → 0 ≤ x → x < limit → limit ≤ 2147483647 →
  adjacent row col height width y x →
  height = 1 ∧ row = y ∧ within col (width + 1) limit ∧ width + 1 ≤ 2147483647 ∧
  ∀ i : Int, (col ≤ i ∧ i < col + (width + 1)) ↔ (col ≤ i ∧ i < col + width) ∨ i = x
theorem extendRow : RowExtension := by
  simp only [RowExtension, within, adjacent, decide_eq_true_eq]
  intros
  refine ⟨by omega, by omega, by omega, by omega, ?_⟩
  intro i
  omega

-- A rejected mask or coherence value replaces the observation by NA before
-- referencing. No date or point adjustment can turn it into a measurement.
def skipFit (g : Gate) (n : Link) : Bool :=
  decide (g ≠ .None ∨ n = .Missing ∨ n = .Disconnected)
def NoFit : Prop := ∀ g n, skipFit g n = true ↔
  ∀ t b d x p y r, cell n t b d (if g = .None then x else none) p y r = none
theorem excluded : NoFit := by
  intro g n
  constructor
  · intro h t b d x p y r
    cases g <;> cases n <;> simp_all [skipFit, cell, read, adjust, offset]
  · intro h
    specialize h .Connected false false (some 0) none none none
    cases g <;> cases n <;> simp_all [skipFit, cell, read, adjust, offset]

-- The previous budget is valid only for the same open stack. A miss rechecks
-- the graph against the new budget before recording it.
def covers (prior : Option Nat) (room : Nat) : Bool :=
  prior.any (fun n => decide (n ≤ room))

def BudgetSafety : Prop := ∀ prior room,
  covers prior room = true ↔
    ∃ bound, prior = some bound ∧ ∀ need : Nat, need ≤ bound → need ≤ room

theorem reuse : BudgetSafety := by
  intro prior room
  cases prior with
  | none => simp [covers]
  | some n =>
    simp only [covers, Option.any, decide_eq_true_eq, Option.some.injEq]
    exact ⟨fun h => ⟨n, rfl, fun _ lower => Nat.le_trans lower h⟩,
      fun ⟨_, eq, fits⟩ => fits n (Nat.le_of_eq eq)⟩

-- The end of a block is a cut in a half-open interval of addressable cells.
def extent (a left cap align : Nat) : Nat :=
  if left ≤ cap then left else
  let cut := a + cap - (a + cap) % align
  if a < cut then cut - a else cap

def Progress : Prop := ∀ a left cap align : Nat,
  0 < left → 0 < cap → 0 < align → a + left ≤ 2147483647 →
  let n := extent a left cap align
  0 < n ∧ n ≤ cap ∧ n ≤ left ∧ (n = left ↔ left ≤ cap) ∧
  a + n ≤ 2147483647 ∧ left - n < left ∧ a + n + (left - n) = a + left
theorem advance : Progress := by
  intro a left cap align h c _ bounded
  dsimp only [extent]
  split <;> first | omega | split <;> omega

def versionMatches (wanted : Option Nat) (current : Nat) : Bool :=
  match wanted with | none => true | some n => decide (n = current)

def VersionConsistency : Prop :=
  (∀ v, versionMatches none v = true ∧ versionMatches (some v) v = true) ∧
  ∀ v a b, versionMatches (some v) a = true → versionMatches (some v) b = true → a = b

theorem sameVersion : VersionConsistency := by
  constructor
  · intro v; exact ⟨rfl, decide_eq_true (Eq.refl v)⟩
  · intro v a b ha hb
    exact (of_decide_eq_true ha : v = a).symm.trans (of_decide_eq_true hb)

def withinLimit (velocity : Bool) (cells : Nat) : Bool :=
  decide (cells ≤ 536870912 / (if velocity then 29 else 21))

def OutputBudget : Prop := ∀ v cells,
  withinLimit v cells = true ↔ cells * (if v then 29 else 21) ≤ 536870912

theorem capacity : OutputBudget := by
  intro v cells
  cases v <;> simp only [withinLimit, decide_eq_true_eq] <;>
    apply Nat.le_div_iff_mul_le <;> decide

end Desk

-- Compare the kernel declaration against the named proposition. Inspect every local
-- dependency in its type and proof, and the axioms of the full transitive closure.
open Lean Desk in
elab "reviewLaws" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``support, ``Domain, [``cell, ``Desk.read, ``adjust, ``offset, ``Available]),
    (``subtraction, ``Amount, [``Desk.read, ``adjust, ``offset]),
    (``admission, ``Approval, [``review, ``accepts]),
    (``release, ``Publication, [``finish, ``publishes]),
    (``reasons, ``Attribution, [``explain]),
    (``bounds, ``Containment, [``within]),
    (``extendRow, ``RowExtension, [``adjacent, ``within]),
    (``excluded, ``NoFit, [``skipFit, ``cell, ``Desk.read, ``adjust, ``offset]),
    (``reuse, ``BudgetSafety, [``covers]),
    (``advance, ``Progress, [``extent]),
    (``sameVersion, ``VersionConsistency, [``versionMatches]),
    (``capacity, ``OutputBudget, [``withinLimit])]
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

open Desk
private def tag [Repr α] (value : α) := ((reprStr value).splitOn ".").getLast!
private def digit (b : Bool) := if b then "1" else "0"
private def number (x : Option Int) := (x.map toString).getD "NA"
private def emit (fields : List String) := IO.println (String.intercalate "\t" fields)

private def walk (start size limit edge : Nat) : IO Unit := do
  let mut a := start
  let mut seed := 1219827
  for _ in [:size] do
    if a == start + size then break
    seed := (seed * 48271) % 2147483647
    let cap := if limit == 0 then seed % 31 + 1 else limit
    let align := if edge == 0 then seed / 31 % 37 + 1 else edge
    let left := start + size - a
    let n := extent a left cap align
    emit ("tile" :: [a, left, cap, align, n, a + n, left - n].map toString)
    a := a + n

private def budgets (entries : List Nat) : IO Unit := do
  let mut prior : Option Nat := none
  for room in entries do
    let hit := covers prior room
    if !hit then prior := some room
    emit ["budget", toString room, digit hit, toString (prior.getD 0)]

def main : IO Unit := do
  IO.eprintln reviewLaws
  let flags := [false, true]
  let links : List Link := [.Unknown, .Connected, .Missing, .Disconnected, .NotApplicable]
  let values : List (Option Int) := [none, some (-1), some 0, some 2]
  let pairs := values.flatMap fun x => values.map fun p => (x, p)
  for s in links do for t in links do
    for b in flags do for d in flags do
      let head := ["cell", tag s, tag t, digit b, digit d]
      for (x, p) in pairs do for (y, r) in pairs do
        emit (head ++ [x, p, y, r, cell s t b d x p y r].map number)
  for o in flags do for w in flags do
    for s in [Source.Current, .Changed, .Unavailable] do for m in flags do
      let a := review o w s m
      emit ["study", digit o, digit w, tag s, digit m, tag a, digit (accepts a)]
  for c in flags do for f in [Fault.none, .cancelled, .error] do for h in flags do
    let a := finish c f h
    emit ["finish", digit c, tag f, digit h, tag a, digit (publishes a)]
  for v in flags do for g in [Gate.None, .Mask, .Coherence] do for n in links do
    for r in flags do for s in flags do
      emit ["reason", digit v, tag g, tag n, digit r, digit s, tag (explain v g n r s)]
  let positions : List Int := [-2147483648, -1, 0, 1, 2, 3, 4, 5, 2147483646, 2147483647]
  for start in positions do for length in positions do for limit in positions do
    emit ["axis", toString start, toString length, toString limit, digit (within start length limit)]
  for col in positions do for width in [1, 2, 4096] do for x in positions do
    for row in [0, 1] do for height in [1, 2] do
      emit ["row", toString row, toString col, toString height, toString width, toString x,
        digit (adjacent row col height width 0 x)]
  for gate in [Gate.None, .Mask, .Coherence] do for link in links do
    emit ["skip", tag gate, tag link, digit (skipFit gate link)]
  let limits : List Nat := [0, 1, 536870912, 9223372036854775807]
  for a in limits do for b in limits do for c in limits do budgets [a,b,c]
  let mut seed := 102721
  for _ in [:32] do
    let mut trace := []
    for _ in [:128] do
      seed := seed * 48271 % 2147483647
      trace := (seed % 536870913) :: trace
    budgets trace.reverse
  for size in [1:7] do for start in [0, 3, 2147483647 - size] do
    for cap in [1:5] do for align in [1:5] do walk start size cap align
  walk (2147483647 - 65536) 65536 0 0
  let versions : List (Option Nat) := [none, some 0, some 1, some 2]
  for want in versions do for actual in [:3] do
    emit ["version", (want.map toString).getD "NA", toString actual, digit (versionMatches want actual)]
  let mut state := 1207009
  for _ in [:4096] do
    state := (state * 48271) % 2147483647
    let want := versions[state % 4]!
    let actual := state / 4 % 3
    emit ["version", (want.map toString).getD "NA", toString actual, digit (versionMatches want actual)]
  for velocity in flags do
    for n in [1,18512789,18512790,18512791,20000000,25565280,25565281,25565282,2147483647] do
      emit ["capacity", digit velocity, toString n, digit (withinLimit velocity n)]
