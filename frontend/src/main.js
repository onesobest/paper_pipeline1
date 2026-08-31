import "./styles.css";

const state = {
  jobs: [],
  downloadActivity: { downloading_items: 0, queued_items: 0, running_jobs: 0, queued_jobs: 0 },
  currentJobId: null,
  currentJob: null,
  query: "",
  status: "all",
  pollTimer: null,
  selectedPdf: "",
  exportStatus: null,
  duplicateResolver: null,
  selectedUploadCheck: null,
  uploadCheckToken: 0,
  view: "downloads",
  metadataItems: [],
  metadataQuery: "",
  metadataStatus: "all",
  audits: [],
  currentAuditId: null,
  auditItems: [],
  auditItemsLoading: false,
  auditKnowledgeBase: "",
  auditFilteredSummary: { total: 0, completed: 0, relevant: 0, irrelevant: 0, manual_review: 0, suggested_quarantine: 0, ocr_required: 0, identity_mismatch: 0, identity_unverified: 0, broken: 0 },
  auditStatus: "manual_review",
  auditOffset: 0,
  auditLimit: 200,
  auditItemsRequestToken: 0,
  quarantineItems: [],
  problemMetadataExport: null,
  libraryStats: {
    vaccine_vector: 0,
    antigen_antibody_detection: 0,
    total: 0,
  },
  ocrStatus: { enabled: false, configured: false, healthy: false, message: "未检查" },
  overviewTimer: null,
};

const statusLabels = {
  queued: "排队",
  running: "运行",
  downloading: "下载中",
  finished: "完成",
  success: "成功",
  failed: "失败",
  broken: "损坏",
  timeout: "超时",
  skipped: "跳过",
  interrupted: "中断",
  paused: "已暂停",
  error: "异常",
};

const itemStatuses = ["all", "queued", "downloading", "success", "failed", "broken", "timeout"];
const knowledgeBaseLabels = {
  vaccine_vector: "疫苗载体",
  antigen_antibody_detection: "抗原抗体检测",
};
const sourceLabels = {
  cnki: "CNKI",
  wos: "WOS",
  unknown: "未知来源",
};
const languageLabels = {
  zh: "中文",
  en: "英文",
};
const metadataStatusLabels = {
  pending: "未生成",
  queued: "等待解析",
  running: "解析中",
  finished: "已完成",
  error: "生成失败",
  interrupted: "已中断",
};
const auditResultLabels = {
  manual_review: "待人工复核（尚未移动）",
  suggested_quarantine: "建议隔离（尚未移动）",
  identity_mismatch: "身份不匹配（已确认 DOI B，保留证据）",
  identity_unverified: "身份待验证（保留正式目录）",
  identity_repaired: "身份已自动修复，等待复审",
  ocr_required: "需要OCR",
  deferred: "已暂缓",
  expert_review: "待专家复核",
  confirmed_irrelevant: "已确认不相关",
  confirmed_mismatch: "已确认身份不匹配",
  confirmed_broken: "已确认损坏",
  passed: "自动通过",
  quarantined: "已隔离",
  checking: "已移入复核区",
  restored: "已恢复",
};
const identityStatusLabels = {
  passed: "身份匹配",
  mismatch: "身份不匹配",
  manual_review: "身份待确认",
  unverified: "身份待验证",
  broken: "PDF损坏",
  not_checked: "未核验身份",
};
const relevanceStatusLabels = {
  accepted: "相关",
  rejected: "不相关",
  manual_review: "相关性待确认",
};

document.querySelector("#app").innerHTML = `
  <main class="shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="mark">P</div>
        <div>
          <h1>论文处理</h1>
          <span id="server-state">连接中</span>
        </div>
      </div>
      <nav class="primary-nav" aria-label="功能菜单">
        <button type="button" class="active" data-view="downloads">下载任务</button>
        <button type="button" data-view="metadata">论文元数据</button>
        <button type="button" data-view="quality">质量审核</button>
      </nav>
      <section class="library-summary" aria-label="知识库成功论文统计">
        <div class="library-summary-head">
          <strong>成功 PDF 总量</strong>
          <span id="library-total">0</span>
        </div>
        <div class="library-total-card">
          <span>疫苗载体</span>
          <b id="library-vaccine-count">0</b>
        </div>
        <div class="library-total-card">
          <span>抗原抗体检测</span>
          <b id="library-antigen-count">0</b>
        </div>
      </section>
      <form id="upload-form" class="upload download-side-content">
        <div id="upload-dropzone" class="dropzone" tabindex="0">
          <input id="file-input" name="file" type="file" accept=".csv,.xlsx" />
          <div class="dropzone-copy">
            <strong>拖拽文件到这里</strong>
            <span id="selected-file-name">支持 CSV / XLSX，也可点击选择</span>
          </div>
        </div>
        <div id="selected-upload-card" class="selected-upload-card hidden"></div>
        <div class="upload-actions">
          <button id="upload-submit" type="submit">上传</button>
          <button id="clear-upload" type="button" class="clear-upload">清空</button>
        </div>
      </form>
      <details class="directory-import download-side-content">
        <summary>从本机文件夹 / ZIP 批量导入</summary>
        <form id="local-directory-import-form">
          <label class="field-label">
            选择本机 CSV 文件夹（自动包含所有子文件夹）
            <input id="local-folder-input" type="file" accept=".csv,text/csv" multiple webkitdirectory directory />
          </label>
          <label class="field-label">
            或上传 CSV ZIP 压缩包
            <input id="local-zip-input" type="file" accept=".zip,application/zip" />
          </label>
          <span class="directory-import-help">文件将上传到服务器 data/imports/ 后递归扫描；相同 CSV 内容会自动跳过，不会读取本机路径。</span>
          <button id="local-directory-import-submit" type="submit">上传并递归扫描下载</button>
          <div id="local-directory-import-result" class="directory-import-result hidden"></div>
        </form>
      </details>
      <details class="directory-import download-side-content">
        <summary>从 CSV 目录批量下载</summary>
        <form id="directory-import-form">
          <label class="field-label">
            CSV 目录（自动扫描所有子目录）
            <input id="csv-directory" type="text" placeholder="例如：D:\\QCYZ\\Paper\\concatenate DOI\\outputs" autocomplete="off" />
          </label>
          <label class="field-label">
            PDF 下载根目录
            <input id="batch-download-root" type="text" placeholder="默认使用 data/pdfs" autocomplete="off" />
          </label>
          <span class="directory-import-help">填写运行后端这台电脑上的目录。已处理过的相同 CSV 会自动跳过。</span>
          <button id="directory-import-submit" type="submit">扫描并开始下载</button>
          <div id="directory-import-result" class="directory-import-result hidden"></div>
        </form>
      </details>
      <div id="download-side-head" class="side-head download-side-content">
        <span>任务</span>
        <button id="refresh-jobs" type="button" class="icon-button" title="刷新">↻</button>
      </div>
      <div id="jobs-list" class="jobs-list download-side-content"></div>
      <div id="metadata-side-help" class="metadata-side-help view-hidden">
        <strong>论文元数据</strong>
        <span>审核临时元数据保存在 data/audit_metadata；此页只下载最终确认收录的知识库 Excel。</span>
      </div>
      <div id="quality-side-help" class="metadata-side-help quality-side-panel view-hidden">
        <strong>质量审核</strong>
        <span>每个 CSV 下载批次（包括“重试失败项”）完成后立即审核；三类问题论文自动移动到对应目录，但不会删除PDF。</span>
        <div class="quality-history-head">
          <strong>审核记录</strong>
          <span id="quality-audit-count">0 次</span>
        </div>
        <div id="quality-audit-list" class="quality-audit-list">
          <div class="quality-audit-empty">尚无审核记录</div>
        </div>
      </div>
    </aside>

    <section id="downloads-view" class="main-panel">
      <header class="job-header">
        <div class="title-block">
          <h2 id="job-title">未选择任务</h2>
          <div id="job-meta" class="subtle">-</div>
          <div id="job-save-path" class="save-path">保存路径：-</div>
        </div>
        <div class="actions">
          <button id="pause-job" type="button" class="secondary" disabled>暂停下载</button>
          <button id="resume-job" type="button" class="secondary" disabled>继续下载</button>
          <button id="retry-failed" type="button" class="secondary" disabled>重试失败项</button>
          <button id="export-success" type="button" class="secondary" disabled>导出成功PDF</button>
          <a id="export-download" class="secondary disabled" href="#" download>下载ZIP</a>
          <span id="export-status" class="export-status">未导出</span>
        </div>
      </header>

      <section class="metrics">
        <div class="metric"><b id="metric-total">0</b><span>总数</span></div>
        <div class="metric ok"><div class="metric-value"><b id="metric-success">0</b><em id="metric-success-rate">0%</em></div><span id="metric-success-label">当前保留成功</span></div>
        <div id="metric-failed-card" class="metric danger"><div class="metric-value"><b id="metric-failed">0</b><em id="metric-failed-rate">0%</em></div><span id="metric-failed-label">阶段失败</span></div>
        <div id="metric-broken-card" class="metric warn" title="当前渠道取得的文件未通过PDF校验；下载流程未结束时还会继续尝试其他渠道"><div class="metric-value"><b id="metric-broken">0</b><em id="metric-broken-rate">0%</em></div><span id="metric-broken-label">阶段损坏</span></div>
        <div class="metric"><b id="metric-active">0</b><span>当前任务下载中</span></div>
      </section>

      <div class="progress-line">
        <span id="progress-label">0 / 0</span>
        <div class="progress-track"><div id="progress-fill"></div></div>
      </div>

      <section class="download-source-summary">
        <div id="download-source-summary"></div>
        <div id="phase-strip" class="validation-phase-strip"></div>
      </section>

      <section class="work-area">
        <div class="table-panel">
          <div class="toolbar">
            <div id="status-tabs" class="tabs"></div>
            <input id="search-input" type="search" placeholder="搜索 DOI" />
          </div>
          <div class="table-scroll">
            <table class="download-table">
              <thead>
                <tr>
                  <th>DOI</th>
                  <th>状态</th>
                  <th>下载来源</th>
                  <th>详情</th>
                  <th>PDF</th>
                </tr>
              </thead>
              <tbody id="items-body"></tbody>
            </table>
          </div>
        </div>

        <aside class="preview">
          <div class="preview-head">
            <span>PDF 预览</span>
            <a id="open-pdf" target="_blank" rel="noreferrer" class="secondary disabled">打开</a>
          </div>
          <iframe id="pdf-frame" title="PDF 预览"></iframe>
          <div id="preview-empty" class="empty-state">暂无预览</div>
        </aside>
      </section>
    </section>
    <section id="metadata-view" class="main-panel metadata-view view-hidden">
      <header class="job-header metadata-header">
        <div class="title-block">
          <h2>论文元数据</h2>
          <div class="subtle">最终知识库 Excel：只包含自动通过或人工确认保留、身份无异常且 PDF 仍存在的论文</div>
          <div class="save-path">最终目录：data/paper_metadata/ · 审核临时目录：data/audit_metadata/</div>
        </div>
        <div class="actions">
          <button id="refresh-metadata" type="button" class="secondary">刷新</button>
        </div>
      </header>

      <section class="metrics metadata-metrics">
        <div class="metric"><b id="metadata-csv-count">0</b><span>原始 DOI CSV</span></div>
        <div class="metric ok"><b id="metadata-pdf-count">0</b><span>成功 PDF</span></div>
        <div class="metric"><b id="metadata-running-count">0</b><span>解析中/排队</span></div>
        <div class="metric ok"><b id="metadata-finished-count">0</b><span>已生成 Excel</span></div>
      </section>

      <section class="metadata-content">
        <div class="toolbar metadata-toolbar">
          <div class="metadata-filter-group">
            <select id="metadata-status-filter" aria-label="筛选解析状态">
              <option value="all">全部状态</option>
              <option value="pending">未生成</option>
              <option value="queued">等待解析</option>
              <option value="running">解析中</option>
              <option value="finished">已完成</option>
              <option value="error">生成失败</option>
              <option value="interrupted">已中断</option>
            </select>
            <input id="metadata-search" type="search" placeholder="搜索 CSV、知识库或来源" />
          </div>
          <span id="metadata-updated-at" class="subtle">尚未刷新</span>
        </div>
        <div class="table-scroll metadata-table-scroll">
          <table class="metadata-table">
            <thead>
              <tr>
                <th>原始 DOI CSV</th>
                <th>分类</th>
                <th>成功 PDF</th>
                <th>解析进度</th>
                <th>状态</th>
                <th>完成时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody id="metadata-body"></tbody>
          </table>
        </div>
      </section>
    </section>
    <section id="quality-view" class="main-panel metadata-view view-hidden">
      <header class="job-header metadata-header">
        <div class="title-block">
          <h2>论文质量审核</h2>
          <div class="subtle">每个 CSV 批次下载或“重试失败项”完成后，后台立即审核该批次并更新论文元数据；全库重新审核会同时扫描正式库、复核区、隔离区和身份不匹配区</div>
          <div class="save-path">自动分流：待人工复核 → data/check/；建议隔离 → data/quarantine/；疑似身份不匹配 → data/Identity mismatch/。仅移动，不删除PDF，可预览和恢复。</div>
        </div>
        <div id="ocr-status" class="save-path">远程 OCR：正在检查…</div>
        <div class="actions">
          <input id="quality-reviewer" class="reviewer-input" value="人工审核" aria-label="审核人" />
          <select id="audit-kb"><option value="">全部知识库</option><option value="antigen_antibody_detection">抗原抗体检测</option><option value="vaccine_vector">疫苗载体</option></select>
          <button id="start-issue-audit" type="button" class="issue-audit-action">重新审核问题目录</button>
          <button id="start-audit" type="button">重新审核全部论文</button>
          <button id="refresh-quality" type="button" class="secondary">刷新</button>
        </div>
      </header>

      <section class="quality-grid">
        <article class="quality-card problem-metadata-card">
          <div class="quality-card-head">
            <div><h3>问题目录元数据 Excel</h3><span>只读取 data/check、data/quarantine 和 data/Identity mismatch；不会移动、重命名或修改 PDF。</span></div>
            <div class="quality-actions"><button id="start-problem-metadata-export" type="button">生成三张 Excel</button><button id="refresh-problem-metadata-export" type="button" class="secondary">刷新</button></div>
          </div>
          <div id="problem-metadata-summary" class="audit-summary">尚未生成问题目录元数据 Excel</div>
          <div id="problem-metadata-groups" class="problem-metadata-groups"></div>
        </article>

        <article class="quality-card">
          <div class="quality-card-head audit-card-head">
            <div><h3>下载后论文库审计</h3><span>从左侧“审核记录”选择批次；同一文件未变化时不会重复审核，三类问题论文完成后自动分流</span></div>
            <div class="quality-actions audit-filter-actions">
              <select id="audit-status"><option value="manual_review">待人工复核（尚未移动）</option><option value="suggested_quarantine">建议隔离（尚未移动）</option><option value="identity_mismatch">身份不匹配（已确认 DOI B）</option><option value="identity_unverified">身份待验证（保留正式目录）</option><option value="ocr_required">需要OCR</option><option value="deferred">已暂缓</option><option value="expert_review">待专家复核</option><option value="confirmed_irrelevant">已确认不相关</option><option value="confirmed_mismatch">已确认身份不匹配</option><option value="confirmed_broken">已确认损坏</option><option value="checking">已自动移入复核区</option><option value="quarantined">已自动隔离/移入身份不匹配区</option><option value="passed">自动通过（保留在正式库）</option><option value="">全部状态</option></select>
              <div class="audit-filter-buttons"><button id="audit-bulk-action" class="secondary hidden" type="button"></button><button id="audit-prev" class="secondary" type="button">上一页</button><button id="audit-next" class="secondary" type="button">下一页</button></div>
            </div>
          </div>
          <div id="audit-summary" class="audit-summary">请选择或创建审计任务</div>
          <div class="table-scroll quality-table-scroll"><table class="metadata-table audit-results-table"><thead><tr><th>PDF / DOI</th><th>身份与相关性</th><th>审核状态</th><th>操作</th></tr></thead><tbody id="audit-body"></tbody></table></div>
        </article>

        <article class="quality-card">
          <div class="quality-card-head"><div><h3>隔离与身份不匹配区</h3><span>可预览已移动 PDF；“恢复到PDF原目录”指恢复到移动前的 data/pdfs/... 或该任务自定义下载目录</span></div><b id="quarantine-count">0</b></div>
          <div class="table-scroll quality-table-scroll"><table class="metadata-table quarantine-table"><colgroup><col class="reason-column"><col class="path-column"><col class="current-path-column"><col class="status-column"><col class="actions-column"></colgroup><thead><tr><th>原因</th><th>原PDF路径</th><th>当前存放路径</th><th>状态</th><th>操作</th></tr></thead><tbody id="quarantine-body"></tbody></table></div>
        </article>
      </section>
    </section>
    <div id="detail-modal" class="modal hidden" role="dialog" aria-modal="true">
      <div class="modal-box">
        <div class="modal-head">
          <strong>任务详情</strong>
          <button id="close-detail" type="button" class="icon-button">×</button>
        </div>
        <div id="detail-doi" class="detail-doi"></div>
        <pre id="detail-message"></pre>
      </div>
    </div>
    <div id="duplicate-modal" class="modal hidden" role="dialog" aria-modal="true">
      <div class="modal-box duplicate-modal-box">
        <div class="modal-head">
          <strong>重复上传</strong>
          <button id="close-duplicate" type="button" class="icon-button">×</button>
        </div>
        <div class="duplicate-body">
          <p id="duplicate-message"></p>
          <div id="duplicate-matches" class="duplicate-matches"></div>
        </div>
        <div class="modal-actions">
          <button id="cancel-duplicate" type="button" class="secondary">取消</button>
          <button id="confirm-duplicate" type="button" class="danger-action">确认下载</button>
        </div>
      </div>
    </div>
  </main>
`;

