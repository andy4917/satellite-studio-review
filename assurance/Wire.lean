import Lean

namespace Wire

abbrev Units := List Nat
abbrev Chunks := List Units

def ascii (parts : Chunks) : Bool :=
  parts.all fun part => part.all (fun b => decide (b < 128))

def Direct : Prop := ∀ parts, ascii parts = true ↔ ∀ b ∈ parts.flatten, b < 128

theorem classification : Direct := by
  intro parts
  simp [ascii, List.mem_flatten]
  grind

def directWrite (head : Units) (parts : Chunks) : Units := parts.foldl (· ++ ·) head

theorem concatenate (head : Units) (parts : Chunks) :
    directWrite head parts = head ++ parts.flatten := by
  induction parts generalizing head with
  | nil => simp [directWrite]
  | cons a t ih =>
    change directWrite (head ++ a) t = _
    rw [ih]
    simp

def frame (head : Units) (parts : Chunks) (decoded : Units) :=
  if ascii parts then directWrite head parts else head ++ decoded

def PreservesMessage : Prop := ∀ head parts decoded,
  ((∀ b ∈ parts.flatten, b < 128) → decoded = parts.flatten) →
  frame head parts decoded = head ++ decoded

theorem intact : PreservesMessage := by
  intro head parts decoded agree
  unfold frame
  split
  next valid => rw [concatenate, agree ((classification parts).mp valid)]
  next => rfl

def capacity (count size : Nat) :=
  if count + size ≤ 2147483647 then some (count + size) else none

def CheckedLength : Prop := ∀ (head : Units) (parts : Chunks),
    (capacity head.length parts.flatten.length = some (directWrite head parts).length ↔
      head.length + parts.flatten.length ≤ 2147483647) ∧
    (capacity head.length parts.flatten.length = none ↔ 2147483647 < head.length + parts.flatten.length)

theorem space : CheckedLength := by
  intro head parts
  simp [capacity, concatenate]

end Wire

open Lean Wire in
elab "auditWire" : term => do
  let env ← getEnv
  let mut findings := #[]
  let required := [
    (``classification, ``Direct, [``ascii]),
    (``intact, ``PreservesMessage, [``ascii, ``frame, ``directWrite]),
    (``space, ``CheckedLength, [``capacity])]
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

open Wire

def symbols : List (Units × Units) :=
  [([], []), ([0],[0]), ([65],[65]), ([127],[127]), ([92,117,48,48,55,70],[92,117,48,48,55,70]),
   ([195,169],[233]), ([234,176,128],[44032]), ([240,159,155,176],[55357,57072])]

def emit (head : Units) (items : List (Units × Units)) : IO Unit := do
  let parts := items.map Prod.fst
  let decoded := (items.map Prod.snd).flatten
  let result := frame head parts decoded
  let path := if ascii parts then "A " else "U "
  IO.println (path ++ String.intercalate " " (result.map toString))

def main : IO Unit := do
  IO.eprintln auditWire
  for p in [0,1,12,2147483647] do
    for n in [0,1,2147483635,2147483646,2147483647,2147483648,4294967296] do
      IO.println (toString ((capacity p n).map toString |>.getD "overflow"))
  for head in [[76,49,9],[76,50,49,52,55,52,56,51,54,52,55,9]] do
    for a in symbols do for b in symbols do for c in symbols do
      emit head [a,b,c]
  let mut seed := 4917
  for _ in [:128] do
    let mut items := []
    for _ in [:128] do
      seed := seed * 48271 % 2147483647
      items := symbols[seed % 8]! :: items
    emit [76,54,9] items.reverse
