// scripts/contract.mjs 로 생성한다. 직접 고치지 않는다.
export const CONTRACT_SHA256 = 'c2396d26d25999e86d56ff7320d289eef315e55485d475fc468c22c3e7385aa1'

export type BoundaryRequest = {
  projectId: string
  jobId: string
  datasetId: string
  strokes: Array<{
    cells: Array<number>
    erase?: boolean
    brushSize?: number
    connect?: boolean
  }>
  parentJobId?: string | null
  repairDiagonals?: boolean
  names?: Record<string, string> | null
}

export type JobRecord = {
  schema: number
  projectId: string
  id: string
  process: string
  parameters: unknown
  status: "accepted" | "running" | "successful" | "failed" | "dismissed"
  createdUtc: string
  startedUtc: string | null
  finishedUtc: string | null
  progress: {
    stage: string
    message: string
    percent?: number | null
  }
  cancellationRequested: boolean
  outputs: Array<{
    name: string
    bytes: number
    sha256: string
  }>
  error: {
    code: string
    message: string
    retryable: boolean
    exitCode?: number | null
  } | null
}

export type CompareRequest = {
  projectId: string
  jobId: string
  datasetId: string
  gauges: Array<{
    id: string
    row: number
    column: number
    readings: Array<{
      date: string
      millimetres: number
    }>
  }>
  options: {
    surveyPositive: "up" | "down"
    incidenceDegrees?: number | null
    assumeZeroHorizontal?: boolean
    start?: string | null
    end?: string | null
    minimumPairs?: number
    alignment?: "observed" | "field" | "monthly" | "yearly" | "satellite"
    maximumGapDays?: number | null
    exclude?: Array<string> | null
    stations?: Array<string> | null
    detailedCsv?: boolean
  }
}

export type DecomposeRequest = {
  projectId: string
  jobId: string
  ascendingId: string
  descendingId: string
  options: {
    ascending: {
      incidenceDegrees: number
      azimuthDegrees: number
    }
    descending: {
      incidenceDegrees: number
      azimuthDegrees: number
    }
    referenceRow: number
    referenceColumn: number
    referenceDate: string
    assumeZeroNorth: boolean
    maximumCondition?: number
    margin?: number
  }
  period: {
    measure: "epoch" | "change" | "velocity"
    start?: string | null
    end?: string | null
    minimumSamples?: number
    exclude?: Array<string> | null
  }
}

export type MapRequest = {
  projectId: string
  jobId: string
  datasetId: string
  period: {
    measure: "epoch" | "change" | "velocity"
    start?: string | null
    end?: string | null
    minimumSamples?: number
    exclude?: Array<string> | null
  }
  moran?: {
    adjacency: "rook" | "queen"
    weights: "binary" | "rowStandardised"
  } | null
}

export type MoranRequest = {
  projectId: string
  jobId: string
  datasetId: string
  calendar: {
    start: string
    end: string
    period?: "annual" | "monthly" | "quarterly" | "weekly" | "observed" | "total"
    quantity?: "cumulative" | "change" | "rate" | "ols" | "stored"
    includePartial?: boolean
    maxGapDays?: number
    minimumSamples?: number
  }
  options: {
    radiiMeters: Array<number>
    shape?: "circle" | "square"
    bandMeters?: number | null
    threshold?: number
    permutations?: number
    seed?: number
    restricted?: boolean
    maxBytes?: number
  }
  index?: number
  boundaryJobId?: string | null
  blocks?: Array<number> | null
  sectors?: Array<number> | null
  conditions?: {
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    exclude?: Array<string> | null
  } | null
  survey?: {
    file: {
      path: string
      inputPositive?: "up" | "down" | null
      coordinatesPath?: string | null
    }
    sourceSha256: string
    coordinatesSha256?: string | null
    treatUnlabelledAsObserved?: boolean
  } | null
}

export type PlateRequest = {
  projectId: string
  jobId: string
  regionJobId: string
  options: {
    start: string
    end: string
    radiiMeters: Array<number>
    target?: "mean" | "median"
    coverage?: "cell" | "center"
    fixedCells?: Array<number> | null
    timeLimitSeconds?: number
    maxRelations?: number
    maxBytes?: number
    quantity?: "cumulative" | "change" | "rate" | "ols" | "stored"
    referenceDate?: string | null
    maxGapDays?: number
    minimumSamples?: number
  }
  moranJobId?: string | null
}

export type WindowRequest = {
  projectId: string
  datasetId: string
  period: {
    measure: "epoch" | "change" | "velocity"
    start?: string | null
    end?: string | null
    minimumSamples?: number
    exclude?: Array<string> | null
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  relativeTo?: {
    point?: {
      row: number
      column: number
    } | null
    date?: string | null
  } | null
}

export type MapPreview = {
  summary: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    component: string
    positiveDirection: string
    measure: "epoch" | "change" | "velocity"
    unit: string
    start: string
    end: string
    dates: Array<string>
    valid: number
    invalid: number
    minimum: number
    maximum: number
    mean: number
    network: {
      connected: number
      unknown: number
      missing: number
      disconnected: number
      notApplicable: number
    }
  } | null
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  values: Array<number | null>
  samples: Array<number>
  fitRmseMm: Array<number | null> | null
  network: Array<"unknown" | "connected" | "missing" | "disconnected" | "notApplicable">
  support: Array<"observed" | "maskExcluded" | "coherenceExcluded" | "networkMissing" | "networkDisconnected" | "referenceUnavailable" | "noObservation" | "insufficientObservations">
  isExample: boolean
}

export type PreviewBatchRequest = {
  projectId: string
  datasetId: string
  period: {
    measure: "epoch" | "change" | "velocity"
    start?: string | null
    end?: string | null
    minimumSamples?: number
    exclude?: Array<string> | null
  }
  windows: Array<{
    row: number
    column: number
    height: number
    width: number
  }>
  relativeTo?: {
    point?: {
      row: number
      column: number
    } | null
    date?: string | null
  } | null
}

export type MapPreviewList = Array<{
  summary: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    component: string
    positiveDirection: string
    measure: "epoch" | "change" | "velocity"
    unit: string
    start: string
    end: string
    dates: Array<string>
    valid: number
    invalid: number
    minimum: number
    maximum: number
    mean: number
    network: {
      connected: number
      unknown: number
      missing: number
      disconnected: number
      notApplicable: number
    }
  } | null
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  values: Array<number | null>
  samples: Array<number>
  fitRmseMm: Array<number | null> | null
  network: Array<"unknown" | "connected" | "missing" | "disconnected" | "notApplicable">
  support: Array<"observed" | "maskExcluded" | "coherenceExcluded" | "networkMissing" | "networkDisconnected" | "referenceUnavailable" | "noObservation" | "insufficientObservations">
  isExample: boolean
}>

export type RankRequest = {
  projectId: string
  jobId: string
  datasetId: string
  calendar: {
    start: string
    end: string
    period?: "annual" | "monthly" | "quarterly" | "weekly" | "observed" | "total"
    quantity?: "cumulative" | "change" | "rate" | "ols" | "stored"
    includePartial?: boolean
    maxGapDays?: number
    minimumSamples?: number
  }
  boundaryJobId?: string | null
  blocks?: Array<number> | null
  sectors?: Array<number> | null
  regionJobId?: string | null
  direction?: "descending" | "ascending"
  summary?: "median" | "mean"
  reverseSign?: boolean
  conditions?: {
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    exclude?: Array<string> | null
  } | null
  maxBytes?: number
}

export type RegionRequest = {
  projectId: string
  jobId: string
  datasetId: string
  options: {
    start: string
    end: string
    maxK?: number
    period?: "annual" | "monthly" | "quarterly" | "weekly" | "observed" | "total"
    network?: "cumulative" | "change" | "rate" | "ols" | "stored"
    cut?: "cumulative" | "change" | "rate" | "ols" | "stored"
    adjacency?: "rook" | "queen"
    objective?: "all" | "last"
    includePartial?: boolean
    maxGapDays?: number
    minimumSamples?: number
    maxBytes?: number
  }
  sectors?: Array<number> | null
  k?: number | null
  kByBlock?: Record<string, number> | null
  boundaryJobId?: string | null
  blocks?: Array<number> | null
  conditions?: {
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    exclude?: Array<string> | null
  } | null
}