const el = {
  serverState: document.querySelector("#server-state"),
  navButtons: document.querySelectorAll("[data-view]"),
  downloadsView: document.querySelector("#downloads-view"),
  metadataView: document.querySelector("#metadata-view"),
  qualityView: document.querySelector("#quality-view"),
  downloadSideContent: document.querySelectorAll(".download-side-content"),
  metadataSideHelp: document.querySelector("#metadata-side-help"),
  qualitySideHelp: document.querySelector("#quality-side-help"),
  qualityAuditList: document.querySelector("#quality-audit-list"),
  qualityAuditCount: document.querySelector("#quality-audit-count"),
  qualityReviewer: document.querySelector("#quality-reviewer"),
  ocrStatus: document.querySelector("#ocr-status"),
  auditKb: document.querySelector("#audit-kb"),
  startIssueAudit: document.querySelector("#start-issue-audit"),
  startAudit: document.querySelector("#start-audit"),
  refreshQuality: document.querySelector("#refresh-quality"),
  auditStatus: document.querySelector("#audit-status"),
  auditBulkAction: document.querySelector("#audit-bulk-action"),
  auditPrev: document.querySelector("#audit-prev"),
  auditNext: document.querySelector("#audit-next"),
  auditSummary: document.querySelector("#audit-summary"),
  auditBody: document.querySelector("#audit-body"),
  quarantineCount: document.querySelector("#quarantine-count"),
  quarantineBody: document.querySelector("#quarantine-body"),
  startProblemMetadataExport: document.querySelector("#start-problem-metadata-export"),
  refreshProblemMetadataExport: document.querySelector("#refresh-problem-metadata-export"),
  problemMetadataSummary: document.querySelector("#problem-metadata-summary"),
  problemMetadataGroups: document.querySelector("#problem-metadata-groups"),
  libraryTotal: document.querySelector("#library-total"),
  libraryVaccineCount: document.querySelector("#library-vaccine-count"),
  libraryAntigenCount: document.querySelector("#library-antigen-count"),
  form: document.querySelector("#upload-form"),
  dropzone: document.querySelector("#upload-dropzone"),
  file: document.querySelector("#file-input"),
  selectedFileName: document.querySelector("#selected-file-name"),
  selectedUploadCard: document.querySelector("#selected-upload-card"),
  uploadSubmit: document.querySelector("#upload-submit"),
  clearUpload: document.querySelector("#clear-upload"),
  localDirectoryImportForm: document.querySelector("#local-directory-import-form"),
  localFolderInput: document.querySelector("#local-folder-input"),
  localZipInput: document.querySelector("#local-zip-input"),
  localDirectoryImportSubmit: document.querySelector("#local-directory-import-submit"),
  localDirectoryImportResult: document.querySelector("#local-directory-import-result"),
  directoryImportForm: document.querySelector("#directory-import-form"),
  csvDirectory: document.querySelector("#csv-directory"),
  batchDownloadRoot: document.querySelector("#batch-download-root"),
  directoryImportSubmit: document.querySelector("#directory-import-submit"),
  directoryImportResult: document.querySelector("#directory-import-result"),
  jobsList: document.querySelector("#jobs-list"),
  refresh: document.querySelector("#refresh-jobs"),
  pause: document.querySelector("#pause-job"),
  resume: document.querySelector("#resume-job"),
  retryFailed: document.querySelector("#retry-failed"),
  exportSuccess: document.querySelector("#export-success"),
  exportDownload: document.querySelector("#export-download"),
  exportStatus: document.querySelector("#export-status"),
  phases: document.querySelector("#phase-strip"),
  downloadSourceSummary: document.querySelector("#download-source-summary"),
  title: document.querySelector("#job-title"),
  meta: document.querySelector("#job-meta"),
  savePath: document.querySelector("#job-save-path"),
  search: document.querySelector("#search-input"),
  tabs: document.querySelector("#status-tabs"),
  body: document.querySelector("#items-body"),
  progressLabel: document.querySelector("#progress-label"),
  progressFill: document.querySelector("#progress-fill"),
  pdfFrame: document.querySelector("#pdf-frame"),
  openPdf: document.querySelector("#open-pdf"),
  previewEmpty: document.querySelector("#preview-empty"),
  modal: document.querySelector("#detail-modal"),
  closeDetail: document.querySelector("#close-detail"),
  detailDoi: document.querySelector("#detail-doi"),
  detailMessage: document.querySelector("#detail-message"),
  duplicateModal: document.querySelector("#duplicate-modal"),
  closeDuplicate: document.querySelector("#close-duplicate"),
  cancelDuplicate: document.querySelector("#cancel-duplicate"),
  confirmDuplicate: document.querySelector("#confirm-duplicate"),
  duplicateMessage: document.querySelector("#duplicate-message"),
  duplicateMatches: document.querySelector("#duplicate-matches"),
  refreshMetadata: document.querySelector("#refresh-metadata"),
  metadataStatusFilter: document.querySelector("#metadata-status-filter"),
  metadataSearch: document.querySelector("#metadata-search"),
  metadataUpdatedAt: document.querySelector("#metadata-updated-at"),
  metadataBody: document.querySelector("#metadata-body"),
  metadataMetrics: {
    csv: document.querySelector("#metadata-csv-count"),
    pdf: document.querySelector("#metadata-pdf-count"),
    running: document.querySelector("#metadata-running-count"),
    finished: document.querySelector("#metadata-finished-count"),
  },
  metrics: {
    total: document.querySelector("#metric-total"),
    success: document.querySelector("#metric-success"),
    successRate: document.querySelector("#metric-success-rate"),
    successLabel: document.querySelector("#metric-success-label"),
    failed: document.querySelector("#metric-failed"),
    failedRate: document.querySelector("#metric-failed-rate"),
    failedLabel: document.querySelector("#metric-failed-label"),
    failedCard: document.querySelector("#metric-failed-card"),
    broken: document.querySelector("#metric-broken"),
    brokenRate: document.querySelector("#metric-broken-rate"),
    brokenLabel: document.querySelector("#metric-broken-label"),
    brokenCard: document.querySelector("#metric-broken-card"),
    active: document.querySelector("#metric-active"),
  },
};

