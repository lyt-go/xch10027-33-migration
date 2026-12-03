/** 海洋监测数据看板、赤潮预警、站点地图等前端组件的类型定义 */

/** 工作台通用资源接口的共享契约 */
export type EntryRow = {
  id: number
  status: string
  pending?: boolean
  abnormal?: boolean
  [key: string]: any
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: {
    name: string
    created: number
    pending: number
    abnormal: number
  }[]
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  hold: any
  actionTargets: Record<string, string>
  metrics: string[]
}

/** 审定材料流程 */
export type AuditCheck = { name: string; ok: boolean; detail: string }

export type AuditMaterial = {
  material_id: string
  report_id: number
  report_no: string
  version: number
  status: string
  origin: string
  created_at: string
  created_by: string
  sources: { module: string; source_id: number; label: string; area: string }[]
  validation: { valid: boolean; complete: boolean; checks: AuditCheck[] }
}

export type AuditReceipt = {
  receipt_no: string
  report_no: string
  material_id: string
  version: number
  adopted_sources: {
    label: string
    module: string
    source_id: number
    area?: string
    shannon?: number
    [key: string]: any
  }[]
  diversity_basis: { average_shannon: number | null; derived_grade: string }
  主要结论: string
  环境等级: string
  cross_checks: AuditCheck[]
  pending_materials: { material_id: string; version: number; status: string }[]
  archived?: boolean
}

export type AuditSubmission = {
  submission_ref: string
  report_no: string
  client: string
  status: string
  material_id: string | null
  adopted_material_id: string | null
  receipt_no: string | null
  qualification: {
    ok: boolean
    reason: string
    material_id: string | null
    version?: number
    derived_grade?: string
    stated_grade?: string
    checks?: AuditCheck[]
    diversity_basis?: { average_shannon: number | null; derived_grade: string }
    pending_material_ids?: string[]
  }
  receipts: AuditReceipt[]
  source_whereabouts: {
    label: string
    module: string
    source_id: number
    material_id: string
    version: number
    material_status: string
    adopted: boolean
  }[]
  report_fields: Record<string, any>
  migration_status: string
}

export type AuditReportDetail = {
  report_id: number
  report_no: string
  fields: Record<string, any>
  materials: AuditMaterial[]
  submissions: AuditSubmission[]
  receipts: AuditReceipt[]
  source_whereabouts: AuditSubmission['source_whereabouts']
  auditable: boolean
  adopted_material_id: string | null
  pending_materials: string[]
  migration_status: string
}

export type AuditStatus = {
  migration: { status: string; epoch: number; updated_at: string; last_action?: string }
  materials: number
  by_material_status: Record<string, number>
  submissions: number
  receipts: number
}

export type DashboardData = {
  system: string
  version: string
  modules: number
  stations: number
  active_stations: number
  total_records: number
  red_tide_active: number
  deployed_equipment: number
  published_assessments: number
  active_voyages: number
  data_chains: Record<string, boolean>
  generated_at: string
}

export type StationMapData = {
  stations: StationMapItem[]
  total: number
}

export type StationMapItem = {
  station_id: number
  station_name: string
  station_code: string
  sea_area: string
  coords: string
  station_type: string
  status: string
  water_quality: number
  nutrient: number
  current: number
  meteo: number
  equipment: number
  plankton: number
  benthos: number
  sediment: number
  red_tide_risk: boolean
  data_completeness: string
}

export type RedTidePanelData = {
  active_count: number
  total_alerts: number
  risk_areas: RedTideArea[]
  overall_risk: string
}

export type RedTideArea = {
  area: string
  species: string
  density: string
  area_km2: string
  days: string
  quality_records: number
  nutrient_records: number
  severity: string
}

export type ChainData = {
  station: string
  quality_records: number
  nutrient_records: number
  red_tide_alerts: number
  risk_level: string
}

export type BioChainData = {
  area: string
  plankton: number
  benthos: number
  sediment: number
  biodiversity: number
  assessment: number
  avg_shannon: number
  health: string
}

export type HealthIndex = {
  station: string
  total_score: number
  grade: string
  breakdown: {
    water_quality: number
    nutrient: number
    biology: number
    pollution: number
  }
  data_records: number
}

export type OutlierData = {
  total_abnormal: number
  total_pending: number
  module_details: Record<string, {
    total: number
    abnormal: number
    pending: number
    anomaly_rate: string
  }>
  system_status: string
}

export type BiodiversityHotspot = {
  area: string
  shannon: number
  simpson: number
  species_count: number
  status: string
  plankton_records: number
  benthos_records: number
  health_score: number
  grade: string
}

export type PollutionRisk = {
  area: string
  pollution_types: string[]
  confirmed: number
  pending: number
  quality_records: number
  nutrient_records: number
  risk_level: string
}

export type EquipmentStatus = {
  total_equipment: number
  deployed: number
  with_calibration: number
  without_calibration: number
  calibration_coverage: string
  by_type: Record<string, number>
  calibration_summary: Record<string, number>
  equipment_list: {
    equipment_id: string
    type: string
    station: string
    status: string
    calibrations: number
    quality_data: number
    nutrient_data: number
    last_calibration?: string
  }[]
}

export type DependencyMap = {
  modules: string[]
  total_modules: number
  dependencies: Record<string, {
    provides_to: string[]
    depends_on: string[]
    role: string
  }>
}