export type SlopeRequest = {
  projectId: string
  jobId: string
  datasetId: string
  a?: {
    row: number
    column: number
  } | null
  b?: {
    row: number
    column: number
  } | null
  bounds?: {
    row: number
    column: number
    height: number
    width: number
  } | null
  direction?: "rows" | "rowsReverse" | "columns" | "columnsReverse" | null
  options?: {
    referenceDate?: string | null
    verticalOverHorizontal?: number
    distanceMeters?: number | null
    heightMeters?: number | null
    assumeVertical?: boolean
    incidenceDegrees?: number | null
    incidenceGridDegrees?: Array<number> | null
  } | null
  eastDatasetId?: string | null
  period?: {
    start?: string | null
    end?: string | null
    exclude?: Array<string> | null
  } | null
  incidence?: {
    path: string
    dataset?: string | null
    sourceVersion?: string | null
    unit?: string | null
  } | null
  sourceJobId?: string | null
  planId?: string | null
}

export type SpatialWindow = {
  projectId: string
  jobId: string
  window: {
    row: number
    column: number
    height: number
    width: number
  }
}

export type BoundaryTile = {
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  labels: Array<number>
}

export type CatalogAreaExport = {
  projectId: string
  jobId: string
  area: {
    areaId: string
    revision: number
  }
  products: Array<string>
}

export type Empty = Record<string, never>

export type CatalogAreaList = Array<{
  areaId: string
  revision: number
  name: string
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  rectangle: {
    west: number
    south: number
    east: number
    north: number
  } | null
}>

export type CatalogAreaKey = {
  areaId: string
  revision: number
}

export type CatalogArea = {
  areaId: string
  revision: number
  name: string
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  rectangle: {
    west: number
    south: number
    east: number
    north: number
  } | null
}

export type SaveCatalogArea = {
  areaId: string
  name: string
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  expectedRevision?: number
}

export type CatalogDownload = {
  projectId: string
  jobId: string
  accountId: string
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  sceneId: string
}

export type PlanInput = {
  scenes: Array<{
    id: string
    sceneName: string
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    acquired: string
    relativeOrbit: number | null
    direction: "ascending" | "descending" | null
    polarization: string | null
    beamMode: string | null
    footprintWkt: string
    frame?: number | null
    fullBurstId?: string | null
    temporalBaselineDays?: number | null
    perpendicularBaselineMetres?: number | null
    baselineReference?: string | null
    sizeBytes?: number | null
    platform?: string | null
    fileName?: string | null
    collectionName?: string | null
  }>
  criteria: {
    channel: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV"
    maxDays: number
    maxMetres: number
    requireOverlap?: boolean
  }
}

export type PairPlan = {
  pairs: Array<{
    referenceId: string
    secondaryId: string
    days: number
    metres: number
    overlap: boolean
    channel: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV"
  }>
  components: Array<Array<string>>
  isolated: Array<string>
  excluded: Array<{
    id: string
    reason: "duplicate" | "outsideDates" | "outsideArea" | "differentTrack" | "differentDirection" | "differentBeamMode" | "differentBurst" | "polarizationMismatch" | "missingBaseline" | "unsupportedProduct"
  }>
  rejected: {
    incompatible: number
    sameDay: number
    temporalLimit: number
    perpendicularLimit: number
    noOverlap: number
  }
  isConnected?: boolean
}

export type SbasRequest = {
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  reference: {
    id: string
    sceneName: string
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    acquired: string
    relativeOrbit: number | null
    direction: "ascending" | "descending" | null
    polarization: string | null
    beamMode: string | null
    footprintWkt: string
    frame?: number | null
    fullBurstId?: string | null
    temporalBaselineDays?: number | null
    perpendicularBaselineMetres?: number | null
    baselineReference?: string | null
    sizeBytes?: number | null
    platform?: string | null
    fileName?: string | null
    collectionName?: string | null
  }
  criteria: {
    channel: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV"
    maxDays: number
    maxMetres: number
    requireOverlap?: boolean
  }
}

export type SbasResult = {
  stackId: string
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  referenceId: string
  criteria: {
    channel: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV"
    maxDays: number
    maxMetres: number
    requireOverlap?: boolean
  }
  stack: {
    scenes: Array<{
      id: string
      sceneName: string
      product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
      acquired: string
      relativeOrbit: number | null
      direction: "ascending" | "descending" | null
      polarization: string | null
      beamMode: string | null
      footprintWkt: string
      frame?: number | null
      fullBurstId?: string | null
      temporalBaselineDays?: number | null
      perpendicularBaselineMetres?: number | null
      baselineReference?: string | null
      sizeBytes?: number | null
      platform?: string | null
      fileName?: string | null
      collectionName?: string | null
    }>
    excluded: Array<{
      id: string
      reason: "duplicate" | "outsideDates" | "outsideArea" | "differentTrack" | "differentDirection" | "differentBeamMode" | "differentBurst" | "polarizationMismatch" | "missingBaseline" | "unsupportedProduct"
    }>
    limited: boolean
    providerCount: number
  }
  network: {
    pairs: Array<{
      referenceId: string
      secondaryId: string
      days: number
      metres: number
      overlap: boolean
      channel: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV"
    }>
    components: Array<Array<string>>
    isolated: Array<string>
    excluded: Array<{
      id: string
      reason: "duplicate" | "outsideDates" | "outsideArea" | "differentTrack" | "differentDirection" | "differentBeamMode" | "differentBurst" | "polarizationMismatch" | "missingBaseline" | "unsupportedProduct"
    }>
    rejected: {
      incompatible: number
      sameDay: number
      temporalLimit: number
      perpendicularLimit: number
      noOverlap: number
    }
    isConnected?: boolean
  }
}

export type CatalogQuery = {
  product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
  area: string
  start: string
  end: string
  limit?: number
  relativeOrbit?: number | null
  direction?: "ascending" | "descending" | null
  polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
}

export type CatalogResult = {
  scenes: Array<{
    id: string
    sceneName: string
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    acquired: string
    relativeOrbit: number | null
    direction: "ascending" | "descending" | null
    polarization: string | null
    beamMode: string | null
    footprintWkt: string
    frame?: number | null
    fullBurstId?: string | null
    temporalBaselineDays?: number | null
    perpendicularBaselineMetres?: number | null
    baselineReference?: string | null
    sizeBytes?: number | null
    platform?: string | null
    fileName?: string | null
    collectionName?: string | null
  }>
  excluded: Array<{
    id: string
    reason: "duplicate" | "outsideDates" | "outsideArea" | "differentTrack" | "differentDirection" | "differentBeamMode" | "differentBurst" | "polarizationMismatch" | "missingBaseline" | "unsupportedProduct"
  }>
  limited: boolean
  providerCount: number
}

export type StackInput = {
  query: {
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    area: string
    start: string
    end: string
    limit?: number
    relativeOrbit?: number | null
    direction?: "ascending" | "descending" | null
    polarization?: "vv" | "vh" | "hh" | "hv" | "vV_VH" | "hH_HV" | null
  }
  reference: {
    id: string
    sceneName: string
    product: "sentinel1Slc" | "sentinel1Burst" | "nisarGunw" | "nisarSme2"
    acquired: string
    relativeOrbit: number | null
    direction: "ascending" | "descending" | null
    polarization: string | null
    beamMode: string | null
    footprintWkt: string
    frame?: number | null
    fullBurstId?: string | null
    temporalBaselineDays?: number | null
    perpendicularBaselineMetres?: number | null
    baselineReference?: string | null
    sizeBytes?: number | null
    platform?: string | null
    fileName?: string | null
    collectionName?: string | null
  }
}

export type AttachDataset = {
  projectId: string
  expectedRevision: number
  datasetId: string
  input: {
    path: string
    window?: {
      row: number
      column: number
      height: number
      width: number
    } | null
    maskPath?: string | null
    coherencePath?: string | null
    coherenceThreshold?: number | null
    dataset?: string
  }
}

export type Project = {
  schema: number
  id: string
  name: string
  createdUtc: string
  revision: number
  datasets: Array<{
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }>
}

export type DatasetKey = {
  projectId: string
  datasetId: string
}