el.form.addEventListener("submit", uploadFile);
el.file.addEventListener("change", inspectSelectedFile);
el.clearUpload.addEventListener("click", clearSelectedUpload);
el.localDirectoryImportForm.addEventListener("submit", importLocalCsvBundle);
el.directoryImportForm.addEventListener("submit", importCsvDirectory);
el.dropzone.addEventListener("click", (event) => {
  if (event.target !== el.file) el.file.click();
});
el.dropzone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    el.file.click();
  }
});
["dragenter", "dragover"].forEach((type) => {
  el.dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    el.dropzone.classList.add("drag-over");
  });
});
["dragleave", "drop"].forEach((type) => {
  el.dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    el.dropzone.classList.remove("drag-over");
  });
});
el.dropzone.addEventListener("drop", (event) => {
  const file = Array.from(event.dataTransfer?.files || []).find(isSupportedUploadFile);
  if (!file) {
    alert("请选择 .csv 或 .xlsx 文件");
    return;
  }
  const transfer = new DataTransfer();
  transfer.items.add(file);
  el.file.files = transfer.files;
  inspectSelectedFile();
});
el.refresh.addEventListener("click", refreshAll);
el.pause.addEventListener("click", pauseJob);
el.resume.addEventListener("click", resumeJob);
el.retryFailed.addEventListener("click", retryFailedItems);
el.exportSuccess.addEventListener("click", startSuccessExport);
el.closeDetail.addEventListener("click", closeDetail);
el.closeDuplicate.addEventListener("click", () => closeDuplicateConfirm(false));
el.cancelDuplicate.addEventListener("click", () => closeDuplicateConfirm(false));
el.confirmDuplicate.addEventListener("click", () => closeDuplicateConfirm(true));
el.navButtons.forEach((button) => {
  button.addEventListener("click", () => setView(button.dataset.view));
});
el.refreshMetadata.addEventListener("click", loadMetadata);
el.refreshQuality.addEventListener("click", loadQuality);
el.startProblemMetadataExport.addEventListener("click", startProblemMetadataExport);
el.refreshProblemMetadataExport.addEventListener("click", loadProblemMetadataExport);
el.startIssueAudit.addEventListener("click", startIssueAudit);
el.startAudit.addEventListener("click", startAudit);
el.auditKb.addEventListener("change", async () => {
  state.auditKnowledgeBase = el.auditKb.value;
  state.auditOffset = 0;
  const request = loadAuditItems();
  renderQuality();
  await request;
  renderQuality();
});
el.auditStatus.addEventListener("change", async () => {
  state.auditStatus = el.auditStatus.value;
  state.auditOffset = 0;
  const request = loadAuditItems();
  renderQuality();
  await request;
  renderQuality();
});
el.auditBulkAction.addEventListener("click", () => bulkAuditAction());
el.auditPrev.addEventListener("click", async () => {
  state.auditOffset = Math.max(0, state.auditOffset - state.auditLimit);
  const request = loadAuditItems();
  renderQuality();
  await request; renderQuality();
});
el.auditNext.addEventListener("click", async () => {
  if (state.auditItems.length < state.auditLimit) return;
  state.auditOffset += state.auditLimit;
  const request = loadAuditItems();
  renderQuality();
  await request; renderQuality();
});
el.metadataStatusFilter.addEventListener("change", () => {
  state.metadataStatus = el.metadataStatusFilter.value;
  renderMetadata();
});
el.metadataSearch.addEventListener("input", () => {
  state.metadataQuery = el.metadataSearch.value.trim().toLowerCase();
  renderMetadata();
});
el.modal.addEventListener("click", (event) => {
  if (event.target === el.modal) closeDetail();
});
el.duplicateModal.addEventListener("click", (event) => {
  if (event.target === el.duplicateModal) closeDuplicateConfirm(false);
});
el.search.addEventListener("input", () => {
  state.query = el.search.value.trim().toLowerCase();
  renderItems();
});

function initTabs() {
  el.tabs.innerHTML = itemStatuses
    .map((status) => `<button type="button" data-status="${status}">${status === "all" ? "全部" : statusLabels[status]}</button>`)
    .join("");
  el.tabs.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      state.status = button.dataset.status;
      renderTabs();
      renderItems();
    });
  });
  renderTabs();
}

function renderTabs() {
  el.tabs.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("active", button.dataset.status === state.status);
  });
}

function isSupportedUploadFile(file) {
  return /\.(csv|xlsx)$/i.test(file?.name || "");
}

function renderSelectedFile(check = state.selectedUploadCheck) {
  const file = el.file.files[0];
  el.selectedFileName.textContent = file ? file.name : "支持 CSV / XLSX，也可点击选择";
  el.clearUpload.disabled = !file;
  if (!file) {
    el.selectedUploadCard.className = "selected-upload-card hidden";
    el.selectedUploadCard.innerHTML = "";
    return;
  }

  const duplicate = Boolean(check?.duplicate_upload);
  const statusText = check?.checking ? "检查中" : `已上传 ${Number(check?.previous_count || 0)} 次`;
  const totalText = check?.total ? ` · ${Number(check.total).toLocaleString()} DOI` : "";
  const sizeText = formatBytes(file.size);
  const badge = duplicate ? `<em class="duplicate-badge">重复</em>` : "";
  const errorText = check?.error ? `<span class="selected-file-error">${escapeHtml(check.error)}</span>` : "";
  el.selectedUploadCard.className = `selected-upload-card ${duplicate ? "duplicate" : ""}`;
  el.selectedUploadCard.innerHTML = `
    <div class="selected-file-row">
      <strong>${escapeHtml(file.name)}</strong>
      <span>${statusText}${totalText}</span>
      ${badge}
      <small>${sizeText}</small>
    </div>
    ${errorText}
  `;
}

async function inspectSelectedFile() {
  const file = el.file.files[0];
  state.selectedUploadCheck = null;
  const token = ++state.uploadCheckToken;
  renderSelectedFile({ checking: Boolean(file) });
  if (!file) return;
  try {
    const check = await checkUpload(file);
    if (token !== state.uploadCheckToken) return;
    state.selectedUploadCheck = check;
    renderSelectedFile(check);
  } catch (error) {
    if (token !== state.uploadCheckToken) return;
    state.selectedUploadCheck = { error: error.message, previous_count: 0, duplicate_upload: false };
    renderSelectedFile(state.selectedUploadCheck);
  }
}

function clearSelectedUpload() {
  state.uploadCheckToken += 1;
  state.selectedUploadCheck = null;
  el.file.value = "";
  renderSelectedFile();
}

async function uploadFile(event) {
  event.preventDefault();
  const file = el.file.files[0];
  if (!file) return;
  const button = el.uploadSubmit;
  button.disabled = true;
  button.textContent = "检查重复中";
  try {
    const check = state.selectedUploadCheck && !state.selectedUploadCheck.error ? state.selectedUploadCheck : await checkUpload(file);
    if (check.duplicate_upload) {
      const confirmed = await confirmDuplicateUpload(check);
      if (!confirmed) return;
    }
    button.textContent = "上传中";
    const payload = await createUploadJob(file);
    state.currentJobId = payload.job_id;
    clearSelectedUpload();
    await refreshAll();
    startPolling();
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "上传";
  }
}

async function checkUpload(file) {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch("/api/uploads/check", { method: "POST", body: formData });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "重复检查失败");
  return payload;
}

async function createUploadJob(file) {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch("/api/jobs", { method: "POST", body: formData });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "上传失败");
  return payload;
}

async function importLocalCsvBundle(event) {
  event.preventDefault();
  const folderFiles = Array.from(el.localFolderInput.files || []);
  const archive = el.localZipInput.files[0];
  if (!folderFiles.length && !archive) {
    alert("请选择本机 CSV 文件夹，或选择一个 ZIP 压缩包");
    return;
  }
  if (folderFiles.length && archive) {
    alert("请只选择文件夹或 ZIP 其中一种方式");
    return;
  }
  const button = el.localDirectoryImportSubmit;
  button.disabled = true;
  button.textContent = "正在上传并扫描";
  el.localDirectoryImportResult.className = "directory-import-result";
  el.localDirectoryImportResult.textContent = "正在上传到服务器并递归扫描 CSV……";
  try {
    const formData = new FormData();
    if (archive) {
      formData.append("archive", archive);
    } else {
      for (const file of folderFiles) formData.append("files", file, file.webkitRelativePath || file.name);
    }
    formData.append("download_root", el.batchDownloadRoot.value.trim());
    const response = await fetch("/api/directory-imports/upload", { method: "POST", body: formData });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "本机文件夹上传失败");
    renderDirectoryImportResult(el.localDirectoryImportResult, payload, true);
    if ((payload.job_ids || []).length) {
      state.currentJobId = payload.job_ids[0];
      await refreshAll();
      startPolling();
    }
  } catch (error) {
    el.localDirectoryImportResult.innerHTML = `<span class="selected-file-error">${escapeHtml(error.message)}</span>`;
  } finally {
    button.disabled = false;
    button.textContent = "上传并递归扫描下载";
  }
}

function renderDirectoryImportResult(target, payload, uploaded = false) {
  const counts = payload.counts || {};
  const problemFiles = (payload.details || []).filter((item) => ["unclassified", "invalid"].includes(item.status)).slice(0, 8);
  const problemHtml = problemFiles.length
    ? `<details><summary>查看未导入文件</summary>${problemFiles.map((item) => `<span title="${escapeHtml(item.message || "")}">${escapeHtml(item.path)}：${escapeHtml(item.message || "未导入")}</span>`).join("")}</details>`
    : "";
  const received = uploaded ? `<span>服务器已接收 ${Number(payload.received_files || 0).toLocaleString()} 个 CSV；可在服务器导入目录保留原始上传文件。</span>` : "";
  target.innerHTML = `
    <strong>扫描完成：${Number(counts.found || 0).toLocaleString()} 个 CSV</strong>
    ${received}
    <span>新建任务 ${Number(counts.imported || 0).toLocaleString()}；跳过历史 CSV ${Number(counts.previously_processed || 0).toLocaleString()}</span>
    <span>疫苗载体 ${Number(counts.vaccine_vector || 0).toLocaleString()} DOI；抗原抗体检测 ${Number(counts.antigen_antibody_detection || 0).toLocaleString()} DOI</span>
    <span>无法分类 ${Number(counts.unclassified || 0).toLocaleString()}；文件无效 ${Number(counts.invalid || 0).toLocaleString()}</span>
    ${problemHtml}
  `;
}

async function loadDirectoryImportConfig() {
  try {
    const response = await fetch("/api/directory-imports/config");
    const payload = await response.json();
    if (response.ok && !el.batchDownloadRoot.value) {
      el.batchDownloadRoot.value = payload.default_download_root || "";
    }
  } catch {
    // The field can still be entered manually when the backend is restarting.
  }
}

