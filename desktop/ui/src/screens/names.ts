export type Traits = Record<string, string>
export interface Named { id: string; name: string; traits: Traits; spare?: string }

const split = (entries: Named[], by: (entry: Named) => string) => [...Map.groupBy(entries, by).values()]

export function distinguish(entries: Named[]): Map<string, string[]> {
  const found = new Map<string, string[]>()
  for (const same of split(entries, ({ name }) => name)) {
    const differs = [...new Set(same.flatMap(({ traits }) => Object.keys(traits)))].filter((key) => split(same, ({ traits }) => traits[key] ?? '').length > 1)
    for (const alike of split(same, ({ traits }) => JSON.stringify(differs.map((key) => traits[key] ?? '')))) {
      const apart = split(alike, ({ spare }) => spare ?? '').length > 1
      for (const { id, traits, spare } of alike) found.set(id, [...differs.map((key) => traits[key]), apart && spare].filter((part) => !!part) as string[])
    }
  }
  return found
}