export type GeoBounds = {
  west: number
  south: number
  east: number
  north: number
  crossesAntimeridian?: boolean
}

export type DatasetChange = {
  projectId: string
  expectedRevision: number
  datasetId: string
}

export type LocatePoint = {
  projectId: string
  datasetId: string
  longitude: number
  latitude: number
}

export type Location = {
  cell: {
    row?: number
    column?: number
  } | null
}

export type ProfileRequest = {
  projectId: string
  datasetId: string
  points: Array<{
    row: number
    column: number
  }>
  relativeTo?: {
    point?: {
      row: number
      column: number
    } | null
    date?: string | null
  } | null
}

export type PixelSeriesList = Array<{
  row: number
  column: number
  x: number
  y: number
  epsg: number
  component: string
  positiveDirection: string
  network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
  dates: Array<string>
  millimetres: Array<number | null>
}>

export type RelinkDataset = {
  projectId: string
  expectedRevision: number
  datasetId: string
  path: string
  maskPath?: string | null
  coherencePath?: string | null
}

export type ProjectKey = {
  projectId: string
}

export type DatasetList = Array<{
  id: string
  addedUtc: string
  input: {
    path: string
    window?: {
      row: number
      column: number
      height: number
      width: number
    } | null
    maskPath?: string | null
    coherencePath?: string | null
    coherenceThreshold?: number | null
    dataset?: string
  }
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  dates: Array<string>
  component: string
  positiveDirection: string
  sourceUnit: string
  reference: {
    date: string | null
    row: number | null
    column: number | null
    orbitDirection: string | null
  } | null
  sources: Array<{
    path: string
    size: number | null
    sha256: string | null
  }>
}>

export type Pixel = {
  projectId: string
  datasetId: string
  row: number
  column: number
}

export type PixelSeries = {
  row: number
  column: number
  x: number
  y: number
  epsg: number
  component: string
  positiveDirection: string
  network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
  dates: Array<string>
  millimetres: Array<number | null>
}

export type Dataset = {
  id: string
  addedUtc: string
  input: {
    path: string
    window?: {
      row: number
      column: number
      height: number
      width: number
    } | null
    maskPath?: string | null
    coherencePath?: string | null
    coherenceThreshold?: number | null
    dataset?: string
  }
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  dates: Array<string>
  component: string
  positiveDirection: string
  sourceUnit: string
  reference: {
    date: string | null
    row: number | null
    column: number | null
    orbitDirection: string | null
  } | null
  sources: Array<{
    path: string
    size: number | null
    sha256: string | null
  }>
}

export type FileInput = {
  path: string
}

export type DemInspection = {
  path: string
  sha256: string
  raster: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    unit: string
    description: string
    dataType: string
    hasNoData: boolean
    noDataValue: number | null
    bounds: {
      west: number
      south: number
      east: number
      north: number
      crossesAntimeridian?: boolean
    }
    sourceVersion: string
  }
}

export type GunwRun = {
  projectId: string
  jobId: string
  files: Array<string>
  fingerprint: string
  demFile: string
  demSha256: string
  area: {
    west: number
    south: number
    east: number
    north: number
  }
  ellipsoidConfirmed: boolean
  ionosphere?: boolean
  troposphere?: boolean
  tides?: boolean
  demError?: boolean
}

export type HyP3Inspection = {
  ready: boolean
  pairCount: number
  dates: Array<string>
  orbit: string | null
  width: number
  height: number
  fingerprint: string
  issues: Array<string>
}

export type HyP3Run = {
  projectId: string
  jobId: string
  inputDirectory: string
  fingerprint: string
  referencePixel?: {
    row: number
    column: number
  } | null
  referenceDate?: string | null
}

export type InspectNisar = {
  files: Array<string>
}

export type NisarInspection = {
  kind: string
  fileCount: number
  dates: Array<string>
  width: number
  height: number
  timeSeriesReady: boolean
  fingerprint: string
}

export type EngineInfo = {
  pythonVersion: string
  mintPyVersion: string
  gdalVersion: string
}

export type Sme2Run = {
  projectId: string
  jobId: string
  files: Array<string>
  fingerprint: string
  area?: {
    west: number
    south: number
    east: number
    north: number
  } | null
  qualityOnly?: boolean
}

export type GeoRasterInfo = {
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  unit: string
  description: string
  dataType: string
  hasNoData: boolean
  noDataValue: number | null
  bounds: {
    west: number
    south: number
    east: number
    north: number
    crossesAntimeridian?: boolean
  }
  sourceVersion: string
}

export type RasterRead = {
  path: string
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  sourceVersion?: string | null
}

export type GeoRasterTile = {
  source: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    unit: string
    description: string
    dataType: string
    hasNoData: boolean
    noDataValue: number | null
    bounds: {
      west: number
      south: number
      east: number
      north: number
      crossesAntimeridian?: boolean
    }
    sourceVersion: string
  }
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  values: Array<number | null>
}

export type Hyp3Account = {
  accountId: string
  applicationStatus: string
  remainingCredits: number
}

export type EarthdataLogin = {
  token: string
  method?: "bearer" | "asfSession"
}

export type Boolean = boolean

export type Hyp3Download = {
  projectId: string
  jobId: string
  accountId: string
  remoteJobId: string
  fileName: string
}

export type Hyp3History = {
  from?: string | null
  name?: string | null
}

export type Hyp3RemoteJobList = Array<{
  remoteJobId: string
  name: string | null
  jobType: string
  granules: Array<string>
  status: string
  submittedUtc: string
  expiresUtc: string | null
  credits: number | null
  identity: string
  files: Array<{
    fileName: string
    bytes: number
    available: boolean
  }>
}>

export type Hyp3ReceiptList = Array<{
  reviewId: string
  projectId: string
  name: string
  attemptedUtc: string
  fingerprint: string
  identities: Array<string>
  credits: number
  state: "unknown" | "accepted" | "rejected"
  remoteJobIds: Array<string>
}>

export type Hyp3ReviewRequest = {
  projectId: string
  accountId: string
  selections: Array<{
    pairs: Array<{
      stackId: string
      referenceId: string
      secondaryId: string
    }>
  }>
  options: {
    looks?: string
    applyWaterMask?: boolean
    includeGeometry?: boolean
    includeLosDisplacement?: boolean
    includeDisplacementMaps?: boolean
    includeWrappedPhase?: boolean
    phaseFilter?: number
  }
}

export type Hyp3Review = {
  reviewId: string
  projectId: string
  accountId: string
  name: string
  jobs: Array<{
    plan: {
      jobType: string
      reference: Array<string>
      secondary: Array<string>
      options: {
        looks?: string
        applyWaterMask?: boolean
        includeGeometry?: boolean
        includeLosDisplacement?: boolean
        includeDisplacementMaps?: boolean
        includeWrappedPhase?: boolean
        phaseFilter?: number
      }
    }
    credits: number
  }>
  credits: number
  remainingCredits: number
  validUntil: string
  fingerprint: string
}

export type Hyp3JobKey = {
  remoteJobId: string
}

export type Hyp3RemoteJob = {
  remoteJobId: string
  name: string | null
  jobType: string
  granules: Array<string>
  status: string
  submittedUtc: string
  expiresUtc: string | null
  credits: number | null
  identity: string
  files: Array<{
    fileName: string
    bytes: number
    available: boolean
  }>
}

export type Hyp3Approval = {
  reviewId: string
  projectId: string
  accountId: string
  jobCount: number
  credits: number
  fingerprint: string
  authorizeCredits: boolean
}

export type Hyp3Receipt = {
  reviewId: string
  projectId: string
  name: string
  attemptedUtc: string
  fingerprint: string
  identities: Array<string>
  credits: number
  state: "unknown" | "accepted" | "rejected"
  remoteJobIds: Array<string>
}

export type JobKey = {
  projectId: string
  jobId: string
}

export type JobIndex = {
  jobs: Array<{
    schema: number
    projectId: string
    id: string
    process: string
    parameters: unknown
    status: "accepted" | "running" | "successful" | "failed" | "dismissed"
    createdUtc: string
    startedUtc: string | null
    finishedUtc: string | null
    progress: {
      stage: string
      message: string
      percent?: number | null
    }
    cancellationRequested: boolean
    outputs: Array<{
      name: string
      bytes: number
      sha256: string
    }>
    error: {
      code: string
      message: string
      retryable: boolean
      exitCode?: number | null
    } | null
  }>
  unreadableJobs: Array<{
    id: string
    error: {
      code: string
      message: string
      retryable: boolean
      exitCode?: number | null
    }
  }>
}