async function importCsvDirectory(event) {
  event.preventDefault();
  const csvDirectory = el.csvDirectory.value.trim();
  const downloadRoot = el.batchDownloadRoot.value.trim();
  if (!csvDirectory) {
    alert("请先输入 CSV 目录地址");
    return;
  }
  if (!downloadRoot) {
    alert("请先输入 PDF 下载根目录");
    return;
  }

  const button = el.directoryImportSubmit;
  button.disabled = true;
  button.textContent = "正在递归扫描";
  el.directoryImportResult.className = "directory-import-result";
  el.directoryImportResult.textContent = "正在扫描 CSV，并检查历史处理记录……";
  try {
    const response = await fetch("/api/directory-imports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ csv_directory: csvDirectory, download_root: downloadRoot }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "CSV 目录扫描失败");
    const counts = payload.counts || {};
    const problemFiles = (payload.details || []).filter((item) => ["unclassified", "invalid"].includes(item.status)).slice(0, 8);
    const problemHtml = problemFiles.length
      ? `<details><summary>查看未导入文件</summary>${problemFiles.map((item) => `<span title="${escapeHtml(item.message || "")}">${escapeHtml(item.path)}：${escapeHtml(item.message || "未导入")}</span>`).join("")}</details>`
      : "";
    el.directoryImportResult.innerHTML = `
      <strong>扫描完成：${Number(counts.found || 0).toLocaleString()} 个 CSV</strong>
      <span>新建任务 ${Number(counts.imported || 0).toLocaleString()}；跳过历史 CSV ${Number(counts.previously_processed || 0).toLocaleString()}</span>
      <span>疫苗载体 ${Number(counts.vaccine_vector || 0).toLocaleString()} DOI；抗原抗体检测 ${Number(counts.antigen_antibody_detection || 0).toLocaleString()} DOI</span>
      <span>无法分类 ${Number(counts.unclassified || 0).toLocaleString()}；文件无效 ${Number(counts.invalid || 0).toLocaleString()}</span>
      ${problemHtml}
    `;
    if ((payload.job_ids || []).length) {
      state.currentJobId = payload.job_ids[0];
      await refreshAll();
      startPolling();
    }
  } catch (error) {
    el.directoryImportResult.innerHTML = `<span class="selected-file-error">${escapeHtml(error.message)}</span>`;
  } finally {
    button.disabled = false;
    button.textContent = "扫描并开始下载";
  }
}

async function retryFailedItems() {
  if (!state.currentJobId) return;
  const button = el.retryFailed;
  button.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${jobPath(state.currentJobId)}/retry`, { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "重试失败项失败");
    await loadJob(state.currentJobId);
    startPolling();
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
  }
}

async function resumeJob() {
  if (!state.currentJobId) return;
  el.resume.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${jobPath(state.currentJobId)}/resume`, { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "继续下载失败");
    await loadJob(state.currentJobId);
    startPolling();
  } catch (error) {
    alert(error.message);
  } finally {
    el.resume.disabled = false;
  }
}

async function startSuccessExport() {
  if (!state.currentJobId) return;
  el.exportSuccess.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${jobPath(state.currentJobId)}/export/success`, { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "导出失败");
    state.exportStatus = payload;
    renderExportStatus();
    startPolling();
  } catch (error) {
    alert(error.message);
  } finally {
    renderExportStatus();
  }
}

async function pauseJob() {
  if (!state.currentJobId) return;
  el.pause.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${jobPath(state.currentJobId)}/pause`, { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "暂停下载失败");
    await loadJob(state.currentJobId);
    alert("已停止领取新的 DOI；当前正在执行的少量下载请求完成后，任务将保持暂停。");
  } catch (error) {
    alert(error.message);
  } finally {
    renderJob();
  }
}

function setView(view) {
  state.view = ["metadata", "quality"].includes(view) ? view : "downloads";
  const metadataActive = state.view === "metadata";
  const qualityActive = state.view === "quality";
  const downloadsActive = state.view === "downloads";
  el.downloadsView.classList.toggle("view-hidden", !downloadsActive);
  el.metadataView.classList.toggle("view-hidden", !metadataActive);
  el.qualityView.classList.toggle("view-hidden", !qualityActive);
  el.downloadSideContent.forEach((node) => node.classList.toggle("view-hidden", !downloadsActive));
  el.metadataSideHelp.classList.toggle("view-hidden", !metadataActive);
  el.qualitySideHelp.classList.toggle("view-hidden", !qualityActive);
  el.navButtons.forEach((button) => button.classList.toggle("active", button.dataset.view === state.view));
  if (metadataActive) {
    stopPolling();
    loadMetadata();
  } else if (qualityActive) {
    stopPolling();
    loadQuality();
  } else {
    refreshAll().then(() => {
      if (state.currentJob && !["finished", "error", "review_required"].includes(state.currentJob.status)) startPolling();
    });
  }
}

async function loadLibraryStats() {
  try {
    const response = await fetch("/api/library-stats");
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "统计加载失败");
    state.libraryStats = payload;
    renderLibraryStats();
  } catch {
    // 保留上一次成功统计，避免短暂网络波动让累计数跳回 0。
  }
}

function renderLibraryStats() {
  if (state.libraryStats.source === "initializing" && state.libraryStats.scanning) {
    el.libraryVaccineCount.textContent = "统计中…";
    el.libraryAntigenCount.textContent = "统计中…";
    el.libraryTotal.textContent = "统计中…";
    return;
  }
  el.libraryVaccineCount.textContent = Number(state.libraryStats.vaccine_vector || 0).toLocaleString();
  el.libraryAntigenCount.textContent = Number(state.libraryStats.antigen_antibody_detection || 0).toLocaleString();
  el.libraryTotal.textContent = Number(state.libraryStats.total || 0).toLocaleString();
}

async function loadMetadata() {
  try {
    el.refreshMetadata.disabled = true;
    const response = await fetch("/api/metadata");
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "论文元数据加载失败");
    state.metadataItems = payload.items || [];
    el.metadataUpdatedAt.textContent = `更新时间：${new Date().toLocaleString()}`;
    renderMetadata();
  } catch (error) {
    if (state.view === "metadata") el.metadataUpdatedAt.textContent = error.message;
  } finally {
    el.refreshMetadata.disabled = false;
  }
}

async function loadQuality() {
  try {
    el.refreshQuality.disabled = true;
    const [auditsResponse, quarantineResponse, ocrResponse, problemMetadataResponse] = await Promise.all([
      fetch("/api/audits"),
      fetch("/api/quarantine"),
      fetch("/api/ocr/status"),
      fetch("/api/problem-metadata/exports/latest"),
    ]);
    const [audits, quarantine, ocr, problemMetadata] = await Promise.all([
      auditsResponse.json(), quarantineResponse.json(), ocrResponse.json(), problemMetadataResponse.json(),
    ]);
    if (!auditsResponse.ok) throw new Error(audits.error || "审计任务加载失败");
    if (!quarantineResponse.ok) throw new Error(quarantine.error || "隔离区加载失败");
    state.audits = audits.items || [];
    state.quarantineItems = quarantine.items || [];
    state.problemMetadataExport = problemMetadataResponse.ok ? (problemMetadata.item || null) : null;
    state.ocrStatus = ocrResponse.ok ? ocr : { enabled: false, configured: false, healthy: false, message: ocr.error || "OCR 状态读取失败" };
    const activeAudit = state.audits.find((item) => ["queued", "running"].includes(item.status));
    const selectedAudit = state.audits.find((item) => item.id === state.currentAuditId);
    if (activeAudit && (!selectedAudit || selectedAudit.status === "error")) {
      state.currentAuditId = activeAudit.id;
      state.auditOffset = 0;
    }
    if (!state.currentAuditId && state.audits.length) state.currentAuditId = state.audits[0].id;
    if (state.currentAuditId && !state.audits.some((item) => item.id === state.currentAuditId)) {
      state.currentAuditId = state.audits[0]?.id || null;
    }
    await loadAuditItems();
    renderQuality();
  } catch (error) {
    if (state.view === "quality") alert(error.message);
  } finally {
    el.refreshQuality.disabled = false;
  }
}

async function loadAuditItems() {
  const requestToken = ++state.auditItemsRequestToken;
  state.auditItemsLoading = true;
  state.auditItems = [];
  if (!state.currentAuditId) {
    state.auditFilteredSummary = { total: 0, completed: 0, relevant: 0, irrelevant: 0, manual_review: 0, suggested_quarantine: 0, ocr_required: 0, identity_mismatch: 0, identity_unverified: 0, broken: 0 };
    state.auditItemsLoading = false;
    return;
  }
  const requestedAuditId = state.currentAuditId;
  const requestedStatus = state.auditStatus;
  const requestedKnowledgeBase = state.auditKnowledgeBase;
  const requestedOffset = state.auditOffset;
  const params = new URLSearchParams({ limit: String(state.auditLimit), offset: String(state.auditOffset) });
  if (requestedStatus) params.set("status", requestedStatus);
  if (requestedKnowledgeBase) params.set("knowledge_base", requestedKnowledgeBase);
  const summaryParams = new URLSearchParams();
  if (requestedKnowledgeBase) summaryParams.set("knowledge_base", requestedKnowledgeBase);
  try {
    const [response, summaryResponse] = await Promise.all([
      fetch(`/api/audits/${jobPath(requestedAuditId)}/items?${params}`),
      fetch(`/api/audits/${jobPath(requestedAuditId)}/summary?${summaryParams}`),
    ]);
    const [payload, summary] = await Promise.all([response.json(), summaryResponse.json()]);
    if (!response.ok) throw new Error(payload.error || "审计记录加载失败");
    if (!summaryResponse.ok) throw new Error(summary.error || "审计汇总加载失败");
    if (
      requestToken !== state.auditItemsRequestToken
      || requestedAuditId !== state.currentAuditId
      || requestedStatus !== state.auditStatus
      || requestedKnowledgeBase !== state.auditKnowledgeBase
      || requestedOffset !== state.auditOffset
    ) return;
    state.auditItems = payload.items || [];
    state.auditFilteredSummary = summary;
    state.auditItemsLoading = false;
  } catch (error) {
    if (requestToken === state.auditItemsRequestToken) state.auditItemsLoading = false;
    throw error;
  }
}

function renderQuality() {
  const ocr = state.ocrStatus || {};
  const ocrLabel = ocr.healthy ? "已连接" : (ocr.configured ? "连接异常" : "未配置");
  el.ocrStatus.textContent = `远程 PaddleOCR：${ocrLabel} · 仅扫描普通全文提取失败的 PDF · 并发 ${Number(ocr.workers || 0)} · 最多 ${Number(ocr.max_pages || 0)} 页 · ${ocr.message || ""}`;
  renderAudits();
  renderQuarantine();
  renderProblemMetadataExport();
}

async function loadProblemMetadataExport() {
  try {
    el.refreshProblemMetadataExport.disabled = true;
    const response = await fetch("/api/problem-metadata/exports/latest");
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "问题目录导出状态加载失败");
    state.problemMetadataExport = payload.item || null;
    renderProblemMetadataExport();
  } catch (error) {
    if (state.view === "quality") alert(error.message);
  } finally {
    el.refreshProblemMetadataExport.disabled = false;
  }
}

