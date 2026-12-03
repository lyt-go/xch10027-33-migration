<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>
    <!-- 跨模块数据看板: 仅特定模块展示 -->
    <div v-if="meta.key === 'station_register'" class="dashboard-panel">
      <h3 class="dash-title">海洋监测数据看板</h3>
      <div class="cross-chain-grid">
        <article class="chain-card" v-for="(chain, idx) in stationChains" :key="idx">
          <strong class="chain-label">{{ chain.label }}</strong>
          <span class="chain-value">{{ chain.value }}</span>
          <span class="chain-detail">{{ chain.detail }}</span>
        </article>
      </div>
    </div>
    <!-- 赤潮预警面板 -->
    <div v-if="meta.key === 'red_tide_alert'" class="redtide-panel">
      <h3 class="dash-title">赤潮预警实时状态</h3>
      <div class="redtide-header-bar">
        <div class="risk-badge" :class="redTideRisk">
          <span>总体风险: <strong>{{ redTideRisk === 'high' ? '高' : redTideRisk === 'medium' ? '中' : '低' }}</strong></span>
        </div>
        <span>活跃预警: <strong>{{ redTideData?.active_count ?? 0 }}</strong> / 总数: <strong>{{ redTideData?.total_alerts ?? 0 }}</strong></span>
      </div>
      <div v-if="redTideData?.risk_areas?.length" class="redtide-list">
        <article v-for="(area, idx) in redTideData.risk_areas" :key="idx" class="redtide-card" :class="area.severity === '严重' ? 'severe' : 'warning'">
          <div class="rt-area">
            <strong>{{ area.area }}</strong>
            <span class="rt-severity">{{ area.severity }}</span>
          </div>
          <span>藻种: {{ area.species }} | 密度: {{ area.density }}</span>
          <span>面积: {{ area.area_km2 }} | 持续: {{ area.days }}天</span>
          <span>水质记录: {{ area.quality_records }} | 营养盐: {{ area.nutrient_records }}</span>
        </article>
      </div>
    </div>
    <!-- 评价报告：审定材料与迁移状态 -->
    <div v-if="meta.key === 'assessment_report'" class="audit-panel" data-testid="audit-panel">
      <div class="audit-head">
        <h3 class="dash-title">审定材料 / 迁移状态</h3>
        <div class="audit-migration-actions">
          <span class="audit-badge" :class="auditStatus?.migration.status === '运行中' ? 'ok' : 'warn'">
            迁移：{{ auditStatus?.migration.status ?? '—' }}
            <span v-if="auditStatus">（epoch {{ auditStatus.migration.epoch }}）</span>
          </span>
          <button class="btn" data-testid="migration-pause" type="button" @click="switchMigration('pause')">暂停迁移</button>
          <button class="btn" data-testid="migration-resume" type="button" @click="switchMigration('resume')">继续迁移</button>
          <button class="btn" data-testid="migration-rollback" type="button" @click="switchMigration('rollback')">模拟回切</button>
        </div>
      </div>
      <div v-if="auditStatus" class="audit-summary">
        <span>材料 {{ auditStatus.materials }}</span>
        <span>受理中 {{ auditStatus.by_material_status['受理中'] ?? 0 }}</span>
        <span>已采用 {{ auditStatus.by_material_status['已采用'] ?? 0 }}</span>
        <span>已归档 {{ auditStatus.by_material_status['已归档'] ?? 0 }}</span>
        <span>送审 {{ auditStatus.submissions }}</span>
        <span>回执 {{ auditStatus.receipts }}</span>
      </div>
      <p v-if="auditMessage" class="audit-message" role="status">{{ auditMessage }}</p>

      <div v-if="auditDetail" class="audit-detail" data-testid="audit-detail">
        <header class="audit-detail-head">
          <strong>{{ auditDetail.report_no }}</strong>
          <span>{{ auditDetail.fields['报告标题'] }}</span>
          <span class="audit-badge" :class="auditDetail.auditable ? 'ok' : 'warn'">
            {{ auditDetail.auditable ? '可审' : '暂不可审' }}
          </span>
          <span v-if="auditDetail.adopted_material_id">采用 {{ auditDetail.adopted_material_id }}</span>
        </header>

        <section class="audit-block">
          <h4>材料版本</h4>
          <ul class="audit-list">
            <li v-for="m in auditDetail.materials" :key="m.material_id" :data-testid="`material-${m.material_id}`">
              <span class="audit-badge" :class="m.status === '已采用' ? 'ok' : 'warn'">{{ m.status }}</span>
              <strong>{{ m.material_id }} v{{ m.version }}</strong>
              <span>{{ m.origin }}</span>
              <span>出处：{{ m.sources.map((s) => s.label).join('、') || '—' }}</span>
              <span class="audit-validation">校验：{{ m.validation.valid ? '通过' : '待处理' }}</span>
            </li>
          </ul>
        </section>

        <section class="audit-block" v-if="auditDetail.receipts.length">
          <h4>审定材料回执</h4>
          <article v-for="r in auditDetail.receipts" :key="r.receipt_no" class="audit-receipt">
            <header>
              <strong>{{ r.receipt_no }}</strong>
              <span>报告 {{ r.report_no }}</span>
              <span>材料 {{ r.material_id }} v{{ r.version }}</span>
              <span v-if="r.archived" class="audit-badge">历史归档</span>
            </header>
            <p>
              实际采用出处：
              <span v-for="s in r.adopted_sources" :key="`${s.module}-${s.source_id}`" class="audit-source-tag">
                {{ s.label }}（Shannon {{ s.shannon ?? '—' }}）
              </span>
            </p>
            <p>多样性依据：平均 Shannon {{ r.diversity_basis.average_shannon ?? '—' }} → {{ r.diversity_basis.derived_grade || '—' }}</p>
            <p>评级交叉验证：{{ r.环境等级 }}；待处理的另一套材料：{{ r.pending_materials.map((m) => `${m.material_id} v${m.version}（${m.status}）`).join('、') || '无' }}</p>
          </article>
        </section>

        <section class="audit-block" v-if="auditDetail.submissions.length">
          <h4>送审记录</h4>
          <ul class="audit-list">
            <li v-for="s in auditDetail.submissions" :key="s.submission_ref">
              <span class="audit-badge" :class="s.qualification.ok ? 'ok' : 'warn'">{{ s.status }}</span>
              <strong>{{ s.submission_ref }}</strong>
              <span>{{ s.client }}</span>
              <span v-if="!s.qualification.ok">{{ s.qualification.reason }}</span>
              <button
                v-if="!s.qualification.ok"
                class="link"
                :data-testid="`continue-${s.submission_ref}`"
                type="button"
                @click="continueAuditSubmission(s.submission_ref)"
              >
                继续并判定资格
              </button>
            </li>
          </ul>
        </section>

        <section class="audit-block" v-if="auditDetail.source_whereabouts.length">
          <h4>新出处去向</h4>
          <ul class="audit-list">
            <li v-for="w in auditDetail.source_whereabouts" :key="`${w.module}-${w.source_id}-${w.material_id}`">
              <span>{{ w.label }}</span>
              <span>→ {{ w.material_id }} v{{ w.version }}（{{ w.material_status }}）</span>
              <span v-if="w.adopted" class="audit-badge ok">已采用</span>
            </li>
          </ul>
        </section>
      </div>
    </div>
    <!-- 站点地图面板 -->
    <div v-if="meta.key === 'station_register'" class="station-map-panel">
      <h3 class="dash-title">监测站点分布地图</h3>
      <div class="station-map-grid">
        <article v-for="station in stationMapData?.stations" :key="station.station_id" class="station-card" :class="station.status === '运行中' ? 'active' : station.status === '已建站' ? 'built' : 'pending'">
          <div class="station-card-head">
            <strong>{{ station.station_name }}</strong>
            <span class="station-status-tag">{{ station.status }}</span>
          </div>
          <span class="station-coords">{{ station.coords || '未设置坐标' }}</span>
          <span>{{ station.sea_area }} | {{ station.station_type }}</span>
          <div class="station-data-grid">
            <span>水质: {{ station.water_quality }}</span>
            <span>营养盐: {{ station.nutrient }}</span>
            <span>海流: {{ station.current }}</span>
            <span>海气: {{ station.meteo }}</span>
            <span>设备: {{ station.equipment }}</span>
            <span>浮游: {{ station.plankton }}</span>
            <span>底栖: {{ station.benthos }}</span>
            <span>沉积: {{ station.sediment }}</span>
          </div>
          <span class="data-complete">数据完备度: {{ station.data_completeness }}</span>
          <span v-if="station.red_tide_risk" class="red-tide-warn">赤潮风险</span>
        </article>
      </div>
    </div>
    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>
    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>
    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form><div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>跨模块链接</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="cross-links-cell"><span class="cross-link-tag" v-for="(link, lk) in extractCrossLinks(row)" :key="String(lk)">{{ link }}</span></td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'assessment_report'"
              class="link"
              type="button"
              :data-testid="`audit-${row.id}`"
              @click="openAudit(row)"
            >
              审定材料
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 3" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { useWorkbench } from '@/composables/useWorkbench'