export type Results = {
  job: {
    schema: number
    projectId: string
    id: string
    process: string
    parameters: unknown
    status: "accepted" | "running" | "successful" | "failed" | "dismissed"
    createdUtc: string
    startedUtc: string | null
    finishedUtc: string | null
    progress: {
      stage: string
      message: string
      percent?: number | null
    }
    cancellationRequested: boolean
    outputs: Array<{
      name: string
      bytes: number
      sha256: string
    }>
    error: {
      code: string
      message: string
      retryable: boolean
      exitCode?: number | null
    } | null
  }
  products: Array<{
    artifact: {
      name: string
      bytes: number
      sha256: string
    }
    path: string
  }>
}

export type NeighbourRequest = {
  projectId: string
  jobId: string
  center: {
    row: number
    column: number
  }
  radiusMeters: number
  window: {
    row: number
    column: number
    height: number
    width: number
  }
}

export type NeighbourTile = {
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  centerValue: number
  values: Array<number | null>
  status: Array<"outside" | "center" | "used" | "excluded" | "missing">
}

export type CopyProject = {
  projectId: string
  expectedRevision: number
  newProjectId: string
  name: string
}

export type CreateProject = {
  projectId: string
  name: string
}

export type ProjectChange = {
  projectId: string
  expectedRevision: number
}

export type ProjectSummary = {
  id: string
  name: string
  createdUtc: string
  revision: number
  datasetCount: number
}

export type ImportProject = {
  projectId: string
  name: string
  datasetId: string
  input: {
    path: string
    window?: {
      row: number
      column: number
      height: number
      width: number
    } | null
    maskPath?: string | null
    coherencePath?: string | null
    coherenceThreshold?: number | null
    dataset?: string
  }
}

export type ProjectIndex = {
  projects: Array<{
    id: string
    name: string
    createdUtc: string
    revision: number
    datasetCount: number
  }>
  unreadable: Array<string>
}

export type ProjectDetail = {
  project: {
    schema: number
    id: string
    name: string
    createdUtc: string
    revision: number
    datasets: Array<{
      id: string
      addedUtc: string
      input: {
        path: string
        window?: {
          row: number
          column: number
          height: number
          width: number
        } | null
        maskPath?: string | null
        coherencePath?: string | null
        coherenceThreshold?: number | null
        dataset?: string
      }
      grid: {
        height: number
        width: number
        epsg: number
        xFirst: number
        yFirst: number
        xStep: number
        yStep: number
      }
      dates: Array<string>
      component: string
      positiveDirection: string
      sourceUnit: string
      reference: {
        date: string | null
        row: number | null
        column: number | null
        orbitDirection: string | null
      } | null
      sources: Array<{
        path: string
        size: number | null
        sha256: string | null
      }>
    }>
  }
  jobs: Array<{
    schema: number
    projectId: string
    id: string
    process: string
    parameters: unknown
    status: "accepted" | "running" | "successful" | "failed" | "dismissed"
    createdUtc: string
    startedUtc: string | null
    finishedUtc: string | null
    progress: {
      stage: string
      message: string
      percent?: number | null
    }
    cancellationRequested: boolean
    outputs: Array<{
      name: string
      bytes: number
      sha256: string
    }>
    error: {
      code: string
      message: string
      retryable: boolean
      exitCode?: number | null
    } | null
  }>
  unreadableJobs: Array<{
    id: string
    error: {
      code: string
      message: string
      retryable: boolean
      exitCode?: number | null
    }
  }>
}

export type RecoverProject = {
  projectId: string
  version: string
}

export type RecoveryResult = {
  project: {
    schema: number
    id: string
    name: string
    createdUtc: string
    revision: number
    datasets: Array<{
      id: string
      addedUtc: string
      input: {
        path: string
        window?: {
          row: number
          column: number
          height: number
          width: number
        } | null
        maskPath?: string | null
        coherencePath?: string | null
        coherenceThreshold?: number | null
        dataset?: string
      }
      grid: {
        height: number
        width: number
        epsg: number
        xFirst: number
        yFirst: number
        xStep: number
        yStep: number
      }
      dates: Array<string>
      component: string
      positiveDirection: string
      sourceUnit: string
      reference: {
        date: string | null
        row: number | null
        column: number | null
        orbitDirection: string | null
      } | null
      sources: Array<{
        path: string
        size: number | null
        sha256: string | null
      }>
    }>
  }
  preservedFile: string | null
}

export type RecoveryCandidate = {
  snapshot: {
    id: string
    name: string
    createdUtc: string
    revision: number
    datasetCount: number
  }
  version: string
}

export type RemovedItems = {
  projects: Array<{
    project: {
      id: string
      name: string
      createdUtc: string
      revision: number
      datasetCount: number
    }
    removedUtc: string | null
    cancelledImport: boolean
  }>
  unreadable: Array<string>
}

export type RenameProject = {
  projectId: string
  expectedRevision: number
  name: string
}

export type RankWindow = {
  projectId: string
  jobId: string
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  index?: number | null
}

export type RankTile = {
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  index: number | null
  percentages: Array<number | null>
  values: Array<number | null> | null
  counts: Array<number>
}

export type ScalarBand = {
  path: string
  dataset?: string | null
  sourceVersion?: string | null
  unit?: string | null
}

export type ScalarInfo = {
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  unit: string | null
  version: string
  dataset: string | null
}