function renderProblemMetadataExport() {
  const task = state.problemMetadataExport;
  const running = ["queued", "running"].includes(task?.status);
  el.startProblemMetadataExport.disabled = running;
  el.startProblemMetadataExport.textContent = running ? "正在生成…" : (task ? "重新生成三张 Excel" : "生成三张 Excel");
  if (!task) {
    el.problemMetadataSummary.textContent = "尚未生成。生成过程仅读取问题目录及已有审核/元数据记录。";
    el.problemMetadataGroups.innerHTML = "";
    return;
  }
  const total = Number(task.total || 0);
  const completed = Number(task.completed || 0);
  const percent = total ? Math.min(100, Math.round(completed * 100 / total)) : (task.status === "finished" ? 100 : 0);
  const status = statusLabels[task.status] || task.status;
  el.problemMetadataSummary.innerHTML = `<div class="audit-progress-block ${task.status === "finished" ? "is-finished" : (task.status === "error" ? "is-error" : "is-running")}">
    <div class="audit-progress-head"><strong>${completed.toLocaleString()} / ${total.toLocaleString()}</strong><span class="audit-progress-percent">${escapeHtml(status)} · ${percent}%</span></div>
    <div class="audit-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}"><i style="width:${percent}%"></i></div>
    <span>阶段：${escapeHtml(problemMetadataStageLabel(task.stage))} · 已匹配 ${Number(task.matched || 0).toLocaleString()} · 待人工确认 ${Number(task.unmatched || 0).toLocaleString()} · 失败 ${Number(task.failed || 0).toLocaleString()}<br>${escapeHtml(task.message || "")}</span>
  </div>`;
  const labels = { check: "check", quarantine: "quarantine", identity_mismatch: "Identity mismatch" };
  el.problemMetadataGroups.innerHTML = (task.groups || []).map((group) => {
    const groupTotal = Number(group.total || 0);
    const groupCompleted = Number(group.completed || 0);
    const groupPercent = groupTotal ? Math.min(100, Math.round(groupCompleted * 100 / groupTotal)) : (group.status === "finished" ? 100 : 0);
    const download = group.status === "finished"
      ? `<a class="secondary" href="/api/problem-metadata/exports/${jobPath(task.id)}/download/${group.category}" download>下载 ${escapeHtml(group.category)}_metadata.xlsx</a>`
      : "";
    return `<article class="problem-metadata-group"><div><strong>${escapeHtml(labels[group.category] || group.category)}</strong><small>${groupCompleted.toLocaleString()} / ${groupTotal.toLocaleString()} · 已匹配 ${Number(group.matched || 0).toLocaleString()} · 待确认 ${Number(group.unmatched || 0).toLocaleString()}</small><div class="metadata-progress-track"><i style="width:${groupPercent}%"></i></div><small>${escapeHtml(group.message || "等待开始")}</small></div><div class="quality-actions"><span class="badge metadata-${escapeHtml(group.status)}">${escapeHtml(statusLabels[group.status] || group.status)}</span>${download}</div></article>`;
  }).join("");
}

function problemMetadataStageLabel(stage) {
  return { queued: "排队中", scanning: "扫描文件", writing: "写入 Excel", finished: "已完成", error: "发生错误" }[stage] || stage || "等待开始";
}

async function startProblemMetadataExport() {
  if (!confirm("将扫描三个问题目录并生成三张 Excel。该操作只读取 PDF、审核记录和现有元数据，不会移动或修改 PDF。确定开始吗？")) return;
  try {
    el.startProblemMetadataExport.disabled = true;
    const response = await fetch("/api/problem-metadata/exports", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "问题目录元数据任务启动失败");
    state.problemMetadataExport = payload.item || state.problemMetadataExport;
    renderProblemMetadataExport();
    await loadQuality();
  } catch (error) {
    alert(error.message);
  } finally {
    if (el.startProblemMetadataExport.isConnected) el.startProblemMetadataExport.disabled = false;
  }
}

function renderAudits() {
  el.auditKb.value = state.auditKnowledgeBase;
  el.auditStatus.value = state.auditStatus;
  el.auditPrev.disabled = state.auditItemsLoading || state.auditOffset === 0;
  el.auditNext.disabled = state.auditItemsLoading || state.auditItems.length < state.auditLimit;
  renderAuditHistory();
  const audit = state.audits.find((item) => item.id === state.currentAuditId);
  const bulkConfig = state.auditStatus === "suggested_quarantine"
    ? { label: "全部隔离", className: "danger-action" }
    : (state.auditStatus === "manual_review"
      ? { label: "全部复核", className: "secondary" }
      : (state.auditStatus === "identity_mismatch"
        ? { label: "重新核验身份不匹配", className: "secondary" }
        : null));
  el.auditBulkAction.className = bulkConfig ? bulkConfig.className : "secondary hidden";
  el.auditBulkAction.textContent = bulkConfig?.label || "";
  el.auditBulkAction.disabled = !audit || audit.status !== "finished" || state.auditItemsLoading;
  const filtered = state.auditKnowledgeBase ? state.auditFilteredSummary : null;
  const filterLabel = knowledgeBaseLabels[state.auditKnowledgeBase] || "全部知识库";
  // Old records created before per-CSV binding used the global incremental
  // scanner.  Do not present them as CSV batch audits: their totals can span
  // more than one download task.
  const auditScope = audit?.mode === "full"
    ? "全库完整审核"
    : (audit?.mode === "issue_only"
      ? "问题目录重新审核（不含正式库）"
      : (audit?.paper_job_id ? "CSV批次审核" : "历史全局增量审核"));
  const auditTrigger = audit?.automatic ? "后端自动触发" : "人工发起";
  const strategyLabel = audit?.strategy === "metadata_first" ? "Excel 元数据优先" : "PDF 完整扫描（旧任务）";
  const auditTotal = Number(filtered?.total ?? audit?.total ?? 0);
  const auditCompleted = Number(filtered?.completed ?? audit?.completed ?? 0);
  const auditPercent = auditTotal > 0
    ? Math.min(100, Math.round((auditCompleted / auditTotal) * 100))
    : (audit?.status === "finished" ? 100 : 0);
  const auditStateClass = audit?.status === "finished"
    ? "is-finished"
    : (audit?.status === "error" ? "is-error" : "is-running");
  const reportQuery = state.auditKnowledgeBase ? `?knowledge_base=${encodeURIComponent(state.auditKnowledgeBase)}` : "";
  const canDeleteAudit = ["finished", "error"].includes(audit?.status);
  el.auditSummary.innerHTML = audit
    ? `<div class="audit-progress-block ${auditStateClass}">
         <div class="audit-progress-head">
           <strong>${auditCompleted.toLocaleString()} / ${auditTotal.toLocaleString()}</strong>
           <span class="audit-progress-percent">${escapeHtml(statusLabels[audit.status] || audit.status)} · ${auditPercent}%</span>
         </div>
         <div class="audit-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${auditPercent}">
           <i style="width:${auditPercent}%"></i>
         </div>
         <span>${auditScope}（${auditTrigger}） · ${strategyLabel} · 当前筛选：${escapeHtml(filterLabel)}<br>相关性统计：相关 ${Number(filtered?.relevant ?? audit.relevant ?? 0).toLocaleString()} · 不相关 ${Number(filtered?.irrelevant ?? audit.irrelevant ?? 0).toLocaleString()}<br>本次判定与自动分流：待复核 ${Number(filtered?.manual_review ?? audit.manual_review ?? 0).toLocaleString()}（→ data/check） · 建议隔离 ${Number(filtered?.suggested_quarantine ?? audit.suggested_quarantine ?? 0).toLocaleString()}（→ data/quarantine） · 身份不匹配 ${Number(filtered?.identity_mismatch ?? audit.identity_mismatch ?? 0).toLocaleString()}（→ data/Identity mismatch） · 身份待验证 ${Number(filtered?.identity_unverified ?? audit.identity_unverified ?? 0).toLocaleString()}（保留正式目录） · 需要OCR ${Number(filtered?.ocr_required ?? audit.ocr_required ?? 0).toLocaleString()}（暂不移动）</span>
         <span>Excel 快速判定 ${Number(filtered?.metadata_fast ?? audit.metadata_fast ?? 0).toLocaleString()} · PDF 补充核验 ${Number(filtered?.pdf_fallback ?? audit.pdf_fallback ?? 0).toLocaleString()} · 其中全文扫描 ${Number(filtered?.fulltext_scanned ?? audit.fulltext_scanned ?? 0).toLocaleString()} · 缺少 Excel 元数据 ${Number(filtered?.metadata_missing ?? audit.metadata_missing ?? 0).toLocaleString()}</span>
         <span>${escapeHtml(audit.message || "")}</span>
       </div>
       ${audit.status === "running" ? `<button class="secondary" data-audit-task="pause">暂停扫描</button>` : ""}
       ${["paused", "error"].includes(audit.status) ? `<button class="secondary" data-audit-task="resume">${audit.status === "error" ? "修复后继续扫描" : "继续扫描"}</button>` : ""}
       <a class="secondary" href="/api/audits/${jobPath(audit.id)}/report.csv${reportQuery}" download>导出当前筛选CSV</a>
       ${canDeleteAudit ? `
         <button class="danger-action" data-delete-audit="${escapeHtml(audit.id)}">仅删除审核记录</button>
         <button class="secondary" data-delete-reaudit="${escapeHtml(audit.id)}">删除并重新审核</button>
       ` : ""}`
    : "请选择或创建审计任务";
  const selectedStatusLabel = auditResultLabels[state.auditStatus] || "全部状态";
  el.auditBody.innerHTML = state.auditItemsLoading
    ? `<tr><td colspan="4" class="metadata-empty">正在加载“${escapeHtml(selectedStatusLabel)}”论文…</td></tr>`
    : state.auditItems.length
    ? state.auditItems.map((item) => {
        const canQuarantine = ["confirmed_irrelevant", "confirmed_mismatch", "confirmed_broken"].includes(item.audit_status);
        const methodLabel = item.audit_method === "metadata_excel" ? "Excel 元数据快速判定" : (item.audit_method === "pdf_ocr" ? "远程 PaddleOCR 全文扫描" : (item.audit_method === "pdf_fulltext" ? "PDF 全文扫描" : "PDF 补充核验"));
        const fulltextLabel = ["pdf_fulltext", "pdf_ocr"].includes(item.audit_method)
          ? `<small>全文：${escapeHtml(item.fulltext_quality || "未记录")} · ${Number(item.fulltext_extracted_pages || 0)}/${Number(item.fulltext_scanned_pages || 0)} 页有文字 · ${Number(item.fulltext_characters || 0).toLocaleString()} 字符</small>`
          : "";
        return `<tr>
          <td><strong>${escapeHtml(item.expected_doi || "数据库无DOI")}</strong><small title="${escapeHtml(item.pdf_path)}">${escapeHtml(fileName(item.pdf_path))}</small></td>
          <td><span>身份：${escapeHtml(identityStatusLabels[item.identity_status] || item.identity_status || "-")} · 相关性：${escapeHtml(relevanceStatusLabels[item.relevance_status] || item.relevance_status || "-")}</span><small>方式：${methodLabel} · 元数据：${escapeHtml(item.metadata_completeness || "未记录")}</small>${fulltextLabel}<small>${escapeHtml(item.reason || "")}</small>${item.identity_repair_status ? `<small>重新匹配：${escapeHtml(item.identity_repair_status)}${item.identity_repair_reason ? ` · ${escapeHtml(item.identity_repair_reason)}` : ""}</small>` : ""}</td>
          <td><span class="badge ${escapeHtml(item.audit_status || "")}">审核结果：${escapeHtml(auditResultLabels[item.audit_status] || item.audit_status || "-")}</span><small>${escapeHtml(item.reviewed_by || "未人工审核")}</small></td>
          <td><div class="quality-actions quality-table-actions">
            <a class="secondary" href="/api/audits/items/${item.id}/pdf" target="_blank">查看PDF</a>
            <button data-audit-review="${item.id}" data-decision="relevant">保留</button>
            <button class="secondary" data-audit-review="${item.id}" data-decision="irrelevant">不相关</button>
            <button class="secondary" data-audit-review="${item.id}" data-decision="identity_mismatch">身份不匹配</button>
            <button class="secondary" data-audit-review="${item.id}" data-decision="deferred">暂缓</button>
            <button class="secondary" data-audit-review="${item.id}" data-decision="expert_review">转专家</button>
            ${canQuarantine ? `<button class="danger-action" data-quarantine="${item.id}">移入隔离区</button>` : ""}
          </div></td>
        </tr>`;
      }).join("")
    : `<tr><td colspan="4" class="metadata-empty">“${escapeHtml(selectedStatusLabel)}”状态下共有 0 篇论文</td></tr>`;
  el.auditBody.querySelectorAll("[data-audit-review]").forEach((button) => {
    button.addEventListener("click", () => reviewAudit(button.dataset.auditReview, button.dataset.decision));
  });
  el.auditBody.querySelectorAll("[data-quarantine]").forEach((button) => {
    button.addEventListener("click", () => quarantineAuditItem(button.dataset.quarantine));
  });
  el.auditSummary.querySelectorAll("[data-audit-task]").forEach((button) => {
    button.addEventListener("click", () => controlAudit(button.dataset.auditTask, button));
  });
  el.auditSummary.querySelectorAll("[data-delete-audit]").forEach((button) => {
    button.addEventListener("click", () => deleteAudit(button.dataset.deleteAudit, false, button));
  });
  el.auditSummary.querySelectorAll("[data-delete-reaudit]").forEach((button) => {
    button.addEventListener("click", () => deleteAudit(button.dataset.deleteReaudit, true, button));
  });
}