const props = defineProps<{ moduleKey: string }>()

const {
  meta,
  rows,
  total,
  errorMessage,
  filters,
  filterFields,
  showCreate,
  creating,
  createValues,
  stationMapData,
  redTideData,
  redTideRisk,
  stats,
  stationChains,
  statusSummary,
  extractCrossLinks,
  auditStatus,
  auditDetail,
  auditMessage,
  resetFilters,
  exportRows,
  openCreate,
  submitCreate,
  runAction,
  openAudit,
  continueAuditSubmission,
  switchMigration,
  reload,
} = useWorkbench(props.moduleKey)
</script>

<style scoped>
.dashboard-panel,
.redtide-panel,
.station-map-panel {
  background: linear-gradient(135deg, #e8f4fd 0%, #f0f8ff 100%);
  border: 1px solid #bdd7ee;
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.dash-title {
  margin: 0 0 12px;
  font-size: 15px;
  color: #1a5276;
  border-bottom: 2px solid #3498db;
  padding-bottom: 6px;
}
.cross-chain-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
}
.chain-card {
  background: #fff;
  border-radius: 6px;
  padding: 10px 12px;
  border-left: 3px solid #3498db;
}
.chain-label {
  font-size: 13px;
  color: #555;
}
.chain-value {
  display: block;
  font-size: 20px;
  font-weight: 700;
  color: #1a5276;
  margin: 4px 0;
}
.chain-detail {
  font-size: 11px;
  color: #888;
}
.redtide-header-bar {
  display: flex;
  gap: 16px;
  margin-bottom: 10px;
  align-items: center;
}
.risk-badge {
  padding: 4px 12px;
  border-radius: 4px;
  font-size: 13px;
}
.risk-badge.high { background: #fde8e8; color: #c0392b; border: 1px solid #e74c3c; }
.risk-badge.medium { background: #fef5e7; color: #e67e22; border: 1px solid #f39c12; }
.risk-badge.low { background: #e8f8f0; color: #27ae60; border: 1px solid #2ecc71; }
.redtide-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 8px;
}
.redtide-card {
  background: #fff;
  border-radius: 5px;
  padding: 10px;
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.redtide-card.severe { border-left: 3px solid #e74c3c; }
.redtide-card.warning { border-left: 3px solid #f39c12; }
.rt-area { display: flex; justify-content: space-between; }
.rt-severity { font-size: 11px; padding: 1px 6px; border-radius: 3px; }
.severe .rt-severity { background: #fde8e8; color: #c0392b; }
.warning .rt-severity { background: #fef5e7; color: #e67e22; }
.station-map-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px;
}
.station-card {
  background: #fff;
  border-radius: 6px;
  padding: 10px;
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.station-card.active { border-left: 3px solid #27ae60; }
.station-card.built { border-left: 3px solid #3498db; }
.station-card.pending { border-left: 3px solid #95a5a6; }
.station-card-head { display: flex; justify-content: space-between; align-items: center; }
.station-status-tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 3px;
}
.active .station-status-tag { background: #e8f8f0; color: #27ae60; }
.built .station-status-tag { background: #e8f4fd; color: #3498db; }
.pending .station-status-tag { background: #f5f5f5; color: #7f8c8d; }
.station-coords { color: #888; font-size: 11px; }
.station-data-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 2px 6px;
  font-size: 10px;
  color: #666;
}
.data-complete { color: #3498db; font-weight: 600; font-size: 11px; }
.red-tide-warn {
  background: #fde8e8;
  color: #c0392b;
  padding: 2px 6px;
  border-radius: 3px;
  font-size: 10px;
  display: inline-block;
  width: fit-content;
}
.cross-link-tag {
  display: inline-block;
  background: #e8f4fd;
  color: #2980b9;
  font-size: 10px;
  padding: 1px 5px;
  margin: 1px 2px;
  border-radius: 3px;
  white-space: nowrap;
}
.cross-links-cell {
  max-width: 180px;
  overflow: hidden;
}
.cross-links-cell .cross-link-tag {
  display: block;
  margin: 1px 0;
}
.audit-panel {
  background: #fbfbf2;
  border: 1px solid #e6d9a8;
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.audit-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.audit-migration-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.audit-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 3px;
  font-size: 11px;
  background: #eef1f5;
  color: #34495e;
}
.audit-badge.ok { background: #e8f8f0; color: #27ae60; }
.audit-badge.warn { background: #fef5e7; color: #e67e22; }
.audit-summary {
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #555;
  margin: 8px 0;
}
.audit-message { font-size: 12px; color: #1a5276; margin: 6px 0; }
.audit-detail { margin-top: 10px; }
.audit-detail-head {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: center;
  font-size: 13px;
  padding: 8px 0;
  border-bottom: 1px dashed #d9c98a;
}
.audit-block { margin-top: 12px; }
.audit-block h4 { margin: 0 0 6px; font-size: 13px; color: #7a6b2e; }
.audit-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 4px; }
.audit-list li {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
  font-size: 12px;
  background: #fff;
  border-left: 3px solid #d9c98a;
  border-radius: 4px;
  padding: 6px 8px;
}
.audit-receipt {
  background: #fff;
  border: 1px solid #e6d9a8;
  border-radius: 6px;
  padding: 10px;
  font-size: 12px;
  margin-bottom: 8px;
}
.audit-receipt header { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 6px; }
.audit-receipt p { margin: 4px 0; }
.audit-source-tag {
  display: inline-block;
  background: #e8f4fd;
  color: #2980b9;
  padding: 1px 6px;
  margin: 1px 2px;
  border-radius: 3px;
}
.audit-validation { color: #8a7d3f; }
</style>