export type BandSelection = {
  band: {
    path: string
    dataset?: string | null
    sourceVersion?: string | null
    unit?: string | null
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
}

export type ScalarTile = {
  source: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    unit: string | null
    version: string
    dataset: string | null
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  values: Array<number | null>
}

export type InspectRaster = {
  path: string
  dataset?: string
}

export type RasterInfo = {
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  dates: Array<string>
  dataset: string
  datasets: Array<string>
  component: string
  sourceUnit: string
  reference?: {
    date: string | null
    row: number | null
    column: number | null
    orbitDirection: string | null
  } | null
  positiveDirection?: string | null
}

export type VelocityInput = {
  path: string
  row?: number | null
  column?: number | null
  maskPath?: string | null
  coherencePath?: string | null
  coherenceThreshold?: number | null
}

export type VelocityReport = {
  grid: {
    height: number
    width: number
    epsg: number | null
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
    xUnit: string | null
    yUnit: string | null
  }
  sourceUnit: string
  unit: string
  component: string
  positiveDirection: string
  declaredReference: {
    date: string | null
    row: number | null
    column: number | null
    orbitDirection: string | null
  } | null
  start: string | null
  end: string | null
  numericCells: number
  zeroCells: number
  noDataCells: number
  filteredCells: number
  minimum: number | null
  maximum: number | null
  mean: number | null
  hasSourceStd: boolean
  hasMask: boolean
  coherenceThreshold: number | null
  point: {
    row: number
    column: number
    status: "numeric" | "noData" | "filtered"
    millimetresPerYear: number | null
    sourceStdMillimetresPerYear: number | null
    temporalCoherence: number | null
  } | null
  sources: Array<{
    path: string
    size: number | null
    sha256: string | null
  }>
}

export type VelocityWindowsRequest = {
  input: {
    path: string
    row?: number | null
    column?: number | null
    maskPath?: string | null
    coherencePath?: string | null
    coherenceThreshold?: number | null
  }
  sources: Array<{
    path: string
    size: number | null
    sha256: string | null
  }>
  windows: Array<{
    row: number
    column: number
    height: number
    width: number
  }>
}

export type VelocityTileList = Array<{
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  values: Array<number | null>
  support: Array<"numeric" | "noData" | "filtered">
  sourceStd: Array<number | null> | null
  temporalCoherence: Array<number | null> | null
}>

export type CancelRequest = {
  requestId: string
}

export type Cancellation = {
  requested: boolean
}

export type AnalysisReport = {
  schema: number
  method: string
  inputs: Array<{
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }>
  maps: Array<{
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    component: string
    positiveDirection: string
    measure: "epoch" | "change" | "velocity"
    unit: string
    start: string
    end: string
    dates: Array<string>
    valid: number
    invalid: number
    minimum: number
    maximum: number
    mean: number
    network: {
      connected: number
      unknown: number
      missing: number
      disconnected: number
      notApplicable: number
    }
  }>
  moran: {
    index: number
    nullExpectation: number
    cells: number
    isolated: number
    directedLinks: number
    totalWeight: number
    neighbours: "rook" | "queen"
    weights: "binary" | "rowStandardised"
    unit: string
  } | null
  assumptions: Array<string>
  limitations: Array<string>
  conditionNumber?: number | null
}

export type CatalogAreaReport = {
  schema: number
  areaId: string
  revision: number
  requested: {
    west: number
    south: number
    east: number
    north: number
  }
  projected: {
    left: number
    bottom: number
    right: number
    top: number
  }
  common: {
    left: number
    bottom: number
    right: number
    top: number
  }
  clipped: boolean
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  actual: {
    west: number
    south: number
    east: number
    north: number
    crossesAntimeridian?: boolean
  }
  pairs: number
  rasters: number
  omittedRadarLayers: Array<string>
  components: number
  hasDem: boolean
  orbitKnown: boolean
}

export type BoundaryReport = {
  schema: number
  input: {
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }
  gridFingerprint: string
  parentJobId: string | null
  blocks: Array<{
    block: number
    name: string
    cells: number
  }>
  nextId: number
  painted: number
  repaired: number
}

export type FieldReport = {
  schema: number
  dataset: {
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }
  options: {
    surveyPositive: "up" | "down"
    incidenceDegrees?: number | null
    assumeZeroHorizontal?: boolean
    start?: string | null
    end?: string | null
    minimumPairs?: number
    alignment?: "observed" | "field" | "monthly" | "yearly" | "satellite"
    maximumGapDays?: number | null
    exclude?: Array<string> | null
    stations?: Array<string> | null
    detailedCsv?: boolean
  }
  stations: Array<{
    id: string
    row: number
    column: number
    network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
    sourceComponent: string
    incidenceDegrees: number | null
    assumption: string
    unpairedReadings: number
    pairs: Array<{
      date: string
      measuredDownMm: number
      satelliteDownMm: number
      residualMm: number
      groundInterval?: {
        start: string
        end: string
      } | null
      satelliteInterval?: {
        start: string
        end: string
      } | null
    }>
    measuredMmPerYear: number
    satelliteMmPerYear: number
    biasMm: number
    meanAbsoluteErrorMm: number
    rmseMm: number
    pearson?: number | null
    skipped?: Array<{
      date: string
      reason: string
    }> | null
    measuredMinusSatelliteBiasMm?: number
  }>
  source: {
    path: string
    sha256: string
    unit: string
    positive: string
    coordinatesPath: string | null
    coordinatesSha256: string | null
    treatUnlabelledAsObserved: boolean
    interpolatedSkipped: number
    unlabelledSkipped: number
  } | null
  excluded: Array<{
    station: string
    reason: string
  }>
}

export type EngineReport = {
  schema: number
  engineVersion: string
  products: Array<string>
  displacement: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    dataset: string
    datasets: Array<string>
    component: string
    sourceUnit: string
    reference?: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    positiveDirection?: string | null
  } | null
}

export type MoranReport = {
  schema: number
  input: {
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }
  gridFingerprint: string
  boundaryJobId: string | null
  blocks: Array<number> | null
  conditions: {
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    exclude?: Array<string> | null
  } | null
  calendar: {
    start: string
    end: string
    period?: "annual" | "monthly" | "quarterly" | "weekly" | "observed" | "total"
    quantity?: "cumulative" | "change" | "rate" | "ols" | "stored"
    includePartial?: boolean
    maxGapDays?: number
    minimumSamples?: number
  }
  index: number
  interval: {
    start: string
    end: string
  }
  options: {
    radiiMeters: Array<number>
    shape?: "circle" | "square"
    bandMeters?: number | null
    threshold?: number
    permutations?: number
    seed?: number
    restricted?: boolean
    maxBytes?: number
  }
  geometry: {
    epsg: number
    metresPerUnit: number
    cellWidthMeters: number
    cellHeightMeters: number
    approximateGrid: boolean
  }
  unit: string
  positiveDirection: string
  field: {
    sourceSha256: string
    coordinatesSha256: string | null
    positive: string
    treatUnlabelledAsObserved: boolean
    stations: Array<{
      id: string
      block: number
      x: number
      y: number
      value: number
    }>
    excluded: Array<{
      station: string
      reason: string
    }>
  } | null
  valuesFile: string | null
  scopeFile: string | null
  curve: {
    eligible: number
    crossingMeters: number | null
    steps: Array<{
      radiusMeters: number
      innerMeters: number
      participants: number
      isolated: number
      pairs: number
      index: number | null
      pValue: number | null
      exceedances: number | null
      mean: number | null
      standardDeviation: number | null
    }>
  }
}

export type PlateReport = {
  schema: number
  input: {
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }
  regionJobId: string
  labelSha256: string
  options: {
    start: string
    end: string
    radiiMeters: Array<number>
    target?: "mean" | "median"
    coverage?: "cell" | "center"
    fixedCells?: Array<number> | null
    timeLimitSeconds?: number
    maxRelations?: number
    maxBytes?: number
    quantity?: "cumulative" | "change" | "rate" | "ols" | "stored"
    referenceDate?: string | null
    maxGapDays?: number
    minimumSamples?: number
  }
  unit: string
  positiveDirection: string
  representatives: Array<{
    block: number
    label: number
    cell: number
    groupMean: number
    targetValue: number
    value: number
  }>
  layouts: Array<{
    radiusMeters: number
    cells: number
    initiallyCoveredCount: number
    coveredCount: number
    coverageComplete: boolean
    minimumProven: boolean
    timedOut: boolean
    lowerBound: number
    upperBound: number
    groups: Array<{
      block: number
      label: number
      cells: number
      coveredCount: number
      fixedCount: number
      lowerBound: number
      upperBound: number
      minimumProven: boolean
      timedOut: boolean
    }>
    stations: Array<{
      block: number
      label: number
      cell: number
      sourceRow: number
      sourceColumn: number
      eastingMeters: number
      northingMeters: number
      representative: boolean
      fixed: boolean
    }>
    initialMask: string
    coverageMask: string
    stationFile: string
  }>
  moran?: {
    jobId: string
    sha256: string
    interval: {
      start: string
      end: string
    }
    survey: boolean
    boundaryJobId: string | null
    threshold: number
    crossingMeters: number
  } | null
}

export type RankReport = {
  schema: number
  input: {
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }
  gridFingerprint: string
  calendar: {
    start: string
    end: string
    period?: "annual" | "monthly" | "quarterly" | "weekly" | "observed" | "total"
    quantity?: "cumulative" | "change" | "rate" | "ols" | "stored"
    includePartial?: boolean
    maxGapDays?: number
    minimumSamples?: number
  }
  boundaryJobId: string | null
  blocks: Array<number> | null
  regionJobId: string | null
  direction: "descending" | "ascending"
  summary: "median" | "mean"
  reverseSign: boolean
  conditions: {
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    exclude?: Array<string> | null
  } | null
  unit: string
  positiveDirection: string
  intervals: Array<{
    period: {
      start: string
      end: string
    }
    validCells: number
    valuesFile: string
    ranksFile: string
  }>
  differences: Array<{
    block: number
    withinCount: number
    withinMean: number | null
    acrossCount: number
    acrossMean: number | null
  }>
  summaryFile: string
  countsFile: string
}