function renderAuditHistory() {
  el.qualityAuditCount.textContent = `${state.audits.length.toLocaleString()} 次`;
  if (!state.audits.length) {
    el.qualityAuditList.innerHTML = `<div class="quality-audit-empty">尚无审核记录</div>`;
    return;
  }
  el.qualityAuditList.innerHTML = state.audits.map((audit) => {
    const modeLabel = audit.mode === "full"
      ? "全库完整审核"
      : (audit.mode === "issue_only"
        ? "问题目录重新审核"
        : (audit.paper_job_id ? "CSV批次审核" : "历史全局增量审核"));
    const statusLabel = statusLabels[audit.status] || audit.status;
    const timestamp = audit.created_at ? new Date(audit.created_at * 1000) : null;
    const dateLabel = timestamp
      ? timestamp.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })
      : "时间未知";
    const batchLabel = audit.paper_job_id
      ? `<small title="${escapeHtml(audit.paper_job_id)}">CSV批次：${escapeHtml(audit.paper_job_id)}</small>`
      : "";
    return `
      <button type="button" class="quality-audit-record ${audit.id === state.currentAuditId ? "active" : ""}" data-audit-id="${escapeHtml(audit.id)}">
        <span class="quality-audit-record-head"><strong>${escapeHtml(dateLabel)} · ${modeLabel}</strong><em class="audit-record-status ${escapeHtml(audit.status)}">${escapeHtml(statusLabel)}</em></span>
        <span class="quality-audit-record-progress">${Number(audit.completed || 0).toLocaleString()} / ${Number(audit.total || 0).toLocaleString()}</span>
        ${batchLabel}
        <small>相关性：相关 ${Number(audit.relevant || 0).toLocaleString()} · 不相关 ${Number(audit.irrelevant || 0).toLocaleString()}<br>本次分流：复核区 ${Number(audit.manual_review || 0).toLocaleString()} · 隔离区 ${Number(audit.suggested_quarantine || 0).toLocaleString()} · 身份不匹配区 ${Number(audit.identity_mismatch || 0).toLocaleString()}</small>
      </button>`;
  }).join("");
  el.qualityAuditList.querySelectorAll("[data-audit-id]").forEach((record) => {
    record.addEventListener("click", async () => {
      state.currentAuditId = record.dataset.auditId || null;
      state.auditOffset = 0;
      await loadAuditItems();
      renderQuality();
    });
  });
}

function renderQuarantine() {
  el.quarantineCount.textContent = state.quarantineItems.filter((item) => item.status === "quarantined").length.toLocaleString();
  el.quarantineBody.innerHTML = state.quarantineItems.length
    ? state.quarantineItems.map((item) => `<tr>
        <td>${escapeHtml(item.reason)}</td>
        <td class="quality-path-cell"><small title="${escapeHtml(item.original_path)}">${escapeHtml(item.original_path)}</small></td>
        <td class="quality-path-cell"><small title="${escapeHtml(item.quarantine_path)}">${escapeHtml(item.quarantine_path)}</small></td>
        <td><span class="badge">${escapeHtml(item.status)}</span></td>
        <td><div class="quality-actions quality-table-actions">${item.status === "quarantined"
          ? `<a class="secondary" href="/api/quarantine/${item.id}/pdf" target="_blank">预览PDF</a><button class="secondary" data-restore="${item.id}" title="恢复到移动前的PDF下载目录">恢复到PDF原目录</button>`
          : "已恢复"}</div></td>
      </tr>`).join("")
    : `<tr><td colspan="5" class="metadata-empty">隔离区没有记录</td></tr>`;
  el.quarantineBody.querySelectorAll("[data-restore]").forEach((button) => {
    button.addEventListener("click", () => restoreQuarantine(button.dataset.restore));
  });
}

async function startAudit() {
  if (!confirm("将按当前规则完整审核正式库、复核区、隔离区和身份不匹配区中的全部 PDF；检测完成后会重新分流，但不会删除 PDF。已经位于正确问题目录的 PDF 不会被重复移动。确定开始吗？")) return;
  const response = await postJson("/api/audits", {
    knowledge_base: el.auditKb.value,
    mode: "full",
  });
  state.currentAuditId = response.audit_id;
  await loadQuality();
}

async function startIssueAudit() {
  if (!confirm("只重新审核 data/check、data/quarantine 和 data/Identity mismatch 中的 PDF，不会扫描 data/pdfs 正式库。审核结束后将按当前规则重新分流：通过的论文恢复至正式库；不会删除 PDF。确定开始吗？")) return;
  const response = await postJson("/api/audits", {
    knowledge_base: el.auditKb.value,
    mode: "issue_only",
  });
  state.currentAuditId = response.audit_id;
  await loadQuality();
}

