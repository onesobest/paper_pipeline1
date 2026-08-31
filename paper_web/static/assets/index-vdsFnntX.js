(function(){const r=document.createElement("link").relList;if(r&&r.supports&&r.supports("modulepreload"))return;for(const o of document.querySelectorAll('link[rel="modulepreload"]'))i(o);new MutationObserver(o=>{for(const d of o)if(d.type==="childList")for(const u of d.addedNodes)u.tagName==="LINK"&&u.rel==="modulepreload"&&i(u)}).observe(document,{childList:!0,subtree:!0});function s(o){const d={};return o.integrity&&(d.integrity=o.integrity),o.referrerPolicy&&(d.referrerPolicy=o.referrerPolicy),o.crossOrigin==="use-credentials"?d.credentials="include":o.crossOrigin==="anonymous"?d.credentials="omit":d.credentials="same-origin",d}function i(o){if(o.ep)return;o.ep=!0;const d=s(o);fetch(o.href,d)}})();const a={jobs:[],downloadActivity:{downloading_items:0,queued_items:0,running_jobs:0,queued_jobs:0},currentJobId:null,currentJob:null,query:"",status:"all",pollTimer:null,selectedPdf:"",exportStatus:null,duplicateResolver:null,selectedUploadCheck:null,uploadCheckToken:0,view:"downloads",metadataItems:[],metadataQuery:"",metadataStatus:"all",audits:[],currentAuditId:null,auditItems:[],auditItemsLoading:!1,auditKnowledgeBase:"",auditFilteredSummary:{total:0,completed:0,relevant:0,irrelevant:0,manual_review:0,suggested_quarantine:0,ocr_required:0,identity_mismatch:0,identity_unverified:0,broken:0},auditStatus:"manual_review",auditOffset:0,auditLimit:200,auditItemsRequestToken:0,quarantineItems:[],problemMetadataExport:null,libraryStats:{vaccine_vector:0,antigen_antibody_detection:0,total:0},ocrStatus:{enabled:!1,configured:!1,healthy:!1,message:"未检查"},overviewTimer:null},y={queued:"排队",running:"运行",downloading:"下载中",finished:"完成",success:"成功",failed:"失败",broken:"损坏",timeout:"超时",skipped:"跳过",interrupted:"中断",paused:"已暂停",error:"异常"},at=["all","queued","downloading","success","failed","broken","timeout"],P={vaccine_vector:"疫苗载体",antigen_antibody_detection:"抗原抗体检测"},rt={cnki:"CNKI",wos:"WOS",unknown:"未知来源"},st={zh:"中文",en:"英文"},it={pending:"未生成",queued:"等待解析",running:"解析中",finished:"已完成",error:"生成失败",interrupted:"已中断"},B={manual_review:"待人工复核（尚未移动）",suggested_quarantine:"建议隔离（尚未移动）",identity_mismatch:"身份不匹配（已确认 DOI B，保留证据）",identity_unverified:"身份待验证（保留正式目录）",identity_repaired:"身份已自动修复，等待复审",ocr_required:"需要OCR",deferred:"已暂缓",expert_review:"待专家复核",confirmed_irrelevant:"已确认不相关",confirmed_mismatch:"已确认身份不匹配",confirmed_broken:"已确认损坏",passed:"自动通过",quarantined:"已隔离",checking:"已移入复核区",restored:"已恢复"},ot={passed:"身份匹配",mismatch:"身份不匹配",manual_review:"身份待确认",unverified:"身份待验证",broken:"PDF损坏",not_checked:"未核验身份"},nt={accepted:"相关",rejected:"不相关",manual_review:"相关性待确认"};document.querySelector("#app").innerHTML=`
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
`;const e={serverState:document.querySelector("#server-state"),navButtons:document.querySelectorAll("[data-view]"),downloadsView:document.querySelector("#downloads-view"),metadataView:document.querySelector("#metadata-view"),qualityView:document.querySelector("#quality-view"),downloadSideContent:document.querySelectorAll(".download-side-content"),metadataSideHelp:document.querySelector("#metadata-side-help"),qualitySideHelp:document.querySelector("#quality-side-help"),qualityAuditList:document.querySelector("#quality-audit-list"),qualityAuditCount:document.querySelector("#quality-audit-count"),qualityReviewer:document.querySelector("#quality-reviewer"),ocrStatus:document.querySelector("#ocr-status"),auditKb:document.querySelector("#audit-kb"),startIssueAudit:document.querySelector("#start-issue-audit"),startAudit:document.querySelector("#start-audit"),refreshQuality:document.querySelector("#refresh-quality"),auditStatus:document.querySelector("#audit-status"),auditBulkAction:document.querySelector("#audit-bulk-action"),auditPrev:document.querySelector("#audit-prev"),auditNext:document.querySelector("#audit-next"),auditSummary:document.querySelector("#audit-summary"),auditBody:document.querySelector("#audit-body"),quarantineCount:document.querySelector("#quarantine-count"),quarantineBody:document.querySelector("#quarantine-body"),startProblemMetadataExport:document.querySelector("#start-problem-metadata-export"),refreshProblemMetadataExport:document.querySelector("#refresh-problem-metadata-export"),problemMetadataSummary:document.querySelector("#problem-metadata-summary"),problemMetadataGroups:document.querySelector("#problem-metadata-groups"),libraryTotal:document.querySelector("#library-total"),libraryVaccineCount:document.querySelector("#library-vaccine-count"),libraryAntigenCount:document.querySelector("#library-antigen-count"),form:document.querySelector("#upload-form"),dropzone:document.querySelector("#upload-dropzone"),file:document.querySelector("#file-input"),selectedFileName:document.querySelector("#selected-file-name"),selectedUploadCard:document.querySelector("#selected-upload-card"),uploadSubmit:document.querySelector("#upload-submit"),clearUpload:document.querySelector("#clear-upload"),localDirectoryImportForm:document.querySelector("#local-directory-import-form"),localFolderInput:document.querySelector("#local-folder-input"),localZipInput:document.querySelector("#local-zip-input"),localDirectoryImportSubmit:document.querySelector("#local-directory-import-submit"),localDirectoryImportResult:document.querySelector("#local-directory-import-result"),directoryImportForm:document.querySelector("#directory-import-form"),csvDirectory:document.querySelector("#csv-directory"),batchDownloadRoot:document.querySelector("#batch-download-root"),directoryImportSubmit:document.querySelector("#directory-import-submit"),directoryImportResult:document.querySelector("#directory-import-result"),jobsList:document.querySelector("#jobs-list"),refresh:document.querySelector("#refresh-jobs"),pause:document.querySelector("#pause-job"),resume:document.querySelector("#resume-job"),retryFailed:document.querySelector("#retry-failed"),exportSuccess:document.querySelector("#export-success"),exportDownload:document.querySelector("#export-download"),exportStatus:document.querySelector("#export-status"),phases:document.querySelector("#phase-strip"),downloadSourceSummary:document.querySelector("#download-source-summary"),title:document.querySelector("#job-title"),meta:document.querySelector("#job-meta"),savePath:document.querySelector("#job-save-path"),search:document.querySelector("#search-input"),tabs:document.querySelector("#status-tabs"),body:document.querySelector("#items-body"),progressLabel:document.querySelector("#progress-label"),progressFill:document.querySelector("#progress-fill"),pdfFrame:document.querySelector("#pdf-frame"),openPdf:document.querySelector("#open-pdf"),previewEmpty:document.querySelector("#preview-empty"),modal:document.querySelector("#detail-modal"),closeDetail:document.querySelector("#close-detail"),detailDoi:document.querySelector("#detail-doi"),detailMessage:document.querySelector("#detail-message"),duplicateModal:document.querySelector("#duplicate-modal"),closeDuplicate:document.querySelector("#close-duplicate"),cancelDuplicate:document.querySelector("#cancel-duplicate"),confirmDuplicate:document.querySelector("#confirm-duplicate"),duplicateMessage:document.querySelector("#duplicate-message"),duplicateMatches:document.querySelector("#duplicate-matches"),refreshMetadata:document.querySelector("#refresh-metadata"),metadataStatusFilter:document.querySelector("#metadata-status-filter"),metadataSearch:document.querySelector("#metadata-search"),metadataUpdatedAt:document.querySelector("#metadata-updated-at"),metadataBody:document.querySelector("#metadata-body"),metadataMetrics:{csv:document.querySelector("#metadata-csv-count"),pdf:document.querySelector("#metadata-pdf-count"),running:document.querySelector("#metadata-running-count"),finished:document.querySelector("#metadata-finished-count")},metrics:{total:document.querySelector("#metric-total"),success:document.querySelector("#metric-success"),successRate:document.querySelector("#metric-success-rate"),successLabel:document.querySelector("#metric-success-label"),failed:document.querySelector("#metric-failed"),failedRate:document.querySelector("#metric-failed-rate"),failedLabel:document.querySelector("#metric-failed-label"),failedCard:document.querySelector("#metric-failed-card"),broken:document.querySelector("#metric-broken"),brokenRate:document.querySelector("#metric-broken-rate"),brokenLabel:document.querySelector("#metric-broken-label"),brokenCard:document.querySelector("#metric-broken-card"),active:document.querySelector("#metric-active")}};e.form.addEventListener("submit",ct);e.file.addEventListener("change",H);e.clearUpload.addEventListener("click",V);e.localDirectoryImportForm.addEventListener("submit",mt);e.directoryImportForm.addEventListener("submit",ft);e.dropzone.addEventListener("click",t=>{t.target!==e.file&&e.file.click()});e.dropzone.addEventListener("keydown",t=>{(t.key==="Enter"||t.key===" ")&&(t.preventDefault(),e.file.click())});["dragenter","dragover"].forEach(t=>{e.dropzone.addEventListener(t,r=>{r.preventDefault(),e.dropzone.classList.add("drag-over")})});["dragleave","drop"].forEach(t=>{e.dropzone.addEventListener(t,r=>{r.preventDefault(),e.dropzone.classList.remove("drag-over")})});e.dropzone.addEventListener("drop",t=>{const r=Array.from(t.dataTransfer?.files||[]).find(lt);if(!r){alert("请选择 .csv 或 .xlsx 文件");return}const s=new DataTransfer;s.items.add(r),e.file.files=s.files,H()});e.refresh.addEventListener("click",$);e.pause.addEventListener("click",gt);e.resume.addEventListener("click",vt);e.retryFailed.addEventListener("click",yt);e.exportSuccess.addEventListener("click",ht);e.closeDetail.addEventListener("click",G);e.closeDuplicate.addEventListener("click",()=>M(!1));e.cancelDuplicate.addEventListener("click",()=>M(!1));e.confirmDuplicate.addEventListener("click",()=>M(!0));e.navButtons.forEach(t=>{t.addEventListener("click",()=>wt(t.dataset.view))});e.refreshMetadata.addEventListener("click",x);e.refreshQuality.addEventListener("click",v);e.startProblemMetadataExport.addEventListener("click",qt);e.refreshProblemMetadataExport.addEventListener("click",St);e.startIssueAudit.addEventListener("click",Ct);e.startAudit.addEventListener("click",kt);e.auditKb.addEventListener("change",async()=>{a.auditKnowledgeBase=e.auditKb.value,a.auditOffset=0;const t=q();h(),await t,h()});e.auditStatus.addEventListener("change",async()=>{a.auditStatus=e.auditStatus.value,a.auditOffset=0;const t=q();h(),await t,h()});e.auditBulkAction.addEventListener("click",()=>Pt());e.auditPrev.addEventListener("click",async()=>{a.auditOffset=Math.max(0,a.auditOffset-a.auditLimit);const t=q();h(),await t,h()});e.auditNext.addEventListener("click",async()=>{if(a.auditItems.length<a.auditLimit)return;a.auditOffset+=a.auditLimit;const t=q();h(),await t,h()});e.metadataStatusFilter.addEventListener("change",()=>{a.metadataStatus=e.metadataStatusFilter.value,j()});e.metadataSearch.addEventListener("input",()=>{a.metadataQuery=e.metadataSearch.value.trim().toLowerCase(),j()});e.modal.addEventListener("click",t=>{t.target===e.modal&&G()});e.duplicateModal.addEventListener("click",t=>{t.target===e.duplicateModal&&M(!1)});e.search.addEventListener("input",()=>{a.query=e.search.value.trim().toLowerCase(),T()});function dt(){e.tabs.innerHTML=at.map(t=>`<button type="button" data-status="${t}">${t==="all"?"全部":y[t]}</button>`).join(""),e.tabs.querySelectorAll("button").forEach(t=>{t.addEventListener("click",()=>{a.status=t.dataset.status,R(),T()})}),R()}function R(){e.tabs.querySelectorAll("button").forEach(t=>{t.classList.toggle("active",t.dataset.status===a.status)})}function lt(t){return/\.(csv|xlsx)$/i.test(t?.name||"")}function L(t=a.selectedUploadCheck){const r=e.file.files[0];if(e.selectedFileName.textContent=r?r.name:"支持 CSV / XLSX，也可点击选择",e.clearUpload.disabled=!r,!r){e.selectedUploadCard.className="selected-upload-card hidden",e.selectedUploadCard.innerHTML="";return}const s=!!t?.duplicate_upload,i=t?.checking?"检查中":`已上传 ${Number(t?.previous_count||0)} 次`,o=t?.total?` · ${Number(t.total).toLocaleString()} DOI`:"",d=X(r.size),u=s?'<em class="duplicate-badge">重复</em>':"",c=t?.error?`<span class="selected-file-error">${n(t.error)}</span>`:"";e.selectedUploadCard.className=`selected-upload-card ${s?"duplicate":""}`,e.selectedUploadCard.innerHTML=`
    <div class="selected-file-row">
      <strong>${n(r.name)}</strong>
      <span>${i}${o}</span>
      ${u}
      <small>${d}</small>
    </div>
    ${c}
  `}async function H(){const t=e.file.files[0];a.selectedUploadCheck=null;const r=++a.uploadCheckToken;if(L({checking:!!t}),!!t)try{const s=await U(t);if(r!==a.uploadCheckToken)return;a.selectedUploadCheck=s,L(s)}catch(s){if(r!==a.uploadCheckToken)return;a.selectedUploadCheck={error:s.message,previous_count:0,duplicate_upload:!1},L(a.selectedUploadCheck)}}function V(){a.uploadCheckToken+=1,a.selectedUploadCheck=null,e.file.value="",L()}async function ct(t){t.preventDefault();const r=e.file.files[0];if(!r)return;const s=e.uploadSubmit;s.disabled=!0,s.textContent="检查重复中";try{const i=a.selectedUploadCheck&&!a.selectedUploadCheck.error?a.selectedUploadCheck:await U(r);if(i.duplicate_upload&&!await Kt(i))return;s.textContent="上传中";const o=await ut(r);a.currentJobId=o.job_id,V(),await $(),g()}catch(i){alert(i.message)}finally{s.disabled=!1,s.textContent="上传"}}async function U(t){const r=new FormData;r.append("file",t);const s=await fetch("/api/uploads/check",{method:"POST",body:r}),i=await s.json();if(!s.ok)throw new Error(i.error||"重复检查失败");return i}async function ut(t){const r=new FormData;r.append("file",t);const s=await fetch("/api/jobs",{method:"POST",body:r}),i=await s.json();if(!s.ok)throw new Error(i.error||"上传失败");return i}async function mt(t){t.preventDefault();const r=Array.from(e.localFolderInput.files||[]),s=e.localZipInput.files[0];if(!r.length&&!s){alert("请选择本机 CSV 文件夹，或选择一个 ZIP 压缩包");return}if(r.length&&s){alert("请只选择文件夹或 ZIP 其中一种方式");return}const i=e.localDirectoryImportSubmit;i.disabled=!0,i.textContent="正在上传并扫描",e.localDirectoryImportResult.className="directory-import-result",e.localDirectoryImportResult.textContent="正在上传到服务器并递归扫描 CSV……";try{const o=new FormData;if(s)o.append("archive",s);else for(const c of r)o.append("files",c,c.webkitRelativePath||c.name);o.append("download_root",e.batchDownloadRoot.value.trim());const d=await fetch("/api/directory-imports/upload",{method:"POST",body:o}),u=await d.json();if(!d.ok)throw new Error(u.error||"本机文件夹上传失败");pt(e.localDirectoryImportResult,u,!0),(u.job_ids||[]).length&&(a.currentJobId=u.job_ids[0],await $(),g())}catch(o){e.localDirectoryImportResult.innerHTML=`<span class="selected-file-error">${n(o.message)}</span>`}finally{i.disabled=!1,i.textContent="上传并递归扫描下载"}}function pt(t,r,s=!1){const i=r.counts||{},o=(r.details||[]).filter(c=>["unclassified","invalid"].includes(c.status)).slice(0,8),d=o.length?`<details><summary>查看未导入文件</summary>${o.map(c=>`<span title="${n(c.message||"")}">${n(c.path)}：${n(c.message||"未导入")}</span>`).join("")}</details>`:"",u=s?`<span>服务器已接收 ${Number(r.received_files||0).toLocaleString()} 个 CSV；可在服务器导入目录保留原始上传文件。</span>`:"";t.innerHTML=`
    <strong>扫描完成：${Number(i.found||0).toLocaleString()} 个 CSV</strong>
    ${u}
    <span>新建任务 ${Number(i.imported||0).toLocaleString()}；跳过历史 CSV ${Number(i.previously_processed||0).toLocaleString()}</span>
    <span>疫苗载体 ${Number(i.vaccine_vector||0).toLocaleString()} DOI；抗原抗体检测 ${Number(i.antigen_antibody_detection||0).toLocaleString()} DOI</span>
    <span>无法分类 ${Number(i.unclassified||0).toLocaleString()}；文件无效 ${Number(i.invalid||0).toLocaleString()}</span>
    ${d}
  `}async function bt(){try{const t=await fetch("/api/directory-imports/config"),r=await t.json();t.ok&&!e.batchDownloadRoot.value&&(e.batchDownloadRoot.value=r.default_download_root||"")}catch{}}async function ft(t){t.preventDefault();const r=e.csvDirectory.value.trim(),s=e.batchDownloadRoot.value.trim();if(!r){alert("请先输入 CSV 目录地址");return}if(!s){alert("请先输入 PDF 下载根目录");return}const i=e.directoryImportSubmit;i.disabled=!0,i.textContent="正在递归扫描",e.directoryImportResult.className="directory-import-result",e.directoryImportResult.textContent="正在扫描 CSV，并检查历史处理记录……";try{const o=await fetch("/api/directory-imports",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({csv_directory:r,download_root:s})}),d=await o.json();if(!o.ok)throw new Error(d.error||"CSV 目录扫描失败");const u=d.counts||{},c=(d.details||[]).filter(m=>["unclassified","invalid"].includes(m.status)).slice(0,8),b=c.length?`<details><summary>查看未导入文件</summary>${c.map(m=>`<span title="${n(m.message||"")}">${n(m.path)}：${n(m.message||"未导入")}</span>`).join("")}</details>`:"";e.directoryImportResult.innerHTML=`
      <strong>扫描完成：${Number(u.found||0).toLocaleString()} 个 CSV</strong>
      <span>新建任务 ${Number(u.imported||0).toLocaleString()}；跳过历史 CSV ${Number(u.previously_processed||0).toLocaleString()}</span>
      <span>疫苗载体 ${Number(u.vaccine_vector||0).toLocaleString()} DOI；抗原抗体检测 ${Number(u.antigen_antibody_detection||0).toLocaleString()} DOI</span>
      <span>无法分类 ${Number(u.unclassified||0).toLocaleString()}；文件无效 ${Number(u.invalid||0).toLocaleString()}</span>
      ${b}
    `,(d.job_ids||[]).length&&(a.currentJobId=d.job_ids[0],await $(),g())}catch(o){e.directoryImportResult.innerHTML=`<span class="selected-file-error">${n(o.message)}</span>`}finally{i.disabled=!1,i.textContent="扫描并开始下载"}}async function yt(){if(!a.currentJobId)return;const t=e.retryFailed;t.disabled=!0;try{const r=await fetch(`/api/jobs/${f(a.currentJobId)}/retry`,{method:"POST"}),s=await r.json();if(!r.ok)throw new Error(s.error||"重试失败项失败");await E(a.currentJobId),g()}catch(r){alert(r.message)}finally{t.disabled=!1}}async function vt(){if(a.currentJobId){e.resume.disabled=!0;try{const t=await fetch(`/api/jobs/${f(a.currentJobId)}/resume`,{method:"POST"}),r=await t.json();if(!t.ok)throw new Error(r.error||"继续下载失败");await E(a.currentJobId),g()}catch(t){alert(t.message)}finally{e.resume.disabled=!1}}}async function ht(){if(a.currentJobId){e.exportSuccess.disabled=!0;try{const t=await fetch(`/api/jobs/${f(a.currentJobId)}/export/success`,{method:"POST"}),r=await t.json();if(!t.ok)throw new Error(r.error||"导出失败");a.exportStatus=r,k(),g()}catch(t){alert(t.message)}finally{k()}}}async function gt(){if(a.currentJobId){e.pause.disabled=!0;try{const t=await fetch(`/api/jobs/${f(a.currentJobId)}/pause`,{method:"POST"}),r=await t.json();if(!t.ok)throw new Error(r.error||"暂停下载失败");await E(a.currentJobId),alert("已停止领取新的 DOI；当前正在执行的少量下载请求完成后，任务将保持暂停。")}catch(t){alert(t.message)}finally{Z()}}}function wt(t){a.view=["metadata","quality"].includes(t)?t:"downloads";const r=a.view==="metadata",s=a.view==="quality",i=a.view==="downloads";e.downloadsView.classList.toggle("view-hidden",!i),e.metadataView.classList.toggle("view-hidden",!r),e.qualityView.classList.toggle("view-hidden",!s),e.downloadSideContent.forEach(o=>o.classList.toggle("view-hidden",!i)),e.metadataSideHelp.classList.toggle("view-hidden",!r),e.qualitySideHelp.classList.toggle("view-hidden",!s),e.navButtons.forEach(o=>o.classList.toggle("active",o.dataset.view===a.view)),r?(D(),x()):s?(D(),v()):$().then(()=>{a.currentJob&&!["finished","error","review_required"].includes(a.currentJob.status)&&g()})}async function K(){try{const t=await fetch("/api/library-stats"),r=await t.json();if(!t.ok)throw new Error(r.error||"统计加载失败");a.libraryStats=r,z()}catch{}}function z(){if(a.libraryStats.source==="initializing"&&a.libraryStats.scanning){e.libraryVaccineCount.textContent="统计中…",e.libraryAntigenCount.textContent="统计中…",e.libraryTotal.textContent="统计中…";return}e.libraryVaccineCount.textContent=Number(a.libraryStats.vaccine_vector||0).toLocaleString(),e.libraryAntigenCount.textContent=Number(a.libraryStats.antigen_antibody_detection||0).toLocaleString(),e.libraryTotal.textContent=Number(a.libraryStats.total||0).toLocaleString()}async function x(){try{e.refreshMetadata.disabled=!0;const t=await fetch("/api/metadata"),r=await t.json();if(!t.ok)throw new Error(r.error||"论文元数据加载失败");a.metadataItems=r.items||[],e.metadataUpdatedAt.textContent=`更新时间：${new Date().toLocaleString()}`,j()}catch(t){a.view==="metadata"&&(e.metadataUpdatedAt.textContent=t.message)}finally{e.refreshMetadata.disabled=!1}}async function v(){try{e.refreshQuality.disabled=!0;const[t,r,s,i]=await Promise.all([fetch("/api/audits"),fetch("/api/quarantine"),fetch("/api/ocr/status"),fetch("/api/problem-metadata/exports/latest")]),[o,d,u,c]=await Promise.all([t.json(),r.json(),s.json(),i.json()]);if(!t.ok)throw new Error(o.error||"审计任务加载失败");if(!r.ok)throw new Error(d.error||"隔离区加载失败");a.audits=o.items||[],a.quarantineItems=d.items||[],a.problemMetadataExport=i.ok&&c.item||null,a.ocrStatus=s.ok?u:{enabled:!1,configured:!1,healthy:!1,message:u.error||"OCR 状态读取失败"};const b=a.audits.find(p=>["queued","running"].includes(p.status)),m=a.audits.find(p=>p.id===a.currentAuditId);b&&(!m||m.status==="error")&&(a.currentAuditId=b.id,a.auditOffset=0),!a.currentAuditId&&a.audits.length&&(a.currentAuditId=a.audits[0].id),a.currentAuditId&&!a.audits.some(p=>p.id===a.currentAuditId)&&(a.currentAuditId=a.audits[0]?.id||null),await q(),h()}catch(t){a.view==="quality"&&alert(t.message)}finally{e.refreshQuality.disabled=!1}}async function q(){const t=++a.auditItemsRequestToken;if(a.auditItemsLoading=!0,a.auditItems=[],!a.currentAuditId){a.auditFilteredSummary={total:0,completed:0,relevant:0,irrelevant:0,manual_review:0,suggested_quarantine:0,ocr_required:0,identity_mismatch:0,identity_unverified:0,broken:0},a.auditItemsLoading=!1;return}const r=a.currentAuditId,s=a.auditStatus,i=a.auditKnowledgeBase,o=a.auditOffset,d=new URLSearchParams({limit:String(a.auditLimit),offset:String(a.auditOffset)});s&&d.set("status",s),i&&d.set("knowledge_base",i);const u=new URLSearchParams;i&&u.set("knowledge_base",i);try{const[c,b]=await Promise.all([fetch(`/api/audits/${f(r)}/items?${d}`),fetch(`/api/audits/${f(r)}/summary?${u}`)]),[m,p]=await Promise.all([c.json(),b.json()]);if(!c.ok)throw new Error(m.error||"审计记录加载失败");if(!b.ok)throw new Error(p.error||"审计汇总加载失败");if(t!==a.auditItemsRequestToken||r!==a.currentAuditId||s!==a.auditStatus||i!==a.auditKnowledgeBase||o!==a.auditOffset)return;a.auditItems=m.items||[],a.auditFilteredSummary=p,a.auditItemsLoading=!1}catch(c){throw t===a.auditItemsRequestToken&&(a.auditItemsLoading=!1),c}}function h(){const t=a.ocrStatus||{},r=t.healthy?"已连接":t.configured?"连接异常":"未配置";e.ocrStatus.textContent=`远程 PaddleOCR：${r} · 仅扫描普通全文提取失败的 PDF · 并发 ${Number(t.workers||0)} · 最多 ${Number(t.max_pages||0)} 页 · ${t.message||""}`,_t(),xt(),F()}async function St(){try{e.refreshProblemMetadataExport.disabled=!0;const t=await fetch("/api/problem-metadata/exports/latest"),r=await t.json();if(!t.ok)throw new Error(r.error||"问题目录导出状态加载失败");a.problemMetadataExport=r.item||null,F()}catch(t){a.view==="quality"&&alert(t.message)}finally{e.refreshProblemMetadataExport.disabled=!1}}function F(){const t=a.problemMetadataExport,r=["queued","running"].includes(t?.status);if(e.startProblemMetadataExport.disabled=r,e.startProblemMetadataExport.textContent=r?"正在生成…":t?"重新生成三张 Excel":"生成三张 Excel",!t){e.problemMetadataSummary.textContent="尚未生成。生成过程仅读取问题目录及已有审核/元数据记录。",e.problemMetadataGroups.innerHTML="";return}const s=Number(t.total||0),i=Number(t.completed||0),o=s?Math.min(100,Math.round(i*100/s)):t.status==="finished"?100:0,d=y[t.status]||t.status;e.problemMetadataSummary.innerHTML=`<div class="audit-progress-block ${t.status==="finished"?"is-finished":t.status==="error"?"is-error":"is-running"}">
    <div class="audit-progress-head"><strong>${i.toLocaleString()} / ${s.toLocaleString()}</strong><span class="audit-progress-percent">${n(d)} · ${o}%</span></div>
    <div class="audit-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${o}"><i style="width:${o}%"></i></div>
    <span>阶段：${n($t(t.stage))} · 已匹配 ${Number(t.matched||0).toLocaleString()} · 待人工确认 ${Number(t.unmatched||0).toLocaleString()} · 失败 ${Number(t.failed||0).toLocaleString()}<br>${n(t.message||"")}</span>
  </div>`;const u={check:"check",quarantine:"quarantine",identity_mismatch:"Identity mismatch"};e.problemMetadataGroups.innerHTML=(t.groups||[]).map(c=>{const b=Number(c.total||0),m=Number(c.completed||0),p=b?Math.min(100,Math.round(m*100/b)):c.status==="finished"?100:0,w=c.status==="finished"?`<a class="secondary" href="/api/problem-metadata/exports/${f(t.id)}/download/${c.category}" download>下载 ${n(c.category)}_metadata.xlsx</a>`:"";return`<article class="problem-metadata-group"><div><strong>${n(u[c.category]||c.category)}</strong><small>${m.toLocaleString()} / ${b.toLocaleString()} · 已匹配 ${Number(c.matched||0).toLocaleString()} · 待确认 ${Number(c.unmatched||0).toLocaleString()}</small><div class="metadata-progress-track"><i style="width:${p}%"></i></div><small>${n(c.message||"等待开始")}</small></div><div class="quality-actions"><span class="badge metadata-${n(c.status)}">${n(y[c.status]||c.status)}</span>${w}</div></article>`}).join("")}function $t(t){return{queued:"排队中",scanning:"扫描文件",writing:"写入 Excel",finished:"已完成",error:"发生错误"}[t]||t||"等待开始"}async function qt(){if(confirm("将扫描三个问题目录并生成三张 Excel。该操作只读取 PDF、审核记录和现有元数据，不会移动或修改 PDF。确定开始吗？"))try{e.startProblemMetadataExport.disabled=!0;const t=await fetch("/api/problem-metadata/exports",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}),r=await t.json();if(!t.ok)throw new Error(r.error||"问题目录元数据任务启动失败");a.problemMetadataExport=r.item||a.problemMetadataExport,F(),await v()}catch(t){alert(t.message)}finally{e.startProblemMetadataExport.isConnected&&(e.startProblemMetadataExport.disabled=!1)}}function _t(){e.auditKb.value=a.auditKnowledgeBase,e.auditStatus.value=a.auditStatus,e.auditPrev.disabled=a.auditItemsLoading||a.auditOffset===0,e.auditNext.disabled=a.auditItemsLoading||a.auditItems.length<a.auditLimit,Lt();const t=a.audits.find(l=>l.id===a.currentAuditId),r=a.auditStatus==="suggested_quarantine"?{label:"全部隔离",className:"danger-action"}:a.auditStatus==="manual_review"?{label:"全部复核",className:"secondary"}:a.auditStatus==="identity_mismatch"?{label:"重新核验身份不匹配",className:"secondary"}:null;e.auditBulkAction.className=r?r.className:"secondary hidden",e.auditBulkAction.textContent=r?.label||"",e.auditBulkAction.disabled=!t||t.status!=="finished"||a.auditItemsLoading;const s=a.auditKnowledgeBase?a.auditFilteredSummary:null,i=P[a.auditKnowledgeBase]||"全部知识库",o=t?.mode==="full"?"全库完整审核":t?.mode==="issue_only"?"问题目录重新审核（不含正式库）":t?.paper_job_id?"CSV批次审核":"历史全局增量审核",d=t?.automatic?"后端自动触发":"人工发起",u=t?.strategy==="metadata_first"?"Excel 元数据优先":"PDF 完整扫描（旧任务）",c=Number(s?.total??t?.total??0),b=Number(s?.completed??t?.completed??0),m=c>0?Math.min(100,Math.round(b/c*100)):t?.status==="finished"?100:0,p=t?.status==="finished"?"is-finished":t?.status==="error"?"is-error":"is-running",w=a.auditKnowledgeBase?`?knowledge_base=${encodeURIComponent(a.auditKnowledgeBase)}`:"",A=["finished","error"].includes(t?.status);e.auditSummary.innerHTML=t?`<div class="audit-progress-block ${p}">
         <div class="audit-progress-head">
           <strong>${b.toLocaleString()} / ${c.toLocaleString()}</strong>
           <span class="audit-progress-percent">${n(y[t.status]||t.status)} · ${m}%</span>
         </div>
         <div class="audit-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${m}">
           <i style="width:${m}%"></i>
         </div>
         <span>${o}（${d}） · ${u} · 当前筛选：${n(i)}<br>相关性统计：相关 ${Number(s?.relevant??t.relevant??0).toLocaleString()} · 不相关 ${Number(s?.irrelevant??t.irrelevant??0).toLocaleString()}<br>本次判定与自动分流：待复核 ${Number(s?.manual_review??t.manual_review??0).toLocaleString()}（→ data/check） · 建议隔离 ${Number(s?.suggested_quarantine??t.suggested_quarantine??0).toLocaleString()}（→ data/quarantine） · 身份不匹配 ${Number(s?.identity_mismatch??t.identity_mismatch??0).toLocaleString()}（→ data/Identity mismatch） · 身份待验证 ${Number(s?.identity_unverified??t.identity_unverified??0).toLocaleString()}（保留正式目录） · 需要OCR ${Number(s?.ocr_required??t.ocr_required??0).toLocaleString()}（暂不移动）</span>
         <span>Excel 快速判定 ${Number(s?.metadata_fast??t.metadata_fast??0).toLocaleString()} · PDF 补充核验 ${Number(s?.pdf_fallback??t.pdf_fallback??0).toLocaleString()} · 其中全文扫描 ${Number(s?.fulltext_scanned??t.fulltext_scanned??0).toLocaleString()} · 缺少 Excel 元数据 ${Number(s?.metadata_missing??t.metadata_missing??0).toLocaleString()}</span>
         <span>${n(t.message||"")}</span>
       </div>
       ${t.status==="running"?'<button class="secondary" data-audit-task="pause">暂停扫描</button>':""}
       ${["paused","error"].includes(t.status)?`<button class="secondary" data-audit-task="resume">${t.status==="error"?"修复后继续扫描":"继续扫描"}</button>`:""}
       <a class="secondary" href="/api/audits/${f(t.id)}/report.csv${w}" download>导出当前筛选CSV</a>
       ${A?`
         <button class="danger-action" data-delete-audit="${n(t.id)}">仅删除审核记录</button>
         <button class="secondary" data-delete-reaudit="${n(t.id)}">删除并重新审核</button>
       `:""}`:"请选择或创建审计任务";const _=B[a.auditStatus]||"全部状态";e.auditBody.innerHTML=a.auditItemsLoading?`<tr><td colspan="4" class="metadata-empty">正在加载“${n(_)}”论文…</td></tr>`:a.auditItems.length?a.auditItems.map(l=>{const Y=["confirmed_irrelevant","confirmed_mismatch","confirmed_broken"].includes(l.audit_status),tt=l.audit_method==="metadata_excel"?"Excel 元数据快速判定":l.audit_method==="pdf_ocr"?"远程 PaddleOCR 全文扫描":l.audit_method==="pdf_fulltext"?"PDF 全文扫描":"PDF 补充核验",et=["pdf_fulltext","pdf_ocr"].includes(l.audit_method)?`<small>全文：${n(l.fulltext_quality||"未记录")} · ${Number(l.fulltext_extracted_pages||0)}/${Number(l.fulltext_scanned_pages||0)} 页有文字 · ${Number(l.fulltext_characters||0).toLocaleString()} 字符</small>`:"";return`<tr>
          <td><strong>${n(l.expected_doi||"数据库无DOI")}</strong><small title="${n(l.pdf_path)}">${n(At(l.pdf_path))}</small></td>
          <td><span>身份：${n(ot[l.identity_status]||l.identity_status||"-")} · 相关性：${n(nt[l.relevance_status]||l.relevance_status||"-")}</span><small>方式：${tt} · 元数据：${n(l.metadata_completeness||"未记录")}</small>${et}<small>${n(l.reason||"")}</small>${l.identity_repair_status?`<small>重新匹配：${n(l.identity_repair_status)}${l.identity_repair_reason?` · ${n(l.identity_repair_reason)}`:""}</small>`:""}</td>
          <td><span class="badge ${n(l.audit_status||"")}">审核结果：${n(B[l.audit_status]||l.audit_status||"-")}</span><small>${n(l.reviewed_by||"未人工审核")}</small></td>
          <td><div class="quality-actions quality-table-actions">
            <a class="secondary" href="/api/audits/items/${l.id}/pdf" target="_blank">查看PDF</a>
            <button data-audit-review="${l.id}" data-decision="relevant">保留</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="irrelevant">不相关</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="identity_mismatch">身份不匹配</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="deferred">暂缓</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="expert_review">转专家</button>
            ${Y?`<button class="danger-action" data-quarantine="${l.id}">移入隔离区</button>`:""}
          </div></td>
        </tr>`}).join(""):`<tr><td colspan="4" class="metadata-empty">“${n(_)}”状态下共有 0 篇论文</td></tr>`,e.auditBody.querySelectorAll("[data-audit-review]").forEach(l=>{l.addEventListener("click",()=>It(l.dataset.auditReview,l.dataset.decision))}),e.auditBody.querySelectorAll("[data-quarantine]").forEach(l=>{l.addEventListener("click",()=>Dt(l.dataset.quarantine))}),e.auditSummary.querySelectorAll("[data-audit-task]").forEach(l=>{l.addEventListener("click",()=>Et(l.dataset.auditTask,l))}),e.auditSummary.querySelectorAll("[data-delete-audit]").forEach(l=>{l.addEventListener("click",()=>J(l.dataset.deleteAudit,!1,l))}),e.auditSummary.querySelectorAll("[data-delete-reaudit]").forEach(l=>{l.addEventListener("click",()=>J(l.dataset.deleteReaudit,!0,l))})}function Lt(){if(e.qualityAuditCount.textContent=`${a.audits.length.toLocaleString()} 次`,!a.audits.length){e.qualityAuditList.innerHTML='<div class="quality-audit-empty">尚无审核记录</div>';return}e.qualityAuditList.innerHTML=a.audits.map(t=>{const r=t.mode==="full"?"全库完整审核":t.mode==="issue_only"?"问题目录重新审核":t.paper_job_id?"CSV批次审核":"历史全局增量审核",s=y[t.status]||t.status,i=t.created_at?new Date(t.created_at*1e3):null,o=i?i.toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:!1}):"时间未知",d=t.paper_job_id?`<small title="${n(t.paper_job_id)}">CSV批次：${n(t.paper_job_id)}</small>`:"";return`
      <button type="button" class="quality-audit-record ${t.id===a.currentAuditId?"active":""}" data-audit-id="${n(t.id)}">
        <span class="quality-audit-record-head"><strong>${n(o)} · ${r}</strong><em class="audit-record-status ${n(t.status)}">${n(s)}</em></span>
        <span class="quality-audit-record-progress">${Number(t.completed||0).toLocaleString()} / ${Number(t.total||0).toLocaleString()}</span>
        ${d}
        <small>相关性：相关 ${Number(t.relevant||0).toLocaleString()} · 不相关 ${Number(t.irrelevant||0).toLocaleString()}<br>本次分流：复核区 ${Number(t.manual_review||0).toLocaleString()} · 隔离区 ${Number(t.suggested_quarantine||0).toLocaleString()} · 身份不匹配区 ${Number(t.identity_mismatch||0).toLocaleString()}</small>
      </button>`}).join(""),e.qualityAuditList.querySelectorAll("[data-audit-id]").forEach(t=>{t.addEventListener("click",async()=>{a.currentAuditId=t.dataset.auditId||null,a.auditOffset=0,await q(),h()})})}function xt(){e.quarantineCount.textContent=a.quarantineItems.filter(t=>t.status==="quarantined").length.toLocaleString(),e.quarantineBody.innerHTML=a.quarantineItems.length?a.quarantineItems.map(t=>`<tr>
        <td>${n(t.reason)}</td>
        <td class="quality-path-cell"><small title="${n(t.original_path)}">${n(t.original_path)}</small></td>
        <td class="quality-path-cell"><small title="${n(t.quarantine_path)}">${n(t.quarantine_path)}</small></td>
        <td><span class="badge">${n(t.status)}</span></td>
        <td><div class="quality-actions quality-table-actions">${t.status==="quarantined"?`<a class="secondary" href="/api/quarantine/${t.id}/pdf" target="_blank">预览PDF</a><button class="secondary" data-restore="${t.id}" title="恢复到移动前的PDF下载目录">恢复到PDF原目录</button>`:"已恢复"}</div></td>
      </tr>`).join(""):'<tr><td colspan="5" class="metadata-empty">隔离区没有记录</td></tr>',e.quarantineBody.querySelectorAll("[data-restore]").forEach(t=>{t.addEventListener("click",()=>Nt(t.dataset.restore))})}async function kt(){if(!confirm("将按当前规则完整审核正式库、复核区、隔离区和身份不匹配区中的全部 PDF；检测完成后会重新分流，但不会删除 PDF。已经位于正确问题目录的 PDF 不会被重复移动。确定开始吗？"))return;const t=await S("/api/audits",{knowledge_base:e.auditKb.value,mode:"full"});a.currentAuditId=t.audit_id,await v()}async function Ct(){if(!confirm("只重新审核 data/check、data/quarantine 和 data/Identity mismatch 中的 PDF，不会扫描 data/pdfs 正式库。审核结束后将按当前规则重新分流：通过的论文恢复至正式库；不会删除 PDF。确定开始吗？"))return;const t=await S("/api/audits",{knowledge_base:e.auditKb.value,mode:"issue_only"});a.currentAuditId=t.audit_id,await v()}async function Et(t,r){if(!a.currentAuditId)return;const s=r?.textContent||"";r&&(r.disabled=!0,r.textContent=t==="resume"?"正在继续…":"正在暂停…");try{await S(`/api/audits/${f(a.currentAuditId)}/${t}`,{}),await v()}catch(i){alert(`操作失败：${i.message}`)}finally{r?.isConnected&&(r.disabled=!1,r.textContent=s)}}async function J(t,r,s){const i=a.audits.find(b=>b.id===t),o=i?.knowledge_base?P[i.knowledge_base]||i.knowledge_base:"全部知识库";if(!confirm(`确定处理这次“${o}”审核任务吗？

${r?"删除旧记录后，将立即对同一范围的现存 PDF 重新审核；三类问题论文自动移动到对应目录，但不会删除PDF。":"只删除审核任务和审核结果，删除后不会自动重新审核。"}
${r?"不会永久删除 PDF；重新审核完成后会自动移动三类问题论文，且都可恢复。":"不会删除或移动任何 PDF。"}`))return;const c=s?.textContent||"";s&&(s.disabled=!0,s.textContent=r?"正在重新创建…":"正在删除…");try{if(!r&&!(await fetch("/api/directory-imports/config")).ok)throw new Error("当前仍是旧版后端。为避免旧接口误创建重审任务，请先重启后端，再执行“仅删除审核记录”。");const b=r?`/api/audits/${f(t)}/delete-and-reaudit`:`/api/audits/${f(t)}`;let m=await fetch(b,{method:r?"POST":"DELETE"}),p=await m.json().catch(()=>({}));if(r&&m.status===404&&(m=await fetch(`/api/audits/${f(t)}`,{method:"DELETE"}),p=await m.json().catch(()=>({}))),!m.ok)throw new Error(p.error||"删除审核记录失败");a.currentAuditId=r&&p.reaudit_id||null,a.auditOffset=0,await v(),alert(r?"旧审核记录已删除，新的审核任务已经创建；完成后会自动分流三类问题论文，但不会删除PDF。":"审核记录已删除；没有删除或移动任何 PDF，也没有创建新的审核任务。")}catch(b){alert(`操作失败：${b.message}`)}finally{s?.isConnected&&(s.disabled=!1,s.textContent=c)}}async function It(t,r){const s=r==="relevant"?prompt("可选：填写保留理由")||"":prompt("请填写审核理由：")||"";if(r!=="relevant"&&!s)return;(await S(`/api/audits/items/${t}/review`,{decision:r,reviewer:N(),note:s})).metadata_refresh_queued&&r==="relevant"&&alert("已确认保留；最终知识库 Excel 已进入自动刷新队列。"),await v()}async function Dt(t){if(!confirm("只允许隔离已人工确认的问题论文。文件将移动到 data/quarantine，可恢复。继续吗？"))return;(await S(`/api/audits/items/${t}/quarantine`,{reviewer:N()})).metadata_refresh_queued&&alert("论文已移入隔离区，对应元数据 Excel 已进入自动重建队列。"),await v()}async function Pt(){const t=a.audits.find(m=>m.id===a.currentAuditId);if(!t||t.status!=="finished"){alert("请等待当前审核任务完成后再执行批量移动。");return}const r=a.auditStatus==="suggested_quarantine",s=a.auditStatus==="manual_review",i=a.auditStatus==="identity_mismatch";if(!r&&!s&&!i)return;const o=a.auditKnowledgeBase?P[a.auditKnowledgeBase]||a.auditKnowledgeBase:"全部知识库",c=i?`将本次审核中“${o}”范围内已有的身份不匹配记录重新核验。

只读取 data/paper_metadata 和这批 PDF，不扫描全库；可验证 DOI A 的论文恢复正式目录，证据不足的论文保留正式目录并标记“身份待验证”，只有确认 DOI B 的论文才保留在 data/Identity mismatch 并尝试官方来源重新匹配下载。`:`将本次审核中“${o}”范围内全部“${r?"建议隔离":i?"重新核验身份不匹配":"待人工复核"}”论文移动到 ${r?"data/quarantine":i?"仅这批既有身份不匹配记录":"data/check"}？

该操作处理全部匹配论文，不只处理当前页面。`;if(!confirm(c))return;const b=e.auditBulkAction.textContent;e.auditBulkAction.disabled=!0,e.auditBulkAction.textContent=r?"正在全部隔离…":i?"正在重新核验…":"正在全部复核…";try{const m=r?"bulk-quarantine":i?"identity-reverify":"bulk-check",p=await S(`/api/audits/${f(t.id)}/${m}`,{knowledge_base:a.auditKnowledgeBase,reviewer:N()});if(a.auditOffset=0,await v(),i){alert(p.started?`已启动身份重新核验：${Number(p.total||0).toLocaleString()} 篇。不会扫描全库；只有确认 DOI B 的论文才会继续走官方来源重新匹配下载。`:"当前筛选范围没有可重新核验的身份不匹配论文，或这些论文已在处理中。");return}const w=(p.failures||[]).slice(0,3).map(_=>`记录 ${_.item_id}：${_.error}`).join(`
`),A=p.failed?`；失败 ${Number(p.failed).toLocaleString()} 篇${w?`

失败示例：
${w}`:""}`:"";alert(`批量处理完成：匹配 ${Number(p.matched||0).toLocaleString()} 篇，成功移动 ${Number(p.moved||0).toLocaleString()} 篇${A}。`)}catch(m){alert(`批量处理失败：${m.message}`)}finally{e.auditBulkAction.isConnected&&(e.auditBulkAction.disabled=!1,e.auditBulkAction.textContent=b)}}async function Nt(t){if(!confirm("将论文恢复到移动前的 PDF 原下载路径（通常为 data/pdfs/...）？"))return;(await S(`/api/quarantine/${t}/restore`,{reviewer:N()})).metadata_refresh_queued&&alert("论文已恢复，对应元数据 Excel 已进入自动重建队列。"),await v()}async function S(t,r){const s=await fetch(t,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(r)}),i=await s.json();if(!s.ok)throw new Error(i.error||"操作失败");return i}function N(){return e.qualityReviewer.value.trim()||"人工审核"}function Mt(t){return t==null?"-":`${Math.round(Number(t)*100)}%`}function At(t){return String(t||"").split(/[\\/]/).pop()||""}function j(){const t=a.metadataItems||[];e.metadataMetrics.csv.textContent=t.length.toLocaleString(),e.metadataMetrics.pdf.textContent=t.reduce((s,i)=>s+Number(i.success_pdf_count||0),0).toLocaleString(),e.metadataMetrics.running.textContent=t.filter(s=>["queued","running"].includes(s.metadata_status)).length.toLocaleString(),e.metadataMetrics.finished.textContent=t.filter(s=>s.output_exists).length.toLocaleString();const r=t.filter(s=>{const i=a.metadataStatus==="all"||s.metadata_status===a.metadataStatus,o=`${s.filename||""} ${s.id||""} ${C(s)}`.toLowerCase();return i&&(!a.metadataQuery||o.includes(a.metadataQuery))});if(!r.length){e.metadataBody.innerHTML='<tr><td colspan="7" class="metadata-empty">没有符合条件的 DOI CSV</td></tr>';return}e.metadataBody.innerHTML=r.map(s=>{const i=Number(s.metadata_total||s.success_pdf_count||0),o=Number(s.metadata_completed||0),d=i?Math.min(100,Math.round(o/i*100)):0,u=["queued","running"].includes(s.metadata_status),c=Number(s.success_pdf_count||0)>0,b=!!(s.output_exists||s.metadata_status!=="pending"),m=u?"处理中":b?"重新生成":"生成 Excel",p=s.download_url?`<a class="secondary metadata-action" href="${n(s.download_url)}" download>下载 Excel</a>`:"";return`
        <tr>
          <td>
            <strong class="metadata-filename">${n(s.filename||s.id)}</strong>
            <span class="metadata-job-id">${n(s.id)}</span>
          </td>
          <td>${n(C(s))}</td>
          <td><strong class="success-count">${Number(s.success_pdf_count||0).toLocaleString()}</strong></td>
          <td>
            <div class="metadata-progress-copy"><span>${o.toLocaleString()} / ${i.toLocaleString()}</span><em>${d}%</em></div>
            <div class="metadata-progress-track"><i style="width:${d}%"></i></div>
            <small>${Number(s.metadata_success||0).toLocaleString()} 成功 · ${Number(s.metadata_failed||0).toLocaleString()} 失败</small>
          </td>
          <td>
            <span class="badge metadata-${n(s.metadata_status)}">${it[s.metadata_status]||s.metadata_status}</span>
            ${s.metadata_message?`<small class="metadata-message" title="${n(s.metadata_message)}">${n(s.metadata_message)}</small>`:""}
          </td>
          <td>${O(s.metadata_finished_at)}</td>
          <td>
            <div class="metadata-actions">
              <button type="button" class="secondary metadata-action" data-generate="${n(s.id)}" data-force="${b?"1":"0"}" ${!c||u?"disabled":""}>${m}</button>
              ${p}
            </div>
          </td>
        </tr>`}).join(""),e.metadataBody.querySelectorAll("[data-generate]").forEach(s=>{s.addEventListener("click",()=>Ft(s.dataset.generate,s.dataset.force==="1",s))})}async function Ft(t,r,s){s.disabled=!0,s.textContent=r?"重新生成中":"正在启动";try{const i=await fetch(`/api/metadata/${f(t)}/generate`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({force:r})}),o=await i.json();if(!i.ok)throw new Error(o.error||"元数据任务启动失败");await x()}catch(i){alert(i.message),await x()}}async function jt(){await K(),a.view==="metadata"&&await x(),a.view==="quality"&&await v()}function Tt(){a.overviewTimer&&window.clearInterval(a.overviewTimer),a.overviewTimer=window.setInterval(jt,2500)}async function $(){await Ot(),a.view==="downloads"&&a.currentJobId&&await E(a.currentJobId)}async function Ot(){try{const t=await fetch("/api/jobs"),r=await t.json();if(!t.ok)throw new Error(r.error||"加载失败");a.jobs=r.jobs||[],a.downloadActivity=r.download_activity||await Bt(a.jobs),!a.currentJobId&&a.jobs.length&&(a.currentJobId=a.jobs[0].id),e.serverState.textContent="在线",Q()}catch{e.serverState.textContent="离线"}}async function Bt(t){const r=(t||[]).filter(i=>["running","queued"].includes(i.status)),s=await Promise.all(r.map(async i=>{try{const o=await fetch(`/api/jobs/${f(i.id)}`);return o.ok?await o.json():null}catch{return null}}));return{downloading_items:s.reduce((i,o)=>i+(o?.items||[]).filter(d=>d.status==="downloading").length,0),queued_items:s.reduce((i,o)=>i+(o?.items||[]).filter(d=>d.status==="queued").length,0),running_jobs:r.filter(i=>i.status==="running").length,queued_jobs:r.filter(i=>i.status==="queued").length}}async function E(t){const r=await fetch(`/api/jobs/${f(t)}`);r.ok&&(a.currentJob=await r.json(),a.currentJobId=t,Q(),Z(),await Rt(t),["finished","error","review_required"].includes(a.currentJob.status)&&D(),a.exportStatus?.status==="running"&&g())}async function Rt(t){try{const r=await fetch(`/api/jobs/${f(t)}/export/success`);if(!r.ok)return;a.exportStatus=await r.json(),k()}catch{a.exportStatus=null,k()}}function Q(){if(!a.jobs.length){e.jobsList.innerHTML='<div class="empty-list">没有任务</div>';return}e.jobsList.innerHTML=a.jobs.map(t=>{const r=t.total?Math.round(t.completed/t.total*100):0,s=W(t),i=s?`<em class="duplicate-badge">重复 · 第 ${Number(t.upload_count||1)} 次</em>`:"";return`
        <button type="button" class="job-card ${t.id===a.currentJobId?"active":""} ${s?"duplicate":""}" data-id="${t.id}">
          <strong><span>${n(t.filename)}</span>${i}</strong>
          <span>${C(t)} · ${y[t.status]||t.status} · ${t.completed}/${t.total} · ${r}%</span>
          <span class="upload-count">上传次数：${Number(t.upload_count||1)}</span>
          <i style="width:${r}%"></i>
        </button>`}).join(""),e.jobsList.querySelectorAll(".job-card").forEach(t=>{t.addEventListener("click",()=>E(t.dataset.id))})}function Z(){const t=a.currentJob;if(!t)return;const r=zt("downloading"),s=t.total?Math.round(t.completed/t.total*100):0;e.title.textContent=t.filename;const i=W(t)?` · 重复上传 · 第 ${Number(t.upload_count||1)} 次`:` · 上传次数 ${Number(t.upload_count||1)}`;e.meta.textContent=`${C(t)} · ${y[t.status]||t.status}${i} · ${t.message||"等待调度"} · ${O(t.created_at)}`,e.savePath.textContent=`保存路径：${t.pdf_output_path||"-"}`,e.savePath.title=t.pdf_output_path||"";const o=t.total>0&&t.completed<t.total;e.pause.disabled=!o||!["running","queued"].includes(t.status),e.resume.disabled=!o||!["paused","error","interrupted"].includes(t.status);const d=Number(t.failed||0)+Number(t.broken||0)+Number(t.timeout||0),u=["running","queued"].includes(t.status);e.retryFailed.disabled=d<=0||u,e.exportSuccess.disabled=Number(t.success||0)<=0,e.metrics.total.textContent=t.total||0,e.metrics.success.textContent=t.success||0,e.metrics.successRate.textContent=I(t.success,t.completed),e.metrics.successLabel.textContent="当前保留成功",e.metrics.failed.textContent=t.failed||0,e.metrics.failedRate.textContent=I(t.failed,t.completed),e.metrics.broken.textContent=t.broken||0,e.metrics.brokenRate.textContent=I(t.broken,t.completed);const c=t.status==="finished";e.metrics.failedLabel.textContent=c?"最终失败":"阶段失败",e.metrics.brokenLabel.textContent=c?"最终损坏":"阶段损坏",e.metrics.failedCard.title=c?"全部下载渠道均未取得可用 PDF":"当前渠道暂时失败；系统会在本阶段结束后继续尝试其他全部下载渠道",e.metrics.brokenCard.title=c?"全部渠道结束后，取得的文件仍未通过 PDF 统一校验":"当前渠道取得的文件未通过 PDF 校验；系统会继续尝试其他全部下载渠道",e.metrics.active.textContent=r,e.progressLabel.textContent=`${t.completed||0} / ${t.total||0}`,e.progressFill.style.width=`${s}%`,Jt(),Ht(),k(),T()}function k(){const t=a.currentJob,r=a.exportStatus;if(e.exportSuccess.disabled=!t||Number(t.success||0)<=0||r?.status==="running",e.exportDownload.classList.add("disabled"),e.exportDownload.removeAttribute("href"),!t){e.exportStatus.textContent="未导出";return}if(!r||r.status==="idle"){e.exportStatus.textContent="未导出";return}if(r.status==="running"){e.exportStatus.textContent=`打包中 ${r.completed||0}/${r.total||0}`;return}if(r.status==="ready"){e.exportStatus.textContent=`已生成 ${r.included||0} 个 · ${X(r.size||0)}`,r.download_url&&(e.exportDownload.href=r.download_url,e.exportDownload.classList.remove("disabled"));return}if(r.status==="error"){e.exportStatus.textContent=r.message||"导出失败";return}e.exportStatus.textContent=r.message||r.status}function Jt(){const t=(a.currentJob?.phases||[]).filter(s=>s.phase_key==="validation");if(Number(a.currentJob?.completed||0)<Number(a.currentJob?.total||0)&&t.every(s=>s.status!=="running")){e.phases.innerHTML='<div class="phase-empty">当前仍有论文等待下载或正在下载；PDF 统一校验尚未开始，旧轮次校验结果已失效</div>';return}if(!t.length){e.phases.innerHTML='<div class="phase-empty">PDF 校验将在所有下载来源处理完成后开始</div>';return}e.phases.innerHTML=t.map(s=>{const i=s.total||0,o=s.completed||0,d=i?Math.round(o/i*100):0;return`
        <div class="phase ${s.status}">
          <div class="phase-head">
            <strong>${n(s.label)}</strong>
            <span>${y[s.status]||s.status} · 第 ${s.run_id||0} 轮</span>
          </div>
          <div class="phase-line">
            <span>${o} / ${i}</span>
            <i><b style="width:${d}%"></b></i>
            <em>${d}%</em>
          </div>
          <div class="phase-counts">
            <span>通过 ${s.success||0}</span>
            <span>失败 ${s.failed||0}</span>
            <span>损坏 ${s.broken||0}</span>
          </div>
        </div>`}).join("")}function Ht(){const t=a.currentJob?.download_source_counts||{},r=Number(a.currentJob?.success||0),s=["Sci-Hub","OpenAlex","PMC","Europe PMC","Crossref","Semantic Scholar","DOAJ","DOI official page","publisher address"],i=Object.keys(t).filter(d=>!s.includes(d)),o=[...s,...i];e.downloadSourceSummary.innerHTML=`
    <strong class="download-source-title">下载来源成功统计</strong>
    <div class="download-source-cards">
      ${o.map(d=>`
        <div class="download-source-card">
          <span>${n(d)}</span>
          <div class="download-source-value">
            <b>${Number(t[d]||0).toLocaleString()}</b>
            <em>${I(Number(t[d]||0),r)}</em>
          </div>
        </div>`).join("")}
    </div>`}function T(){const t=a.currentJob;if(!t){e.body.innerHTML="";return}const r=(t.items||[]).filter(s=>{const i=a.status==="all"||s.status===a.status,o=!a.query||s.doi.toLowerCase().includes(a.query);return i&&o});e.body.innerHTML=r.slice(0,1e3).map(s=>{const i=s.status==="success"?`/api/pdfs/${f(t.id)}/${s.id}`:"",o=t.status!=="finished"&&["failed","broken","timeout"].includes(s.status)?`阶段${y[s.status]||s.status}`:y[s.status]||s.status;return`
        <tr>
          <td class="doi">${n(s.doi)}</td>
          <td><span class="badge ${n(s.status)}">${n(o)}</span></td>
          <td class="download-source">${n(s.download_source||"-")}</td>
          <td class="message">${s.error||s.identity_reason?`<button type="button" class="detail-button" data-id="${s.id}">详情</button>`:"-"}</td>
          <td>${i?`<button type="button" class="link-button" data-pdf="${i}">预览</button>`:""}</td>
        </tr>`}).join(""),e.body.querySelectorAll("[data-pdf]").forEach(s=>{s.addEventListener("click",()=>Vt(s.dataset.pdf))}),e.body.querySelectorAll("[data-id]").forEach(s=>{s.addEventListener("click",()=>{const i=(a.currentJob?.items||[]).find(o=>String(o.id)===s.dataset.id);i&&Ut(i)})})}function Vt(t){a.selectedPdf=t,e.pdfFrame.src=t,e.openPdf.href=t,e.openPdf.classList.remove("disabled"),e.previewEmpty.classList.add("hidden")}function Ut(t){e.detailDoi.textContent=t.doi;const r=a.currentJob?.attempts?.[String(t.id)]||{},s=[];t.error&&s.push(`最终状态原因:
${t.error}`),t.canonical_title&&s.push(`DOI官方标题：${t.canonical_title}
标题相似度：${Mt(t.title_similarity)}`),t.identity_reason&&s.push(`PDF身份校验：${t.identity_status||"-"}
${t.identity_reason}`),Object.values(r).forEach(i=>{s.push(`[${Qt(i.channel)}] 第 ${i.attempt_no} 次 · ${y[i.status]||i.status}
${i.error||"无错误信息"}`)}),e.detailMessage.textContent=s.join(`

`)||"没有错误信息",e.modal.classList.remove("hidden")}function G(){e.modal.classList.add("hidden")}function Kt(t){return e.duplicateMessage.textContent=`检测到这个文件以前已经上传过 ${t.previous_count||1} 次。本次将记录为第 ${t.upload_count||2} 次上传，确认后才会开始新的下载任务。`,e.duplicateMatches.innerHTML=(t.matches||[]).map(r=>`
        <div class="duplicate-match">
          <strong>${n(r.filename||r.id)}</strong>
          <span>${C(r)} · ${y[r.status]||r.status} · ${r.completed||0}/${r.total||0} · ${O(r.created_at)}</span>
        </div>`).join(""),e.duplicateMatches.innerHTML||(e.duplicateMatches.innerHTML='<div class="duplicate-match"><span>没有找到可展示的历史任务，但文件指纹已存在。</span></div>'),e.duplicateModal.classList.remove("hidden"),new Promise(r=>{a.duplicateResolver=r})}function M(t){if(e.duplicateModal.classList.contains("hidden"))return;e.duplicateModal.classList.add("hidden");const r=a.duplicateResolver;a.duplicateResolver=null,r&&r(!!t)}function zt(t){return(a.currentJob?.items||[]).filter(r=>r.status===t).length}function g(){D(),a.pollTimer=window.setInterval($,2500)}function D(){a.pollTimer&&window.clearInterval(a.pollTimer),a.pollTimer=null}function n(t){return String(t??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#039;")}function O(t){return t?new Date(t*1e3).toLocaleString():"-"}function I(t,r){return r?`${(Number(t||0)/Number(r)*100).toFixed(1)}%`:"0%"}function X(t){const r=Number(t||0);return r>=1024*1024*1024?`${(r/1024/1024/1024).toFixed(2)} GB`:r>=1024*1024?`${(r/1024/1024).toFixed(1)} MB`:r>=1024?`${(r/1024).toFixed(1)} KB`:`${r} B`}function C(t){const r=P[t.knowledge_base]||"未分类知识库",s=rt[t.source]||"未知来源",i=st[t.language]||"未分类语言";return`${r}/${s}/${i}`}function W(t){return!!(Number(t?.duplicate_upload||0)||Number(t?.upload_count||1)>1)}function f(t){return encodeURIComponent(t||"")}function Qt(t){return{scihub:"渠道 1 Sci-Hub",validation:"PDF 校验",openalex:"渠道 2 OpenAlex/OA",library:"渠道 3 图书馆/出版社"}[t]||t}dt();L();z();Promise.all([$(),K(),bt()]).then(()=>{a.currentJob&&!["finished","error","review_required"].includes(a.currentJob.status)&&g()});Tt();