export type RegionReport = {
  schema: number
  input: {
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }
  options: {
    start: string
    end: string
    maxK?: number
    period?: "annual" | "monthly" | "quarterly" | "weekly" | "observed" | "total"
    network?: "cumulative" | "change" | "rate" | "ols" | "stored"
    cut?: "cumulative" | "change" | "rate" | "ols" | "stored"
    adjacency?: "rook" | "queen"
    objective?: "all" | "last"
    includePartial?: boolean
    maxGapDays?: number
    minimumSamples?: number
    maxBytes?: number
  }
  kMin: number
  kMax: number
  validCells: number
  sseUnit: string
  gridFingerprint: string
  intervals: Array<{
    start: string
    end: string
  }>
  scores: Array<{
    k: number
    sse: number
    blocks: Array<{
      block: number
      k: number
      cells: number
      initialComponents: number
      sse: number
      groupSizes: Array<number>
      groupSse: Array<number>
    }>
  }>
  selected: {
    k: number
    sse: number
    blocks: Array<{
      block: number
      k: number
      cells: number
      initialComponents: number
      sse: number
      groupSizes: Array<number>
      groupSse: Array<number>
    }>
  } | null
  boundaryJobId?: string | null
  blocks?: Array<number> | null
  ranges?: Array<{
    block: number
    kMin: number
    kMax: number
    sse: Array<number>
  }> | null
  means?: Array<{
    label: number
    network: Array<number>
    cuts: Array<number>
  }> | null
  conditions?: {
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    exclude?: Array<string> | null
  } | null
}

export type SlopeReport = {
  schema: number
  inputs: Array<{
    id: string
    addedUtc: string
    input: {
      path: string
      window?: {
        row: number
        column: number
        height: number
        width: number
      } | null
      maskPath?: string | null
      coherencePath?: string | null
      coherenceThreshold?: number | null
      dataset?: string
    }
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    dates: Array<string>
    component: string
    positiveDirection: string
    sourceUnit: string
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    sources: Array<{
      path: string
      size: number | null
      sha256: string | null
    }>
  }>
  request: {
    projectId: string
    jobId: string
    datasetId: string
    a?: {
      row: number
      column: number
    } | null
    b?: {
      row: number
      column: number
    } | null
    bounds?: {
      row: number
      column: number
      height: number
      width: number
    } | null
    direction?: "rows" | "rowsReverse" | "columns" | "columnsReverse" | null
    options?: {
      referenceDate?: string | null
      verticalOverHorizontal?: number
      distanceMeters?: number | null
      heightMeters?: number | null
      assumeVertical?: boolean
      incidenceDegrees?: number | null
      incidenceGridDegrees?: Array<number> | null
    } | null
    eastDatasetId?: string | null
    period?: {
      start?: string | null
      end?: string | null
      exclude?: Array<string> | null
    } | null
    incidence?: {
      path: string
      dataset?: string | null
      sourceVersion?: string | null
      unit?: string | null
    } | null
    sourceJobId?: string | null
    planId?: string | null
  }
  result: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    window: {
      row: number
      column: number
      height: number
      width: number
    }
    reference: {
      date: string | null
      row: number | null
      column: number | null
      orbitDirection: string | null
    } | null
    component: string
    sourceUnit: string
    positiveDirection: string
    eastSourceUnit: string | null
    referenceDate: string
    direction: "rows" | "rowsReverse" | "columns" | "columnsReverse" | null
    distanceOverridden: boolean
    frame: {
      longitudeDegrees: number
      latitudeDegrees: number
      axisEast: number
      axisNorth: number
    }
    strips: Array<{
      index: number
      mapDistanceMeters: number
      nativeWidthMeters: number | null
      initialDistanceMeters: number
      initialHeightMeters: number
      initialAngleDegrees: number
      centerline: Array<{
        cell: {
          row?: number
          column?: number
        }
        sourceCell: {
          row?: number
          column?: number
        }
        network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
        eastNetwork: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable" | null
        incidenceDegrees: number | null
        baseline: {
          alongMeters?: number
          transverseMeters?: number
          upMeters?: number
        }
      }>
      epochs: Array<{
        date: string
        samples: Array<{
          displacement: {
            alongMeters?: number
            transverseMeters?: number
            upMeters?: number
          }
          position: {
            alongMeters?: number
            transverseMeters?: number
            upMeters?: number
          }
        } | null>
        metrics: {
          horizontalDistanceMeters: number
          heightDifferenceMeters: number
          heightChangeMeters: number
          angleDegrees: number
          angleChangeDegrees: number
          lengthMeters: number
          ratioHorizontalOverVertical: number | null
          gradePercent: number | null
        } | null
      }>
    }>
    distanceUnit?: string | null
    angleUnit?: string | null
    assumeVertical?: boolean
    eastAssumedZero?: boolean
    northAssumedZero?: boolean
  }
  assumptions: Array<string>
  limitations: Array<string>
}

export type ExportProfile = {
  projectId: string
  jobId: string
  sourceJobId: string
  strip: number
  date: string
}

export type ProfileQuery = {
  projectId: string
  jobId: string
  strip: number
  date: string
}

export type ProfileObservation = {
  strip: number
  referenceDate: string
  centerline: Array<{
    cell: {
      row?: number
      column?: number
    }
    sourceCell: {
      row?: number
      column?: number
    }
    network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
    eastNetwork: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable" | null
    incidenceDegrees: number | null
    baseline: {
      alongMeters?: number
      transverseMeters?: number
      upMeters?: number
    }
  }>
  epoch: {
    date: string
    samples: Array<{
      displacement: {
        alongMeters?: number
        transverseMeters?: number
        upMeters?: number
      }
      position: {
        alongMeters?: number
        transverseMeters?: number
        upMeters?: number
      }
    } | null>
    metrics: {
      horizontalDistanceMeters: number
      heightDifferenceMeters: number
      heightChangeMeters: number
      angleDegrees: number
      angleChangeDegrees: number
      lengthMeters: number
      ratioHorizontalOverVertical: number | null
      gradePercent: number | null
    } | null
  }
}

export type ComparisonBasis = {
  schema: number
  sourceJobId: string
  planId: string
  relativeTo: {
    point?: {
      row: number
      column: number
    } | null
    date?: string | null
  } | null
  sameSpatialReference: boolean
  excludedDates: Array<string>
  start: string
  end: string
  commonOrigin: string
}

export type StudyComparison = {
  projectId: string
  jobId: string
  sourceJobId: string
  planId: string
  survey: {
    path: string
    inputPositive?: "up" | "down" | null
    coordinatesPath?: string | null
  }
  sourceSha256: string
  surveyPositive: "up" | "down"
  coordinatesSha256?: string | null
  incidenceDegrees?: number | null
  assumeZeroHorizontal?: boolean
  sameSpatialReference?: boolean
  minimumPairs?: number
  alignment?: "observed" | "field" | "monthly" | "yearly" | "satellite"
  maximumGapDays?: number | null
  stations?: Array<string> | null
  detailedCsv?: boolean
  treatUnlabelledAsObserved?: boolean
}

export type StudyExport = {
  projectId: string
  jobId: string
  sourceJobId: string
  planId: string
}

export type StudyDraft = {
  projectId: string
  datasetId: string
  period: {
    measure: "epoch" | "change" | "velocity"
    start?: string | null
    end?: string | null
    minimumSamples?: number
    exclude?: Array<string> | null
  }
  relativeTo?: {
    point?: {
      row: number
      column: number
    } | null
    date?: string | null
  } | null
  focus?: {
    row: number
    column: number
  } | null
}

export type StudyPlan = {
  schema: number
  planId: string
  status: "ready" | "needsReview" | "noObservations" | "earlierSettings" | "sourceChanged" | "sourceUnavailable"
  period: {
    measure: "epoch" | "change" | "velocity"
    start?: string | null
    end?: string | null
    minimumSamples?: number
    exclude?: Array<string> | null
  }
  includedDates: Array<string>
  grid: {
    height: number
    width: number
    epsg: number
    xFirst: number
    yFirst: number
    xStep: number
    yStep: number
  }
  window: {
    row: number
    column: number
    height: number
    width: number
  }
  component: string
  positiveDirection: string
  unit: string
  origin: {
    date: string | null
    sourcePoint: {
      row: number
      column: number
    } | null
    orbit: "ascending" | "descending" | "unknown"
  }
  relativeTo: {
    point?: {
      row: number
      column: number
    } | null
    date?: string | null
  } | null
  missingReferenceDates: Array<string>
  evidence: {
    sourceSha256: string
    datasetNameSha256: string
    maskSha256: string | null
    coherenceSha256: string | null
    coherenceThreshold: number | null
    observationCountsSha256: string | null
    stackSha256: string | null
  }
  valid: number
  invalid: number
  network: {
    connected: number
    unknown: number
    missing: number
    disconnected: number
    notApplicable: number
  }
  summary: {
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    component: string
    positiveDirection: string
    measure: "epoch" | "change" | "velocity"
    unit: string
    start: string
    end: string
    dates: Array<string>
    valid: number
    invalid: number
    minimum: number
    maximum: number
    mean: number
    network: {
      connected: number
      unknown: number
      missing: number
      disconnected: number
      notApplicable: number
    }
  } | null
  focus: {
    series: {
      row: number
      column: number
      x: number
      y: number
      epsg: number
      component: string
      positiveDirection: string
      network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
      dates: Array<string>
      millimetres: Array<number | null>
    }
    value: number | null
    samples: number
    fitRmseMm: number | null
  } | null
  notes: Array<"lineOfSight" | "referenceUndeclared" | "relativeToPoint" | "referenceGaps" | "noExtraFilter" | "networkUnknown" | "partialCoverage" | "noObservations" | "focusUnavailable" | "fitResidual" | "twoSampleFit">
  canRun?: boolean
}