async function controlAudit(action, button) {
  if (!state.currentAuditId) return;
  const originalText = button?.textContent || "";
  if (button) {
    button.disabled = true;
    button.textContent = action === "resume" ? "正在继续…" : "正在暂停…";
  }
  try {
    await postJson(`/api/audits/${jobPath(state.currentAuditId)}/${action}`, {});
    await loadQuality();
  } catch (error) {
    alert(`操作失败：${error.message}`);
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}

async function deleteAudit(auditId, reaudit, button) {
  const audit = state.audits.find((item) => item.id === auditId);
  const scope = audit?.knowledge_base ? (knowledgeBaseLabels[audit.knowledge_base] || audit.knowledge_base) : "全部知识库";
  const actionDescription = reaudit
    ? "删除旧记录后，将立即对同一范围的现存 PDF 重新审核；三类问题论文自动移动到对应目录，但不会删除PDF。"
    : "只删除审核任务和审核结果，删除后不会自动重新审核。";
  const fileNotice = reaudit
    ? "不会永久删除 PDF；重新审核完成后会自动移动三类问题论文，且都可恢复。"
    : "不会删除或移动任何 PDF。";
  if (!confirm(`确定处理这次“${scope}”审核任务吗？\n\n${actionDescription}\n${fileNotice}`)) return;

  const originalText = button?.textContent || "";
  if (button) {
    button.disabled = true;
    button.textContent = reaudit ? "正在重新创建…" : "正在删除…";
  }
  try {
    if (!reaudit) {
      const capabilityResponse = await fetch("/api/directory-imports/config");
      if (!capabilityResponse.ok) {
        throw new Error("当前仍是旧版后端。为避免旧接口误创建重审任务，请先重启后端，再执行“仅删除审核记录”。");
      }
    }
    const endpoint = reaudit
      ? `/api/audits/${jobPath(auditId)}/delete-and-reaudit`
      : `/api/audits/${jobPath(auditId)}`;
    let response = await fetch(endpoint, { method: reaudit ? "POST" : "DELETE" });
    let payload = await response.json().catch(() => ({}));
    if (reaudit && response.status === 404) {
      // Compatibility with a backend process started before the split audit routes were added.
      response = await fetch(`/api/audits/${jobPath(auditId)}`, { method: "DELETE" });
      payload = await response.json().catch(() => ({}));
    }
    if (!response.ok) throw new Error(payload.error || "删除审核记录失败");
    state.currentAuditId = reaudit ? (payload.reaudit_id || null) : null;
    state.auditOffset = 0;
    await loadQuality();
    alert(reaudit
      ? "旧审核记录已删除，新的审核任务已经创建；完成后会自动分流三类问题论文，但不会删除PDF。"
      : "审核记录已删除；没有删除或移动任何 PDF，也没有创建新的审核任务。");
  } catch (error) {
    alert(`操作失败：${error.message}`);
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}

async function reviewAudit(itemId, decision) {
  const note = decision === "relevant" ? (prompt("可选：填写保留理由") || "") : (prompt("请填写审核理由：") || "");
  if (decision !== "relevant" && !note) return;
  const result = await postJson(`/api/audits/items/${itemId}/review`, { decision, reviewer: reviewerName(), note });
  if (result.metadata_refresh_queued && decision === "relevant") {
    alert("已确认保留；最终知识库 Excel 已进入自动刷新队列。");
  }
  await loadQuality();
}

async function quarantineAuditItem(itemId) {
  if (!confirm("只允许隔离已人工确认的问题论文。文件将移动到 data/quarantine，可恢复。继续吗？")) return;
  const result = await postJson(`/api/audits/items/${itemId}/quarantine`, { reviewer: reviewerName() });
  if (result.metadata_refresh_queued) alert("论文已移入隔离区，对应元数据 Excel 已进入自动重建队列。");
  await loadQuality();
}

async function bulkAuditAction() {
  const audit = state.audits.find((item) => item.id === state.currentAuditId);
  if (!audit || audit.status !== "finished") {
    alert("请等待当前审核任务完成后再执行批量移动。");
    return;
  }
  const isQuarantine = state.auditStatus === "suggested_quarantine";
  const isCheck = state.auditStatus === "manual_review";
  const isIdentity = state.auditStatus === "identity_mismatch";
  if (!isQuarantine && !isCheck && !isIdentity) return;
  const scope = state.auditKnowledgeBase
    ? (knowledgeBaseLabels[state.auditKnowledgeBase] || state.auditKnowledgeBase)
    : "全部知识库";
  const destination = isQuarantine
    ? "data/quarantine"
    : (isIdentity ? "仅这批既有身份不匹配记录" : "data/check");
  const label = isQuarantine
    ? "建议隔离"
    : (isIdentity ? "重新核验身份不匹配" : "待人工复核");
  const confirmation = isIdentity
    ? `将本次审核中“${scope}”范围内已有的身份不匹配记录重新核验。\n\n只读取 data/paper_metadata 和这批 PDF，不扫描全库；可验证 DOI A 的论文恢复正式目录，证据不足的论文保留正式目录并标记“身份待验证”，只有确认 DOI B 的论文才保留在 data/Identity mismatch 并尝试官方来源重新匹配下载。`
    : `将本次审核中“${scope}”范围内全部“${label}”论文移动到 ${destination}？\n\n该操作处理全部匹配论文，不只处理当前页面。`;
  if (!confirm(confirmation)) return;
  const originalText = el.auditBulkAction.textContent;
  el.auditBulkAction.disabled = true;
  el.auditBulkAction.textContent = isQuarantine
    ? "正在全部隔离…"
    : (isIdentity ? "正在重新核验…" : "正在全部复核…");
  try {
    const endpoint = isQuarantine
      ? "bulk-quarantine"
      : (isIdentity ? "identity-reverify" : "bulk-check");
    const result = await postJson(`/api/audits/${jobPath(audit.id)}/${endpoint}`, {
      knowledge_base: state.auditKnowledgeBase,
      reviewer: reviewerName(),
    });
    state.auditOffset = 0;
    await loadQuality();
    if (isIdentity) {
      alert(result.started
        ? `已启动身份重新核验：${Number(result.total || 0).toLocaleString()} 篇。不会扫描全库；只有确认 DOI B 的论文才会继续走官方来源重新匹配下载。`
        : "当前筛选范围没有可重新核验的身份不匹配论文，或这些论文已在处理中。"
      );
      return;
    }
    const failureDetails = (result.failures || []).slice(0, 3)
      .map((item) => `记录 ${item.item_id}：${item.error}`)
      .join("\n");
    const failureHint = result.failed
      ? `；失败 ${Number(result.failed).toLocaleString()} 篇${failureDetails ? `\n\n失败示例：\n${failureDetails}` : ""}`
      : "";
    alert(`批量处理完成：匹配 ${Number(result.matched || 0).toLocaleString()} 篇，成功移动 ${Number(result.moved || 0).toLocaleString()} 篇${failureHint}。`);
  } catch (error) {
    alert(`批量处理失败：${error.message}`);
  } finally {
    if (el.auditBulkAction.isConnected) {
      el.auditBulkAction.disabled = false;
      el.auditBulkAction.textContent = originalText;
    }
  }
}

async function restoreQuarantine(recordId) {
  if (!confirm("将论文恢复到移动前的 PDF 原下载路径（通常为 data/pdfs/...）？")) return;
  const result = await postJson(`/api/quarantine/${recordId}/restore`, { reviewer: reviewerName() });
  if (result.metadata_refresh_queued) alert("论文已恢复，对应元数据 Excel 已进入自动重建队列。");
  await loadQuality();
}

async function postJson(url, body) {
  const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "操作失败");
  return payload;
}

function reviewerName() {
  return el.qualityReviewer.value.trim() || "人工审核";
}

function formatScore(value) {
  return value === null || value === undefined ? "-" : `${Math.round(Number(value) * 100)}%`;
}

function fileName(path) {
  return String(path || "").split(/[\\/]/).pop() || "";
}

function renderMetadata() {
  const items = state.metadataItems || [];
  el.metadataMetrics.csv.textContent = items.length.toLocaleString();
  el.metadataMetrics.pdf.textContent = items
    .reduce((sum, item) => sum + Number(item.success_pdf_count || 0), 0)
    .toLocaleString();
  el.metadataMetrics.running.textContent = items
    .filter((item) => ["queued", "running"].includes(item.metadata_status))
    .length.toLocaleString();
  el.metadataMetrics.finished.textContent = items.filter((item) => item.output_exists).length.toLocaleString();

  const rows = items.filter((item) => {
    const matchesStatus = state.metadataStatus === "all" || item.metadata_status === state.metadataStatus;
    const searchable = `${item.filename || ""} ${item.id || ""} ${jobLibraryLabel(item)}`.toLowerCase();
    return matchesStatus && (!state.metadataQuery || searchable.includes(state.metadataQuery));
  });
  if (!rows.length) {
    el.metadataBody.innerHTML = `<tr><td colspan="7" class="metadata-empty">没有符合条件的 DOI CSV</td></tr>`;
    return;
  }

  el.metadataBody.innerHTML = rows
    .map((item) => {
      const total = Number(item.metadata_total || item.success_pdf_count || 0);
      const completed = Number(item.metadata_completed || 0);
      const pct = total ? Math.min(100, Math.round((completed / total) * 100)) : 0;
      const busy = ["queued", "running"].includes(item.metadata_status);
      const canGenerate = Number(item.success_pdf_count || 0) > 0;
      const regenerate = Boolean(item.output_exists || item.metadata_status !== "pending");
      const generateLabel = busy ? "处理中" : regenerate ? "重新生成" : "生成 Excel";
      const download = item.download_url
        ? `<a class="secondary metadata-action" href="${escapeHtml(item.download_url)}" download>下载 Excel</a>`
        : "";
      return `
        <tr>
          <td>
            <strong class="metadata-filename">${escapeHtml(item.filename || item.id)}</strong>
            <span class="metadata-job-id">${escapeHtml(item.id)}</span>
          </td>
          <td>${escapeHtml(jobLibraryLabel(item))}</td>
          <td><strong class="success-count">${Number(item.success_pdf_count || 0).toLocaleString()}</strong></td>
          <td>
            <div class="metadata-progress-copy"><span>${completed.toLocaleString()} / ${total.toLocaleString()}</span><em>${pct}%</em></div>
            <div class="metadata-progress-track"><i style="width:${pct}%"></i></div>
            <small>${Number(item.metadata_success || 0).toLocaleString()} 成功 · ${Number(item.metadata_failed || 0).toLocaleString()} 失败</small>
          </td>
          <td>
            <span class="badge metadata-${escapeHtml(item.metadata_status)}">${metadataStatusLabels[item.metadata_status] || item.metadata_status}</span>
            ${item.metadata_message ? `<small class="metadata-message" title="${escapeHtml(item.metadata_message)}">${escapeHtml(item.metadata_message)}</small>` : ""}
          </td>
          <td>${formatTime(item.metadata_finished_at)}</td>
          <td>
            <div class="metadata-actions">
              <button type="button" class="secondary metadata-action" data-generate="${escapeHtml(item.id)}" data-force="${regenerate ? "1" : "0"}" ${!canGenerate || busy ? "disabled" : ""}>${generateLabel}</button>
              ${download}
            </div>
          </td>
        </tr>`;
    })
    .join("");

  el.metadataBody.querySelectorAll("[data-generate]").forEach((button) => {
    button.addEventListener("click", () => startMetadataGeneration(button.dataset.generate, button.dataset.force === "1", button));
  });
}

async function startMetadataGeneration(jobId, force, button) {
  button.disabled = true;
  button.textContent = force ? "重新生成中" : "正在启动";
  try {
    const response = await fetch(`/api/metadata/${jobPath(jobId)}/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "元数据任务启动失败");
    await loadMetadata();
  } catch (error) {
    alert(error.message);
    await loadMetadata();
  }
}

async function refreshOverview() {
  await loadLibraryStats();
  if (state.view === "metadata") await loadMetadata();
  if (state.view === "quality") await loadQuality();
}

function startOverviewPolling() {
  if (state.overviewTimer) window.clearInterval(state.overviewTimer);
  state.overviewTimer = window.setInterval(refreshOverview, 2500);
}

async function refreshAll() {
  await loadJobs();
  if (state.view === "downloads" && state.currentJobId) await loadJob(state.currentJobId);
}

async function loadJobs() {
  try {
    const response = await fetch("/api/jobs");
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "加载失败");
    state.jobs = payload.jobs || [];
    state.downloadActivity = payload.download_activity || await loadGlobalDownloadActivity(state.jobs);
    if (!state.currentJobId && state.jobs.length) state.currentJobId = state.jobs[0].id;
    el.serverState.textContent = "在线";
    renderJobs();
  } catch {
    el.serverState.textContent = "离线";
  }
}

async function loadGlobalDownloadActivity(jobs) {
  const activeJobs = (jobs || []).filter((job) => ["running", "queued"].includes(job.status));
  const details = await Promise.all(activeJobs.map(async (job) => {
    try {
      const response = await fetch(`/api/jobs/${jobPath(job.id)}`);
      return response.ok ? await response.json() : null;
    } catch {
      return null;
    }
  }));
  return {
    downloading_items: details.reduce(
      (total, job) => total + (job?.items || []).filter((item) => item.status === "downloading").length,
      0,
    ),
    queued_items: details.reduce(
      (total, job) => total + (job?.items || []).filter((item) => item.status === "queued").length,
      0,
    ),
    running_jobs: activeJobs.filter((job) => job.status === "running").length,
    queued_jobs: activeJobs.filter((job) => job.status === "queued").length,
  };
}

async function loadJob(jobId) {
  const response = await fetch(`/api/jobs/${jobPath(jobId)}`);
  if (!response.ok) return;
  state.currentJob = await response.json();
  state.currentJobId = jobId;
  renderJobs();
  renderJob();
  await loadExportStatus(jobId);
  if (["finished", "error", "review_required"].includes(state.currentJob.status)) stopPolling();
  if (state.exportStatus?.status === "running") startPolling();
}

async function loadExportStatus(jobId) {
  try {
    const response = await fetch(`/api/jobs/${jobPath(jobId)}/export/success`);
    if (!response.ok) return;
    state.exportStatus = await response.json();
    renderExportStatus();
  } catch {
    state.exportStatus = null;
    renderExportStatus();
  }
}

function renderJobs() {
  if (!state.jobs.length) {
    el.jobsList.innerHTML = `<div class="empty-list">没有任务</div>`;
    return;
  }
  el.jobsList.innerHTML = state.jobs
    .map((job) => {
      const pct = job.total ? Math.round((job.completed / job.total) * 100) : 0;
      const duplicate = isDuplicateJob(job);
      const duplicateLabel = duplicate ? `<em class="duplicate-badge">重复 · 第 ${Number(job.upload_count || 1)} 次</em>` : "";
      return `
        <button type="button" class="job-card ${job.id === state.currentJobId ? "active" : ""} ${duplicate ? "duplicate" : ""}" data-id="${job.id}">
          <strong><span>${escapeHtml(job.filename)}</span>${duplicateLabel}</strong>
          <span>${jobLibraryLabel(job)} · ${statusLabels[job.status] || job.status} · ${job.completed}/${job.total} · ${pct}%</span>
          <span class="upload-count">上传次数：${Number(job.upload_count || 1)}</span>
          <i style="width:${pct}%"></i>
        </button>`;
    })
    .join("");
  el.jobsList.querySelectorAll(".job-card").forEach((card) => {
    card.addEventListener("click", () => loadJob(card.dataset.id));
  });
}

function renderJob() {
  const job = state.currentJob;
  if (!job) return;
  const active = countItems("downloading");
  const pct = job.total ? Math.round((job.completed / job.total) * 100) : 0;
  el.title.textContent = job.filename;
  const duplicateText = isDuplicateJob(job) ? ` · 重复上传 · 第 ${Number(job.upload_count || 1)} 次` : ` · 上传次数 ${Number(job.upload_count || 1)}`;
  el.meta.textContent = `${jobLibraryLabel(job)} · ${statusLabels[job.status] || job.status}${duplicateText} · ${job.message || "等待调度"} · ${formatTime(job.created_at)}`;
  el.savePath.textContent = `保存路径：${job.pdf_output_path || "-"}`;
  el.savePath.title = job.pdf_output_path || "";
  const incomplete = job.total > 0 && job.completed < job.total;
  el.pause.disabled = !incomplete || !["running", "queued"].includes(job.status);
  el.resume.disabled = !incomplete || !["paused", "error", "interrupted"].includes(job.status);
  const retryable = Number(job.failed || 0) + Number(job.broken || 0) + Number(job.timeout || 0);
  const isBusy = ["running", "queued"].includes(job.status);
  el.retryFailed.disabled = retryable <= 0 || isBusy;
  el.exportSuccess.disabled = Number(job.success || 0) <= 0;
  el.metrics.total.textContent = job.total || 0;
  el.metrics.success.textContent = job.success || 0;
  el.metrics.successRate.textContent = formatRate(job.success, job.completed);
  el.metrics.successLabel.textContent = "当前保留成功";
  el.metrics.failed.textContent = job.failed || 0;
  el.metrics.failedRate.textContent = formatRate(job.failed, job.completed);
  el.metrics.broken.textContent = job.broken || 0;
  el.metrics.brokenRate.textContent = formatRate(job.broken, job.completed);
  const allSourcesFinished = job.status === "finished";
  el.metrics.failedLabel.textContent = allSourcesFinished ? "最终失败" : "阶段失败";
  el.metrics.brokenLabel.textContent = allSourcesFinished ? "最终损坏" : "阶段损坏";
  el.metrics.failedCard.title = allSourcesFinished
    ? "全部下载渠道均未取得可用 PDF"
    : "当前渠道暂时失败；系统会在本阶段结束后继续尝试其他全部下载渠道";
  el.metrics.brokenCard.title = allSourcesFinished
    ? "全部渠道结束后，取得的文件仍未通过 PDF 统一校验"
    : "当前渠道取得的文件未通过 PDF 校验；系统会继续尝试其他全部下载渠道";
  el.metrics.active.textContent = active;
  el.progressLabel.textContent = `${job.completed || 0} / ${job.total || 0}`;
  el.progressFill.style.width = `${pct}%`;
  renderPhases();
  renderDownloadSourceSummary();
  renderExportStatus();
  renderItems();
}

function renderExportStatus() {
  const job = state.currentJob;
  const status = state.exportStatus;
  el.exportSuccess.disabled = !job || Number(job.success || 0) <= 0 || status?.status === "running";
  el.exportDownload.classList.add("disabled");
  el.exportDownload.removeAttribute("href");

  if (!job) {
    el.exportStatus.textContent = "未导出";
    return;
  }
  if (!status || status.status === "idle") {
    el.exportStatus.textContent = "未导出";
    return;
  }
  if (status.status === "running") {
    el.exportStatus.textContent = `打包中 ${status.completed || 0}/${status.total || 0}`;
    return;
  }
  if (status.status === "ready") {
    el.exportStatus.textContent = `已生成 ${status.included || 0} 个 · ${formatBytes(status.size || 0)}`;
    if (status.download_url) {
      el.exportDownload.href = status.download_url;
      el.exportDownload.classList.remove("disabled");
    }
    return;
  }
  if (status.status === "error") {
    el.exportStatus.textContent = status.message || "导出失败";
    return;
  }
  el.exportStatus.textContent = status.message || status.status;
}

function renderPhases() {
  const phases = (state.currentJob?.phases || []).filter((phase) => phase.phase_key === "validation");
  const jobIncomplete = Number(state.currentJob?.completed || 0) < Number(state.currentJob?.total || 0);
  if (jobIncomplete && phases.every((phase) => phase.status !== "running")) {
    el.phases.innerHTML = `<div class="phase-empty">当前仍有论文等待下载或正在下载；PDF 统一校验尚未开始，旧轮次校验结果已失效</div>`;
    return;
  }
  if (!phases.length) {
    el.phases.innerHTML = `<div class="phase-empty">PDF 校验将在所有下载来源处理完成后开始</div>`;
    return;
  }
  el.phases.innerHTML = phases
    .map((phase) => {
      const displayTotal = phase.total || 0;
      const displayCompleted = phase.completed || 0;
      const pct = displayTotal ? Math.round((displayCompleted / displayTotal) * 100) : 0;
      return `
        <div class="phase ${phase.status}">
          <div class="phase-head">
            <strong>${escapeHtml(phase.label)}</strong>
            <span>${statusLabels[phase.status] || phase.status} · 第 ${phase.run_id || 0} 轮</span>
          </div>
          <div class="phase-line">
            <span>${displayCompleted} / ${displayTotal}</span>
            <i><b style="width:${pct}%"></b></i>
            <em>${pct}%</em>
          </div>
          <div class="phase-counts">
            <span>通过 ${phase.success || 0}</span>
            <span>失败 ${phase.failed || 0}</span>
            <span>损坏 ${phase.broken || 0}</span>
          </div>
        </div>`;
    })
    .join("");
}

function renderDownloadSourceSummary() {
  const counts = state.currentJob?.download_source_counts || {};
  const totalSuccess = Number(state.currentJob?.success || 0);
  const preferredOrder = [
    "Sci-Hub",
    "OpenAlex",
    "PMC",
    "Europe PMC",
    "Crossref",
    "Semantic Scholar",
    "DOAJ",
    "DOI official page",
    "publisher address",
  ];
  const remaining = Object.keys(counts).filter((source) => !preferredOrder.includes(source));
  const sources = [...preferredOrder, ...remaining];
  el.downloadSourceSummary.innerHTML = `
    <strong class="download-source-title">下载来源成功统计</strong>
    <div class="download-source-cards">
      ${sources.map((source) => `
        <div class="download-source-card">
          <span>${escapeHtml(source)}</span>
          <div class="download-source-value">
            <b>${Number(counts[source] || 0).toLocaleString()}</b>
            <em>${formatRate(Number(counts[source] || 0), totalSuccess)}</em>
          </div>
        </div>`).join("")}
    </div>`;
}

function renderItems() {
  const job = state.currentJob;
  if (!job) {
    el.body.innerHTML = "";
    return;
  }
  const rows = (job.items || []).filter((item) => {
    const matchesStatus = state.status === "all" || item.status === state.status;
    const matchesQuery = !state.query || item.doi.toLowerCase().includes(state.query);
    return matchesStatus && matchesQuery;
  });
  el.body.innerHTML = rows
    .slice(0, 1000)
    .map((item) => {
      const pdfUrl = item.status === "success" ? `/api/pdfs/${jobPath(job.id)}/${item.id}` : "";
      const statusLabel = job.status !== "finished" && ["failed", "broken", "timeout"].includes(item.status)
        ? `阶段${statusLabels[item.status] || item.status}`
        : (statusLabels[item.status] || item.status);
      return `
        <tr>
          <td class="doi">${escapeHtml(item.doi)}</td>
          <td><span class="badge ${escapeHtml(item.status)}">${escapeHtml(statusLabel)}</span></td>
          <td class="download-source">${escapeHtml(item.download_source || "-")}</td>
          <td class="message">${item.error || item.identity_reason ? `<button type="button" class="detail-button" data-id="${item.id}">详情</button>` : "-"}</td>
          <td>${pdfUrl ? `<button type="button" class="link-button" data-pdf="${pdfUrl}">预览</button>` : ""}</td>
        </tr>`;
    })
    .join("");
  el.body.querySelectorAll("[data-pdf]").forEach((button) => {
    button.addEventListener("click", () => showPdf(button.dataset.pdf));
  });
  el.body.querySelectorAll("[data-id]").forEach((button) => {
    button.addEventListener("click", () => {
      const item = (state.currentJob?.items || []).find((row) => String(row.id) === button.dataset.id);
      if (item) showDetail(item);
    });
  });
}

function showPdf(url) {
  state.selectedPdf = url;
  el.pdfFrame.src = url;
  el.openPdf.href = url;
  el.openPdf.classList.remove("disabled");
  el.previewEmpty.classList.add("hidden");
}

function showDetail(item) {
  el.detailDoi.textContent = item.doi;
  const attempts = state.currentJob?.attempts?.[String(item.id)] || {};
  const lines = [];
  if (item.error) lines.push(`最终状态原因:\n${item.error}`);
  if (item.canonical_title) lines.push(`DOI官方标题：${item.canonical_title}\n标题相似度：${formatScore(item.title_similarity)}`);
  if (item.identity_reason) lines.push(`PDF身份校验：${item.identity_status || "-"}\n${item.identity_reason}`);
  Object.values(attempts).forEach((attempt) => {
    lines.push(
      `[${channelLabel(attempt.channel)}] 第 ${attempt.attempt_no} 次 · ${statusLabels[attempt.status] || attempt.status}\n${
        attempt.error || "无错误信息"
      }`,
    );
  });
  el.detailMessage.textContent = lines.join("\n\n") || "没有错误信息";
  el.modal.classList.remove("hidden");
}

function closeDetail() {
  el.modal.classList.add("hidden");
}

function confirmDuplicateUpload(check) {
  el.duplicateMessage.textContent = `检测到这个文件以前已经上传过 ${check.previous_count || 1} 次。本次将记录为第 ${check.upload_count || 2} 次上传，确认后才会开始新的下载任务。`;
  el.duplicateMatches.innerHTML = (check.matches || [])
    .map(
      (job) => `
        <div class="duplicate-match">
          <strong>${escapeHtml(job.filename || job.id)}</strong>
          <span>${jobLibraryLabel(job)} · ${statusLabels[job.status] || job.status} · ${job.completed || 0}/${job.total || 0} · ${formatTime(job.created_at)}</span>
        </div>`,
    )
    .join("");
  if (!el.duplicateMatches.innerHTML) {
    el.duplicateMatches.innerHTML = `<div class="duplicate-match"><span>没有找到可展示的历史任务，但文件指纹已存在。</span></div>`;
  }
  el.duplicateModal.classList.remove("hidden");
  return new Promise((resolve) => {
    state.duplicateResolver = resolve;
  });
}

function closeDuplicateConfirm(confirmed) {
  if (el.duplicateModal.classList.contains("hidden")) return;
  el.duplicateModal.classList.add("hidden");
  const resolver = state.duplicateResolver;
  state.duplicateResolver = null;
  if (resolver) resolver(Boolean(confirmed));
}

function countItems(status) {
  return (state.currentJob?.items || []).filter((item) => item.status === status).length;
}

function startPolling() {
  stopPolling();
  state.pollTimer = window.setInterval(refreshAll, 2500);
}

function stopPolling() {
  if (state.pollTimer) window.clearInterval(state.pollTimer);
  state.pollTimer = null;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatTime(timestamp) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString() : "-";
}

function formatRate(value, total) {
  if (!total) return "0%";
  return `${((Number(value || 0) / Number(total)) * 100).toFixed(1)}%`;
}

function formatBytes(value) {
  const bytes = Number(value || 0);
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

function jobLibraryLabel(job) {
  const knowledgeBase = knowledgeBaseLabels[job.knowledge_base] || "未分类知识库";
  const source = sourceLabels[job.source] || "未知来源";
  const language = languageLabels[job.language] || "未分类语言";
  return `${knowledgeBase}/${source}/${language}`;
}

function isDuplicateJob(job) {
  return Boolean(Number(job?.duplicate_upload || 0) || Number(job?.upload_count || 1) > 1);
}

function jobPath(jobId) {
  return encodeURIComponent(jobId || "");
}

function channelLabel(channel) {
  return {
    scihub: "渠道 1 Sci-Hub",
    validation: "PDF 校验",
    openalex: "渠道 2 OpenAlex/OA",
    library: "渠道 3 图书馆/出版社",
  }[channel] || channel;
}

initTabs();
renderSelectedFile();
renderLibraryStats();
Promise.all([refreshAll(), loadLibraryStats(), loadDirectoryImportConfig()]).then(() => {
  if (state.currentJob && !["finished", "error", "review_required"].includes(state.currentJob.status)) startPolling();
});
startOverviewPolling();