export type StudyLookup = {
  projectId: string
  jobId: string
  selectedPlanId?: string | null
}

export type StudyReview = {
  plan: {
    schema: number
    planId: string
    status: "ready" | "needsReview" | "noObservations" | "earlierSettings" | "sourceChanged" | "sourceUnavailable"
    period: {
      measure: "epoch" | "change" | "velocity"
      start?: string | null
      end?: string | null
      minimumSamples?: number
      exclude?: Array<string> | null
    }
    includedDates: Array<string>
    grid: {
      height: number
      width: number
      epsg: number
      xFirst: number
      yFirst: number
      xStep: number
      yStep: number
    }
    window: {
      row: number
      column: number
      height: number
      width: number
    }
    component: string
    positiveDirection: string
    unit: string
    origin: {
      date: string | null
      sourcePoint: {
        row: number
        column: number
      } | null
      orbit: "ascending" | "descending" | "unknown"
    }
    relativeTo: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    missingReferenceDates: Array<string>
    evidence: {
      sourceSha256: string
      datasetNameSha256: string
      maskSha256: string | null
      coherenceSha256: string | null
      coherenceThreshold: number | null
      observationCountsSha256: string | null
      stackSha256: string | null
    }
    valid: number
    invalid: number
    network: {
      connected: number
      unknown: number
      missing: number
      disconnected: number
      notApplicable: number
    }
    summary: {
      grid: {
        height: number
        width: number
        epsg: number
        xFirst: number
        yFirst: number
        xStep: number
        yStep: number
      }
      component: string
      positiveDirection: string
      measure: "epoch" | "change" | "velocity"
      unit: string
      start: string
      end: string
      dates: Array<string>
      valid: number
      invalid: number
      minimum: number
      maximum: number
      mean: number
      network: {
        connected: number
        unknown: number
        missing: number
        disconnected: number
        notApplicable: number
      }
    } | null
    focus: {
      series: {
        row: number
        column: number
        x: number
        y: number
        epsg: number
        component: string
        positiveDirection: string
        network: "unknown" | "connected" | "missing" | "disconnected" | "notApplicable"
        dates: Array<string>
        millimetres: Array<number | null>
      }
      value: number | null
      samples: number
      fitRmseMm: number | null
    } | null
    notes: Array<"lineOfSight" | "referenceUndeclared" | "relativeToPoint" | "referenceGaps" | "noExtraFilter" | "networkUnknown" | "partialCoverage" | "noObservations" | "focusUnavailable" | "fitResidual" | "twoSampleFit">
    canRun?: boolean
  }
  source: "current" | "changed" | "unavailable"
  sameSettings: boolean
  status: "ready" | "needsReview" | "noObservations" | "earlierSettings" | "sourceChanged" | "sourceUnavailable"
  canExport?: boolean
}

export type StudyRun = {
  jobId: string
  draft: {
    projectId: string
    datasetId: string
    period: {
      measure: "epoch" | "change" | "velocity"
      start?: string | null
      end?: string | null
      minimumSamples?: number
      exclude?: Array<string> | null
    }
    relativeTo?: {
      point?: {
        row: number
        column: number
      } | null
      date?: string | null
    } | null
    focus?: {
      row: number
      column: number
    } | null
  }
  planId: string
}

export type ArtifactList = Array<{
  name: string
  bytes: number
  sha256: string
}>

export type SurveyComparison = {
  projectId: string
  jobId: string
  datasetId: string
  survey: {
    path: string
    inputPositive?: "up" | "down" | null
    coordinatesPath?: string | null
  }
  sourceSha256: string
  options: {
    surveyPositive: "up" | "down"
    incidenceDegrees?: number | null
    assumeZeroHorizontal?: boolean
    start?: string | null
    end?: string | null
    minimumPairs?: number
    alignment?: "observed" | "field" | "monthly" | "yearly" | "satellite"
    maximumGapDays?: number | null
    exclude?: Array<string> | null
    stations?: Array<string> | null
    detailedCsv?: boolean
  }
  coordinatesSha256?: string | null
  treatUnlabelledAsObserved?: boolean
}

export type SurveyFile = {
  path: string
  inputPositive?: "up" | "down" | null
  coordinatesPath?: string | null
}

export type SurveyInspection = {
  document: {
    sourcePath: string
    sourceFormat: string
    inputUnit: string
    inputPositive: string
    signDeclared: boolean
    stations: Array<{
      id: string
      name: string
      site: string
      longitude: number | null
      latitude: number | null
      row: number | null
      column: number | null
      installed: string | null
      note: string
      observations: Array<{
        date: string
        valueMm: number
        isActual: boolean | null
        note: string
      }>
    }>
    sourceSha256: string
  }
  coordinates: Array<{
    id: string
    x: number
    y: number
    crs: string
  }>
  coordinatesSha256: string | null
}

export type SurveySave = {
  projectId: string
  jobId: string
  format: "csv" | "xlsx"
  inputPositive: "up" | "down"
  stations: Array<{
    id: string
    name: string
    site: string
    longitude: number | null
    latitude: number | null
    row: number | null
    column: number | null
    installed: string | null
    note: string
    observations: Array<{
      date: string
      valueMm: number
      isActual: boolean | null
      note: string
    }>
  }>
  originalPath?: string | null
  originalSha256?: string | null
}

export type SurveyTemplate = {
  projectId: string
  jobId: string
  format: "csv" | "xlsx"
  inputPositive: "up" | "down"
}

export type Capabilities = {
  version: number
  engineConfigured: boolean
  offline: boolean
  methods: Array<string>
}

export type ResourceLimits = {
  engineTimeoutSeconds: number
  maximumEngineTimeoutSeconds: number
  requestCharacters: number
  pendingRequests: number
  queuedJobs: number
  rasterArrayBytes: number
  targetBlockBytes: number
  previewCells: number
  previewWindows: number
  geoTiffWindowCells: number
  profilePoints: number
  profileSamples: number
  velocityMapCells: number
  displacementMapCells: number
  slopeCells: number
  slopeSamples: number
  slopeDates: number
  regionMaxK: number
}

export type Failure = {
  code: string
  message: string
  retryable: boolean
  exitCode?: number | null
}

export interface Methods {
  'analysis.boundaries': { params: BoundaryRequest; result: JobRecord }
  'analysis.compare': { params: CompareRequest; result: JobRecord }
  'analysis.decompose': { params: DecomposeRequest; result: JobRecord }
  'analysis.map': { params: MapRequest; result: JobRecord }
  'analysis.moran': { params: MoranRequest; result: JobRecord }
  'analysis.plates': { params: PlateRequest; result: JobRecord }
  'analysis.preview': { params: WindowRequest; result: MapPreview }
  'analysis.previewBatch': { params: PreviewBatchRequest; result: MapPreviewList }
  'analysis.ranks': { params: RankRequest; result: JobRecord }
  'analysis.regions': { params: RegionRequest; result: JobRecord }
  'analysis.slope': { params: SlopeRequest; result: JobRecord }
  'boundary.window': { params: SpatialWindow; result: BoundaryTile }
  'catalog.areaExport': { params: CatalogAreaExport; result: JobRecord }
  'catalog.areaList': { params: Empty; result: CatalogAreaList }
  'catalog.areaRemove': { params: CatalogAreaKey; result: CatalogArea }
  'catalog.areaSave': { params: SaveCatalogArea; result: CatalogArea }
  'catalog.download': { params: CatalogDownload; result: JobRecord }
  'catalog.plan': { params: PlanInput; result: PairPlan }
  'catalog.sbas': { params: SbasRequest; result: SbasResult }
  'catalog.search': { params: CatalogQuery; result: CatalogResult }
  'catalog.searchSaved': { params: CatalogAreaKey; result: CatalogResult }
  'catalog.stack': { params: StackInput; result: CatalogResult }
  'dataset.attach': { params: AttachDataset; result: Project }
  'dataset.bounds': { params: DatasetKey; result: GeoBounds }
  'dataset.delete': { params: DatasetChange; result: Project }
  'dataset.locate': { params: LocatePoint; result: Location }
  'dataset.profiles': { params: ProfileRequest; result: PixelSeriesList }
  'dataset.relink': { params: RelinkDataset; result: Project }
  'dataset.removed': { params: ProjectKey; result: DatasetList }
  'dataset.restore': { params: DatasetChange; result: Project }
  'dataset.sample': { params: Pixel; result: PixelSeries }
  'dataset.verify': { params: DatasetKey; result: Dataset }
  'engine.dem.inspect': { params: FileInput; result: DemInspection }
  'engine.gunw.run': { params: GunwRun; result: JobRecord }
  'engine.hyp3.inspect': { params: FileInput; result: HyP3Inspection }
  'engine.hyp3.run': { params: HyP3Run; result: JobRecord }
  'engine.nisar.inspect': { params: InspectNisar; result: NisarInspection }
  'engine.probe': { params: Empty; result: EngineInfo }
  'engine.sme2.run': { params: Sme2Run; result: JobRecord }
  'geotiff.inspect': { params: FileInput; result: GeoRasterInfo }
  'geotiff.window': { params: RasterRead; result: GeoRasterTile }
  'hyp3.account': { params: Empty; result: Hyp3Account }
  'hyp3.connect': { params: EarthdataLogin; result: Hyp3Account }
  'hyp3.disconnect': { params: Empty; result: Boolean }
  'hyp3.download': { params: Hyp3Download; result: JobRecord }
  'hyp3.history': { params: Hyp3History; result: Hyp3RemoteJobList }
  'hyp3.orders': { params: Empty; result: Hyp3ReceiptList }
  'hyp3.review': { params: Hyp3ReviewRequest; result: Hyp3Review }
  'hyp3.status': { params: Hyp3JobKey; result: Hyp3RemoteJob }
  'hyp3.submit': { params: Hyp3Approval; result: Hyp3Receipt }
  'job.dismiss': { params: JobKey; result: JobRecord }
  'job.list': { params: ProjectKey; result: JobIndex }
  'job.results': { params: JobKey; result: Results }
  'job.status': { params: JobKey; result: JobRecord }
  'job.wait': { params: JobKey; result: JobRecord }
  'moran.neighbours': { params: NeighbourRequest; result: NeighbourTile }
  'project.copy': { params: CopyProject; result: Project }
  'project.create': { params: CreateProject; result: Project }
  'project.delete': { params: ProjectChange; result: ProjectSummary }
  'project.import': { params: ImportProject; result: Project }
  'project.list': { params: Empty; result: ProjectIndex }
  'project.open': { params: ProjectKey; result: ProjectDetail }
  'project.recover': { params: RecoverProject; result: RecoveryResult }
  'project.recovery': { params: ProjectKey; result: RecoveryCandidate }
  'project.removed': { params: Empty; result: RemovedItems }
  'project.rename': { params: RenameProject; result: Project }
  'project.restore': { params: ProjectChange; result: Project }
  'ranks.window': { params: RankWindow; result: RankTile }
  'raster.band': { params: ScalarBand; result: ScalarInfo }
  'raster.bandWindow': { params: BandSelection; result: ScalarTile }
  'raster.inspect': { params: InspectRaster; result: RasterInfo }
  'raster.velocity': { params: VelocityInput; result: VelocityReport }
  'raster.velocityWindows': { params: VelocityWindowsRequest; result: VelocityTileList }
  'request.cancel': { params: CancelRequest; result: Cancellation }
  'result.analysis': { params: JobKey; result: AnalysisReport }
  'result.area': { params: JobKey; result: CatalogAreaReport }
  'result.boundaries': { params: JobKey; result: BoundaryReport }
  'result.comparison': { params: JobKey; result: FieldReport }
  'result.engine': { params: JobKey; result: EngineReport }
  'result.moran': { params: JobKey; result: MoranReport }
  'result.plates': { params: JobKey; result: PlateReport }
  'result.ranks': { params: JobKey; result: RankReport }
  'result.regions': { params: JobKey; result: RegionReport }
  'result.slope': { params: JobKey; result: SlopeReport }
  'slope.export': { params: ExportProfile; result: JobRecord }
  'slope.frame': { params: ProfileQuery; result: ProfileObservation }
  'study.basis': { params: JobKey; result: ComparisonBasis }
  'study.compare': { params: StudyComparison; result: JobRecord }
  'study.export': { params: StudyExport; result: JobRecord }
  'study.plan': { params: StudyDraft; result: StudyPlan }
  'study.review': { params: StudyLookup; result: StudyReview }
  'study.run': { params: StudyRun; result: JobRecord }
  'study.verify': { params: FileInput; result: ArtifactList }
  'survey.compare': { params: SurveyComparison; result: JobRecord }
  'survey.inspect': { params: SurveyFile; result: SurveyInspection }
  'survey.save': { params: SurveySave; result: JobRecord }
  'survey.template': { params: SurveyTemplate; result: JobRecord }
  'system.describe': { params: Empty; result: Capabilities }
  'system.limits': { params: Empty; result: ResourceLimits }
}

export const METHODS = [
  "analysis.boundaries",
  "analysis.compare",
  "analysis.decompose",
  "analysis.map",
  "analysis.moran",
  "analysis.plates",
  "analysis.preview",
  "analysis.previewBatch",
  "analysis.ranks",
  "analysis.regions",
  "analysis.slope",
  "boundary.window",
  "catalog.areaExport",
  "catalog.areaList",
  "catalog.areaRemove",
  "catalog.areaSave",
  "catalog.download",
  "catalog.plan",
  "catalog.sbas",
  "catalog.search",
  "catalog.searchSaved",
  "catalog.stack",
  "dataset.attach",
  "dataset.bounds",
  "dataset.delete",
  "dataset.locate",
  "dataset.profiles",
  "dataset.relink",
  "dataset.removed",
  "dataset.restore",
  "dataset.sample",
  "dataset.verify",
  "engine.dem.inspect",
  "engine.gunw.run",
  "engine.hyp3.inspect",
  "engine.hyp3.run",
  "engine.nisar.inspect",
  "engine.probe",
  "engine.sme2.run",
  "geotiff.inspect",
  "geotiff.window",
  "hyp3.account",
  "hyp3.connect",
  "hyp3.disconnect",
  "hyp3.download",
  "hyp3.history",
  "hyp3.orders",
  "hyp3.review",
  "hyp3.status",
  "hyp3.submit",
  "job.dismiss",
  "job.list",
  "job.results",
  "job.status",
  "job.wait",
  "moran.neighbours",
  "project.copy",
  "project.create",
  "project.delete",
  "project.import",
  "project.list",
  "project.open",
  "project.recover",
  "project.recovery",
  "project.removed",
  "project.rename",
  "project.restore",
  "ranks.window",
  "raster.band",
  "raster.bandWindow",
  "raster.inspect",
  "raster.velocity",
  "raster.velocityWindows",
  "request.cancel",
  "result.analysis",
  "result.area",
  "result.boundaries",
  "result.comparison",
  "result.engine",
  "result.moran",
  "result.plates",
  "result.ranks",
  "result.regions",
  "result.slope",
  "slope.export",
  "slope.frame",
  "study.basis",
  "study.compare",
  "study.export",
  "study.plan",
  "study.review",
  "study.run",
  "study.verify",
  "survey.compare",
  "survey.inspect",
  "survey.save",
  "survey.template",
  "system.describe",
  "system.limits"
] as const
