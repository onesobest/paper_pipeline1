(function(){const s=document.createElement("link").relList;if(s&&s.supports&&s.supports("modulepreload"))return;for(const n of document.querySelectorAll('link[rel="modulepreload"]'))r(n);new MutationObserver(n=>{for(const d of n)if(d.type==="childList")for(const u of d.addedNodes)u.tagName==="LINK"&&u.rel==="modulepreload"&&r(u)}).observe(document,{childList:!0,subtree:!0});function i(n){const d={};return n.integrity&&(d.integrity=n.integrity),n.referrerPolicy&&(d.referrerPolicy=n.referrerPolicy),n.crossOrigin==="use-credentials"?d.credentials="include":n.crossOrigin==="anonymous"?d.credentials="omit":d.credentials="same-origin",d}function r(n){if(n.ep)return;n.ep=!0;const d=i(n);fetch(n.href,d)}})();const e={jobs:[],downloadActivity:{downloading_items:0,queued_items:0,running_jobs:0,queued_jobs:0},currentJobId:null,currentJob:null,query:"",status:"all",pollTimer:null,selectedPdf:"",exportStatus:null,duplicateResolver:null,selectedUploadCheck:null,uploadCheckToken:0,view:"downloads",metadataItems:[],metadataQuery:"",metadataStatus:"all",audits:[],currentAuditId:null,auditItems:[],auditItemsLoading:!1,auditKnowledgeBase:"",auditFilteredSummary:{total:0,completed:0,relevant:0,irrelevant:0,manual_review:0,suggested_quarantine:0,ocr_required:0,identity_mismatch:0,identity_unverified:0,broken:0},auditStatus:"manual_review",auditOffset:0,auditLimit:200,auditItemsRequestToken:0,quarantineItems:[],libraryStats:{vaccine_vector:0,antigen_antibody_detection:0,total:0},ocrStatus:{enabled:!1,configured:!1,healthy:!1,message:"未检查"},overviewTimer:null},y={queued:"排队",running:"运行",downloading:"下载中",finished:"完成",success:"成功",failed:"失败",broken:"损坏",timeout:"超时",skipped:"跳过",interrupted:"中断",paused:"已暂停",error:"异常"},et=["all","queued","downloading","success","failed","broken","timeout"],N={vaccine_vector:"疫苗载体",antigen_antibody_detection:"抗原抗体检测"},at={cnki:"CNKI",wos:"WOS",unknown:"未知来源"},st={zh:"中文",en:"英文"},it={pending:"未生成",queued:"等待解析",running:"解析中",finished:"已完成",error:"生成失败",interrupted:"已中断"},M={manual_review:"待人工复核（尚未移动）",suggested_quarantine:"建议隔离（尚未移动）",identity_mismatch:"身份不匹配（已确认 DOI B，保留证据）",identity_unverified:"身份待验证（保留正式目录）",identity_repaired:"身份已自动修复，等待复审",ocr_required:"需要OCR",deferred:"已暂缓",expert_review:"待专家复核",confirmed_irrelevant:"已确认不相关",confirmed_mismatch:"已确认身份不匹配",confirmed_broken:"已确认损坏",passed:"自动通过",quarantined:"已隔离",checking:"已移入复核区",restored:"已恢复"},rt={passed:"身份匹配",mismatch:"身份不匹配",manual_review:"身份待确认",unverified:"身份待验证",broken:"PDF损坏",not_checked:"未核验身份"},nt={accepted:"相关",rejected:"不相关",manual_review:"相关性待确认"};document.querySelector("#app").innerHTML=`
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
          <div class="subtle">每个 CSV 批次下载或“重试失败项”完成后，后台立即审核该批次并更新论文元数据</div>
          <div class="save-path">自动分流：待人工复核 → data/check/；建议隔离 → data/quarantine/；疑似身份不匹配 → data/Identity mismatch/。仅移动，不删除PDF，可预览和恢复。</div>
        </div>
        <div id="ocr-status" class="save-path">远程 OCR：正在检查…</div>
        <div class="actions">
          <input id="quality-reviewer" class="reviewer-input" value="人工审核" aria-label="审核人" />
          <select id="audit-kb"><option value="">全部知识库</option><option value="antigen_antibody_detection">抗原抗体检测</option><option value="vaccine_vector">疫苗载体</option></select>
          <button id="start-audit" type="button">审核当前已下载PDF</button>
          <button id="refresh-quality" type="button" class="secondary">刷新</button>
        </div>
      </header>

      <section class="quality-grid">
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
`;const a={serverState:document.querySelector("#server-state"),navButtons:document.querySelectorAll("[data-view]"),downloadsView:document.querySelector("#downloads-view"),metadataView:document.querySelector("#metadata-view"),qualityView:document.querySelector("#quality-view"),downloadSideContent:document.querySelectorAll(".download-side-content"),metadataSideHelp:document.querySelector("#metadata-side-help"),qualitySideHelp:document.querySelector("#quality-side-help"),qualityAuditList:document.querySelector("#quality-audit-list"),qualityAuditCount:document.querySelector("#quality-audit-count"),qualityReviewer:document.querySelector("#quality-reviewer"),ocrStatus:document.querySelector("#ocr-status"),auditKb:document.querySelector("#audit-kb"),startAudit:document.querySelector("#start-audit"),refreshQuality:document.querySelector("#refresh-quality"),auditStatus:document.querySelector("#audit-status"),auditBulkAction:document.querySelector("#audit-bulk-action"),auditPrev:document.querySelector("#audit-prev"),auditNext:document.querySelector("#audit-next"),auditSummary:document.querySelector("#audit-summary"),auditBody:document.querySelector("#audit-body"),quarantineCount:document.querySelector("#quarantine-count"),quarantineBody:document.querySelector("#quarantine-body"),libraryTotal:document.querySelector("#library-total"),libraryVaccineCount:document.querySelector("#library-vaccine-count"),libraryAntigenCount:document.querySelector("#library-antigen-count"),form:document.querySelector("#upload-form"),dropzone:document.querySelector("#upload-dropzone"),file:document.querySelector("#file-input"),selectedFileName:document.querySelector("#selected-file-name"),selectedUploadCard:document.querySelector("#selected-upload-card"),uploadSubmit:document.querySelector("#upload-submit"),clearUpload:document.querySelector("#clear-upload"),localDirectoryImportForm:document.querySelector("#local-directory-import-form"),localFolderInput:document.querySelector("#local-folder-input"),localZipInput:document.querySelector("#local-zip-input"),localDirectoryImportSubmit:document.querySelector("#local-directory-import-submit"),localDirectoryImportResult:document.querySelector("#local-directory-import-result"),directoryImportForm:document.querySelector("#directory-import-form"),csvDirectory:document.querySelector("#csv-directory"),batchDownloadRoot:document.querySelector("#batch-download-root"),directoryImportSubmit:document.querySelector("#directory-import-submit"),directoryImportResult:document.querySelector("#directory-import-result"),jobsList:document.querySelector("#jobs-list"),refresh:document.querySelector("#refresh-jobs"),pause:document.querySelector("#pause-job"),resume:document.querySelector("#resume-job"),retryFailed:document.querySelector("#retry-failed"),exportSuccess:document.querySelector("#export-success"),exportDownload:document.querySelector("#export-download"),exportStatus:document.querySelector("#export-status"),phases:document.querySelector("#phase-strip"),downloadSourceSummary:document.querySelector("#download-source-summary"),title:document.querySelector("#job-title"),meta:document.querySelector("#job-meta"),savePath:document.querySelector("#job-save-path"),search:document.querySelector("#search-input"),tabs:document.querySelector("#status-tabs"),body:document.querySelector("#items-body"),progressLabel:document.querySelector("#progress-label"),progressFill:document.querySelector("#progress-fill"),pdfFrame:document.querySelector("#pdf-frame"),openPdf:document.querySelector("#open-pdf"),previewEmpty:document.querySelector("#preview-empty"),modal:document.querySelector("#detail-modal"),closeDetail:document.querySelector("#close-detail"),detailDoi:document.querySelector("#detail-doi"),detailMessage:document.querySelector("#detail-message"),duplicateModal:document.querySelector("#duplicate-modal"),closeDuplicate:document.querySelector("#close-duplicate"),cancelDuplicate:document.querySelector("#cancel-duplicate"),confirmDuplicate:document.querySelector("#confirm-duplicate"),duplicateMessage:document.querySelector("#duplicate-message"),duplicateMatches:document.querySelector("#duplicate-matches"),refreshMetadata:document.querySelector("#refresh-metadata"),metadataStatusFilter:document.querySelector("#metadata-status-filter"),metadataSearch:document.querySelector("#metadata-search"),metadataUpdatedAt:document.querySelector("#metadata-updated-at"),metadataBody:document.querySelector("#metadata-body"),metadataMetrics:{csv:document.querySelector("#metadata-csv-count"),pdf:document.querySelector("#metadata-pdf-count"),running:document.querySelector("#metadata-running-count"),finished:document.querySelector("#metadata-finished-count")},metrics:{total:document.querySelector("#metric-total"),success:document.querySelector("#metric-success"),successRate:document.querySelector("#metric-success-rate"),successLabel:document.querySelector("#metric-success-label"),failed:document.querySelector("#metric-failed"),failedRate:document.querySelector("#metric-failed-rate"),failedLabel:document.querySelector("#metric-failed-label"),failedCard:document.querySelector("#metric-failed-card"),broken:document.querySelector("#metric-broken"),brokenRate:document.querySelector("#metric-broken-rate"),brokenLabel:document.querySelector("#metric-broken-label"),brokenCard:document.querySelector("#metric-broken-card"),active:document.querySelector("#metric-active")}};a.form.addEventListener("submit",lt);a.file.addEventListener("change",J);a.clearUpload.addEventListener("click",V);a.localDirectoryImportForm.addEventListener("submit",ut);a.directoryImportForm.addEventListener("submit",ft);a.dropzone.addEventListener("click",t=>{t.target!==a.file&&a.file.click()});a.dropzone.addEventListener("keydown",t=>{(t.key==="Enter"||t.key===" ")&&(t.preventDefault(),a.file.click())});["dragenter","dragover"].forEach(t=>{a.dropzone.addEventListener(t,s=>{s.preventDefault(),a.dropzone.classList.add("drag-over")})});["dragleave","drop"].forEach(t=>{a.dropzone.addEventListener(t,s=>{s.preventDefault(),a.dropzone.classList.remove("drag-over")})});a.dropzone.addEventListener("drop",t=>{const s=Array.from(t.dataTransfer?.files||[]).find(dt);if(!s){alert("请选择 .csv 或 .xlsx 文件");return}const i=new DataTransfer;i.items.add(s),a.file.files=i.files,J()});a.refresh.addEventListener("click",w);a.pause.addEventListener("click",ht);a.resume.addEventListener("click",yt);a.retryFailed.addEventListener("click",bt);a.exportSuccess.addEventListener("click",vt);a.closeDetail.addEventListener("click",Z);a.closeDuplicate.addEventListener("click",()=>A(!1));a.cancelDuplicate.addEventListener("click",()=>A(!1));a.confirmDuplicate.addEventListener("click",()=>A(!0));a.navButtons.forEach(t=>{t.addEventListener("click",()=>gt(t.dataset.view))});a.refreshMetadata.addEventListener("click",k);a.refreshQuality.addEventListener("click",h);a.startAudit.addEventListener("click",qt);a.auditKb.addEventListener("change",async()=>{e.auditKnowledgeBase=a.auditKb.value,e.auditOffset=0;const t=S();v(),await t,v()});a.auditStatus.addEventListener("change",async()=>{e.auditStatus=a.auditStatus.value,e.auditOffset=0;const t=S();v(),await t,v()});a.auditBulkAction.addEventListener("click",()=>xt());a.auditPrev.addEventListener("click",async()=>{e.auditOffset=Math.max(0,e.auditOffset-e.auditLimit);const t=S();v(),await t,v()});a.auditNext.addEventListener("click",async()=>{if(e.auditItems.length<e.auditLimit)return;e.auditOffset+=e.auditLimit;const t=S();v(),await t,v()});a.metadataStatusFilter.addEventListener("change",()=>{e.metadataStatus=a.metadataStatusFilter.value,j()});a.metadataSearch.addEventListener("input",()=>{e.metadataQuery=a.metadataSearch.value.trim().toLowerCase(),j()});a.modal.addEventListener("click",t=>{t.target===a.modal&&Z()});a.duplicateModal.addEventListener("click",t=>{t.target===a.duplicateModal&&A(!1)});a.search.addEventListener("input",()=>{e.query=a.search.value.trim().toLowerCase(),T()});function ot(){a.tabs.innerHTML=et.map(t=>`<button type="button" data-status="${t}">${t==="all"?"全部":y[t]}</button>`).join(""),a.tabs.querySelectorAll("button").forEach(t=>{t.addEventListener("click",()=>{e.status=t.dataset.status,B(),T()})}),B()}function B(){a.tabs.querySelectorAll("button").forEach(t=>{t.classList.toggle("active",t.dataset.status===e.status)})}function dt(t){return/\.(csv|xlsx)$/i.test(t?.name||"")}function L(t=e.selectedUploadCheck){const s=a.file.files[0];if(a.selectedFileName.textContent=s?s.name:"支持 CSV / XLSX，也可点击选择",a.clearUpload.disabled=!s,!s){a.selectedUploadCard.className="selected-upload-card hidden",a.selectedUploadCard.innerHTML="";return}const i=!!t?.duplicate_upload,r=t?.checking?"检查中":`已上传 ${Number(t?.previous_count||0)} 次`,n=t?.total?` · ${Number(t.total).toLocaleString()} DOI`:"",d=G(s.size),u=i?'<em class="duplicate-badge">重复</em>':"",c=t?.error?`<span class="selected-file-error">${o(t.error)}</span>`:"";a.selectedUploadCard.className=`selected-upload-card ${i?"duplicate":""}`,a.selectedUploadCard.innerHTML=`
    <div class="selected-file-row">
      <strong>${o(s.name)}</strong>
      <span>${r}${n}</span>
      ${u}
      <small>${d}</small>
    </div>
    ${c}
  `}async function J(){const t=a.file.files[0];e.selectedUploadCheck=null;const s=++e.uploadCheckToken;if(L({checking:!!t}),!!t)try{const i=await H(t);if(s!==e.uploadCheckToken)return;e.selectedUploadCheck=i,L(i)}catch(i){if(s!==e.uploadCheckToken)return;e.selectedUploadCheck={error:i.message,previous_count:0,duplicate_upload:!1},L(e.selectedUploadCheck)}}function V(){e.uploadCheckToken+=1,e.selectedUploadCheck=null,a.file.value="",L()}async function lt(t){t.preventDefault();const s=a.file.files[0];if(!s)return;const i=a.uploadSubmit;i.disabled=!0,i.textContent="检查重复中";try{const r=e.selectedUploadCheck&&!e.selectedUploadCheck.error?e.selectedUploadCheck:await H(s);if(r.duplicate_upload&&!await Rt(r))return;i.textContent="上传中";const n=await ct(s);e.currentJobId=n.job_id,V(),await w(),g()}catch(r){alert(r.message)}finally{i.disabled=!1,i.textContent="上传"}}async function H(t){const s=new FormData;s.append("file",t);const i=await fetch("/api/uploads/check",{method:"POST",body:s}),r=await i.json();if(!i.ok)throw new Error(r.error||"重复检查失败");return r}async function ct(t){const s=new FormData;s.append("file",t);const i=await fetch("/api/jobs",{method:"POST",body:s}),r=await i.json();if(!i.ok)throw new Error(r.error||"上传失败");return r}async function ut(t){t.preventDefault();const s=Array.from(a.localFolderInput.files||[]),i=a.localZipInput.files[0];if(!s.length&&!i){alert("请选择本机 CSV 文件夹，或选择一个 ZIP 压缩包");return}if(s.length&&i){alert("请只选择文件夹或 ZIP 其中一种方式");return}const r=a.localDirectoryImportSubmit;r.disabled=!0,r.textContent="正在上传并扫描",a.localDirectoryImportResult.className="directory-import-result",a.localDirectoryImportResult.textContent="正在上传到服务器并递归扫描 CSV……";try{const n=new FormData;if(i)n.append("archive",i);else for(const c of s)n.append("files",c,c.webkitRelativePath||c.name);n.append("download_root",a.batchDownloadRoot.value.trim());const d=await fetch("/api/directory-imports/upload",{method:"POST",body:n}),u=await d.json();if(!d.ok)throw new Error(u.error||"本机文件夹上传失败");pt(a.localDirectoryImportResult,u,!0),(u.job_ids||[]).length&&(e.currentJobId=u.job_ids[0],await w(),g())}catch(n){a.localDirectoryImportResult.innerHTML=`<span class="selected-file-error">${o(n.message)}</span>`}finally{r.disabled=!1,r.textContent="上传并递归扫描下载"}}function pt(t,s,i=!1){const r=s.counts||{},n=(s.details||[]).filter(c=>["unclassified","invalid"].includes(c.status)).slice(0,8),d=n.length?`<details><summary>查看未导入文件</summary>${n.map(c=>`<span title="${o(c.message||"")}">${o(c.path)}：${o(c.message||"未导入")}</span>`).join("")}</details>`:"",u=i?`<span>服务器已接收 ${Number(s.received_files||0).toLocaleString()} 个 CSV；可在服务器导入目录保留原始上传文件。</span>`:"";t.innerHTML=`
    <strong>扫描完成：${Number(r.found||0).toLocaleString()} 个 CSV</strong>
    ${u}
    <span>新建任务 ${Number(r.imported||0).toLocaleString()}；跳过历史 CSV ${Number(r.previously_processed||0).toLocaleString()}</span>
    <span>疫苗载体 ${Number(r.vaccine_vector||0).toLocaleString()} DOI；抗原抗体检测 ${Number(r.antigen_antibody_detection||0).toLocaleString()} DOI</span>
    <span>无法分类 ${Number(r.unclassified||0).toLocaleString()}；文件无效 ${Number(r.invalid||0).toLocaleString()}</span>
    ${d}
  `}async function mt(){try{const t=await fetch("/api/directory-imports/config"),s=await t.json();t.ok&&!a.batchDownloadRoot.value&&(a.batchDownloadRoot.value=s.default_download_root||"")}catch{}}async function ft(t){t.preventDefault();const s=a.csvDirectory.value.trim(),i=a.batchDownloadRoot.value.trim();if(!s){alert("请先输入 CSV 目录地址");return}if(!i){alert("请先输入 PDF 下载根目录");return}const r=a.directoryImportSubmit;r.disabled=!0,r.textContent="正在递归扫描",a.directoryImportResult.className="directory-import-result",a.directoryImportResult.textContent="正在扫描 CSV，并检查历史处理记录……";try{const n=await fetch("/api/directory-imports",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({csv_directory:s,download_root:i})}),d=await n.json();if(!n.ok)throw new Error(d.error||"CSV 目录扫描失败");const u=d.counts||{},c=(d.details||[]).filter(p=>["unclassified","invalid"].includes(p.status)).slice(0,8),m=c.length?`<details><summary>查看未导入文件</summary>${c.map(p=>`<span title="${o(p.message||"")}">${o(p.path)}：${o(p.message||"未导入")}</span>`).join("")}</details>`:"";a.directoryImportResult.innerHTML=`
      <strong>扫描完成：${Number(u.found||0).toLocaleString()} 个 CSV</strong>
      <span>新建任务 ${Number(u.imported||0).toLocaleString()}；跳过历史 CSV ${Number(u.previously_processed||0).toLocaleString()}</span>
      <span>疫苗载体 ${Number(u.vaccine_vector||0).toLocaleString()} DOI；抗原抗体检测 ${Number(u.antigen_antibody_detection||0).toLocaleString()} DOI</span>
      <span>无法分类 ${Number(u.unclassified||0).toLocaleString()}；文件无效 ${Number(u.invalid||0).toLocaleString()}</span>
      ${m}
    `,(d.job_ids||[]).length&&(e.currentJobId=d.job_ids[0],await w(),g())}catch(n){a.directoryImportResult.innerHTML=`<span class="selected-file-error">${o(n.message)}</span>`}finally{r.disabled=!1,r.textContent="扫描并开始下载"}}async function bt(){if(!e.currentJobId)return;const t=a.retryFailed;t.disabled=!0;try{const s=await fetch(`/api/jobs/${b(e.currentJobId)}/retry`,{method:"POST"}),i=await s.json();if(!s.ok)throw new Error(i.error||"重试失败项失败");await I(e.currentJobId),g()}catch(s){alert(s.message)}finally{t.disabled=!1}}async function yt(){if(e.currentJobId){a.resume.disabled=!0;try{const t=await fetch(`/api/jobs/${b(e.currentJobId)}/resume`,{method:"POST"}),s=await t.json();if(!t.ok)throw new Error(s.error||"继续下载失败");await I(e.currentJobId),g()}catch(t){alert(t.message)}finally{a.resume.disabled=!1}}}async function vt(){if(e.currentJobId){a.exportSuccess.disabled=!0;try{const t=await fetch(`/api/jobs/${b(e.currentJobId)}/export/success`,{method:"POST"}),s=await t.json();if(!t.ok)throw new Error(s.error||"导出失败");e.exportStatus=s,x(),g()}catch(t){alert(t.message)}finally{x()}}}async function ht(){if(e.currentJobId){a.pause.disabled=!0;try{const t=await fetch(`/api/jobs/${b(e.currentJobId)}/pause`,{method:"POST"}),s=await t.json();if(!t.ok)throw new Error(s.error||"暂停下载失败");await I(e.currentJobId),alert("已停止领取新的 DOI；当前正在执行的少量下载请求完成后，任务将保持暂停。")}catch(t){alert(t.message)}finally{Q()}}}function gt(t){e.view=["metadata","quality"].includes(t)?t:"downloads";const s=e.view==="metadata",i=e.view==="quality",r=e.view==="downloads";a.downloadsView.classList.toggle("view-hidden",!r),a.metadataView.classList.toggle("view-hidden",!s),a.qualityView.classList.toggle("view-hidden",!i),a.downloadSideContent.forEach(n=>n.classList.toggle("view-hidden",!r)),a.metadataSideHelp.classList.toggle("view-hidden",!s),a.qualitySideHelp.classList.toggle("view-hidden",!i),a.navButtons.forEach(n=>n.classList.toggle("active",n.dataset.view===e.view)),s?(E(),k()):i?(E(),h()):w().then(()=>{e.currentJob&&!["finished","error","review_required"].includes(e.currentJob.status)&&g()})}async function U(){try{const t=await fetch("/api/library-stats"),s=await t.json();if(!t.ok)throw new Error(s.error||"统计加载失败");e.libraryStats=s,z()}catch{}}function z(){if(e.libraryStats.source==="initializing"&&e.libraryStats.scanning){a.libraryVaccineCount.textContent="统计中…",a.libraryAntigenCount.textContent="统计中…",a.libraryTotal.textContent="统计中…";return}a.libraryVaccineCount.textContent=Number(e.libraryStats.vaccine_vector||0).toLocaleString(),a.libraryAntigenCount.textContent=Number(e.libraryStats.antigen_antibody_detection||0).toLocaleString(),a.libraryTotal.textContent=Number(e.libraryStats.total||0).toLocaleString()}async function k(){try{a.refreshMetadata.disabled=!0;const t=await fetch("/api/metadata"),s=await t.json();if(!t.ok)throw new Error(s.error||"论文元数据加载失败");e.metadataItems=s.items||[],a.metadataUpdatedAt.textContent=`更新时间：${new Date().toLocaleString()}`,j()}catch(t){e.view==="metadata"&&(a.metadataUpdatedAt.textContent=t.message)}finally{a.refreshMetadata.disabled=!1}}async function h(){try{a.refreshQuality.disabled=!0;const[t,s,i]=await Promise.all([fetch("/api/audits"),fetch("/api/quarantine"),fetch("/api/ocr/status")]),[r,n,d]=await Promise.all([t.json(),s.json(),i.json()]);if(!t.ok)throw new Error(r.error||"审计任务加载失败");if(!s.ok)throw new Error(n.error||"隔离区加载失败");e.audits=r.items||[],e.quarantineItems=n.items||[],e.ocrStatus=i.ok?d:{enabled:!1,configured:!1,healthy:!1,message:d.error||"OCR 状态读取失败"};const u=e.audits.find(m=>["queued","running"].includes(m.status)),c=e.audits.find(m=>m.id===e.currentAuditId);u&&(!c||c.status==="error")&&(e.currentAuditId=u.id,e.auditOffset=0),!e.currentAuditId&&e.audits.length&&(e.currentAuditId=e.audits[0].id),e.currentAuditId&&!e.audits.some(m=>m.id===e.currentAuditId)&&(e.currentAuditId=e.audits[0]?.id||null),await S(),v()}catch(t){e.view==="quality"&&alert(t.message)}finally{a.refreshQuality.disabled=!1}}async function S(){const t=++e.auditItemsRequestToken;if(e.auditItemsLoading=!0,e.auditItems=[],!e.currentAuditId){e.auditFilteredSummary={total:0,completed:0,relevant:0,irrelevant:0,manual_review:0,suggested_quarantine:0,ocr_required:0,identity_mismatch:0,identity_unverified:0,broken:0},e.auditItemsLoading=!1;return}const s=e.currentAuditId,i=e.auditStatus,r=e.auditKnowledgeBase,n=e.auditOffset,d=new URLSearchParams({limit:String(e.auditLimit),offset:String(e.auditOffset)});i&&d.set("status",i),r&&d.set("knowledge_base",r);const u=new URLSearchParams;r&&u.set("knowledge_base",r);try{const[c,m]=await Promise.all([fetch(`/api/audits/${b(s)}/items?${d}`),fetch(`/api/audits/${b(s)}/summary?${u}`)]),[p,f]=await Promise.all([c.json(),m.json()]);if(!c.ok)throw new Error(p.error||"审计记录加载失败");if(!m.ok)throw new Error(f.error||"审计汇总加载失败");if(t!==e.auditItemsRequestToken||s!==e.currentAuditId||i!==e.auditStatus||r!==e.auditKnowledgeBase||n!==e.auditOffset)return;e.auditItems=p.items||[],e.auditFilteredSummary=f,e.auditItemsLoading=!1}catch(c){throw t===e.auditItemsRequestToken&&(e.auditItemsLoading=!1),c}}function v(){const t=e.ocrStatus||{},s=t.healthy?"已连接":t.configured?"连接异常":"未配置";a.ocrStatus.textContent=`远程 PaddleOCR：${s} · 仅扫描普通全文提取失败的 PDF · 并发 ${Number(t.workers||0)} · 最多 ${Number(t.max_pages||0)} 页 · ${t.message||""}`,wt(),$t()}function wt(){a.auditKb.value=e.auditKnowledgeBase,a.auditStatus.value=e.auditStatus,a.auditPrev.disabled=e.auditItemsLoading||e.auditOffset===0,a.auditNext.disabled=e.auditItemsLoading||e.auditItems.length<e.auditLimit,St();const t=e.audits.find(l=>l.id===e.currentAuditId),s=e.auditStatus==="suggested_quarantine"?{label:"全部隔离",className:"danger-action"}:e.auditStatus==="manual_review"?{label:"全部复核",className:"secondary"}:e.auditStatus==="identity_mismatch"?{label:"重新核验身份不匹配",className:"secondary"}:null;a.auditBulkAction.className=s?s.className:"secondary hidden",a.auditBulkAction.textContent=s?.label||"",a.auditBulkAction.disabled=!t||t.status!=="finished"||e.auditItemsLoading;const i=e.auditKnowledgeBase?e.auditFilteredSummary:null,r=N[e.auditKnowledgeBase]||"全部知识库",n=t?.mode==="full"?"全库完整审核":t?.paper_job_id?"CSV批次审核":"历史全局增量审核",d=t?.automatic?"后端自动触发":"人工发起",u=t?.strategy==="metadata_first"?"Excel 元数据优先":"PDF 完整扫描（旧任务）",c=Number(i?.total??t?.total??0),m=Number(i?.completed??t?.completed??0),p=c>0?Math.min(100,Math.round(m/c*100)):t?.status==="finished"?100:0,f=t?.status==="finished"?"is-finished":t?.status==="error"?"is-error":"is-running",q=e.auditKnowledgeBase?`?knowledge_base=${encodeURIComponent(e.auditKnowledgeBase)}`:"",F=["finished","error"].includes(t?.status);a.auditSummary.innerHTML=t?`<div class="audit-progress-block ${f}">
         <div class="audit-progress-head">
           <strong>${m.toLocaleString()} / ${c.toLocaleString()}</strong>
           <span class="audit-progress-percent">${o(y[t.status]||t.status)} · ${p}%</span>
         </div>
         <div class="audit-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${p}">
           <i style="width:${p}%"></i>
         </div>
         <span>${n}（${d}） · ${u} · 当前筛选：${o(r)}<br>相关性统计：相关 ${Number(i?.relevant??t.relevant??0).toLocaleString()} · 不相关 ${Number(i?.irrelevant??t.irrelevant??0).toLocaleString()}<br>本次判定与自动分流：待复核 ${Number(i?.manual_review??t.manual_review??0).toLocaleString()}（→ data/check） · 建议隔离 ${Number(i?.suggested_quarantine??t.suggested_quarantine??0).toLocaleString()}（→ data/quarantine） · 身份不匹配 ${Number(i?.identity_mismatch??t.identity_mismatch??0).toLocaleString()}（→ data/Identity mismatch） · 身份待验证 ${Number(i?.identity_unverified??t.identity_unverified??0).toLocaleString()}（保留正式目录） · 需要OCR ${Number(i?.ocr_required??t.ocr_required??0).toLocaleString()}（暂不移动）</span>
         <span>Excel 快速判定 ${Number(i?.metadata_fast??t.metadata_fast??0).toLocaleString()} · PDF 补充核验 ${Number(i?.pdf_fallback??t.pdf_fallback??0).toLocaleString()} · 其中全文扫描 ${Number(i?.fulltext_scanned??t.fulltext_scanned??0).toLocaleString()} · 缺少 Excel 元数据 ${Number(i?.metadata_missing??t.metadata_missing??0).toLocaleString()}</span>
         <span>${o(t.message||"")}</span>
       </div>
       ${t.status==="running"?'<button class="secondary" data-audit-task="pause">暂停扫描</button>':""}
       ${["paused","error"].includes(t.status)?`<button class="secondary" data-audit-task="resume">${t.status==="error"?"修复后继续扫描":"继续扫描"}</button>`:""}
       <a class="secondary" href="/api/audits/${b(t.id)}/report.csv${q}" download>导出当前筛选CSV</a>
       ${F?`
         <button class="danger-action" data-delete-audit="${o(t.id)}">仅删除审核记录</button>
         <button class="secondary" data-delete-reaudit="${o(t.id)}">删除并重新审核</button>
       `:""}`:"请选择或创建审计任务";const _=M[e.auditStatus]||"全部状态";a.auditBody.innerHTML=e.auditItemsLoading?`<tr><td colspan="4" class="metadata-empty">正在加载“${o(_)}”论文…</td></tr>`:e.auditItems.length?e.auditItems.map(l=>{const W=["confirmed_irrelevant","confirmed_mismatch","confirmed_broken"].includes(l.audit_status),Y=l.audit_method==="metadata_excel"?"Excel 元数据快速判定":l.audit_method==="pdf_ocr"?"远程 PaddleOCR 全文扫描":l.audit_method==="pdf_fulltext"?"PDF 全文扫描":"PDF 补充核验",tt=["pdf_fulltext","pdf_ocr"].includes(l.audit_method)?`<small>全文：${o(l.fulltext_quality||"未记录")} · ${Number(l.fulltext_extracted_pages||0)}/${Number(l.fulltext_scanned_pages||0)} 页有文字 · ${Number(l.fulltext_characters||0).toLocaleString()} 字符</small>`:"";return`<tr>
          <td><strong>${o(l.expected_doi||"数据库无DOI")}</strong><small title="${o(l.pdf_path)}">${o(Dt(l.pdf_path))}</small></td>
          <td><span>身份：${o(rt[l.identity_status]||l.identity_status||"-")} · 相关性：${o(nt[l.relevance_status]||l.relevance_status||"-")}</span><small>方式：${Y} · 元数据：${o(l.metadata_completeness||"未记录")}</small>${tt}<small>${o(l.reason||"")}</small>${l.identity_repair_status?`<small>重新匹配：${o(l.identity_repair_status)}${l.identity_repair_reason?` · ${o(l.identity_repair_reason)}`:""}</small>`:""}</td>
          <td><span class="badge ${o(l.audit_status||"")}">审核结果：${o(M[l.audit_status]||l.audit_status||"-")}</span><small>${o(l.reviewed_by||"未人工审核")}</small></td>
          <td><div class="quality-actions quality-table-actions">
            <a class="secondary" href="/api/audits/items/${l.id}/pdf" target="_blank">查看PDF</a>
            <button data-audit-review="${l.id}" data-decision="relevant">保留</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="irrelevant">不相关</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="identity_mismatch">身份不匹配</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="deferred">暂缓</button>
            <button class="secondary" data-audit-review="${l.id}" data-decision="expert_review">转专家</button>
            ${W?`<button class="danger-action" data-quarantine="${l.id}">移入隔离区</button>`:""}
          </div></td>
        </tr>`}).join(""):`<tr><td colspan="4" class="metadata-empty">“${o(_)}”状态下共有 0 篇论文</td></tr>`,a.auditBody.querySelectorAll("[data-audit-review]").forEach(l=>{l.addEventListener("click",()=>Lt(l.dataset.auditReview,l.dataset.decision))}),a.auditBody.querySelectorAll("[data-quarantine]").forEach(l=>{l.addEventListener("click",()=>kt(l.dataset.quarantine))}),a.auditSummary.querySelectorAll("[data-audit-task]").forEach(l=>{l.addEventListener("click",()=>_t(l.dataset.auditTask,l))}),a.auditSummary.querySelectorAll("[data-delete-audit]").forEach(l=>{l.addEventListener("click",()=>R(l.dataset.deleteAudit,!1,l))}),a.auditSummary.querySelectorAll("[data-delete-reaudit]").forEach(l=>{l.addEventListener("click",()=>R(l.dataset.deleteReaudit,!0,l))})}function St(){if(a.qualityAuditCount.textContent=`${e.audits.length.toLocaleString()} 次`,!e.audits.length){a.qualityAuditList.innerHTML='<div class="quality-audit-empty">尚无审核记录</div>';return}a.qualityAuditList.innerHTML=e.audits.map(t=>{const s=t.mode==="full"?"全库完整审核":t.paper_job_id?"CSV批次审核":"历史全局增量审核",i=y[t.status]||t.status,r=t.created_at?new Date(t.created_at*1e3):null,n=r?r.toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:!1}):"时间未知",d=t.paper_job_id?`<small title="${o(t.paper_job_id)}">CSV批次：${o(t.paper_job_id)}</small>`:"";return`
      <button type="button" class="quality-audit-record ${t.id===e.currentAuditId?"active":""}" data-audit-id="${o(t.id)}">
        <span class="quality-audit-record-head"><strong>${o(n)} · ${s}</strong><em class="audit-record-status ${o(t.status)}">${o(i)}</em></span>
        <span class="quality-audit-record-progress">${Number(t.completed||0).toLocaleString()} / ${Number(t.total||0).toLocaleString()}</span>
        ${d}
        <small>相关性：相关 ${Number(t.relevant||0).toLocaleString()} · 不相关 ${Number(t.irrelevant||0).toLocaleString()}<br>本次分流：复核区 ${Number(t.manual_review||0).toLocaleString()} · 隔离区 ${Number(t.suggested_quarantine||0).toLocaleString()} · 身份不匹配区 ${Number(t.identity_mismatch||0).toLocaleString()}</small>
      </button>`}).join(""),a.qualityAuditList.querySelectorAll("[data-audit-id]").forEach(t=>{t.addEventListener("click",async()=>{e.currentAuditId=t.dataset.auditId||null,e.auditOffset=0,await S(),v()})})}function $t(){a.quarantineCount.textContent=e.quarantineItems.filter(t=>t.status==="quarantined").length.toLocaleString(),a.quarantineBody.innerHTML=e.quarantineItems.length?e.quarantineItems.map(t=>`<tr>
        <td>${o(t.reason)}</td>
        <td class="quality-path-cell"><small title="${o(t.original_path)}">${o(t.original_path)}</small></td>
        <td class="quality-path-cell"><small title="${o(t.quarantine_path)}">${o(t.quarantine_path)}</small></td>
        <td><span class="badge">${o(t.status)}</span></td>
        <td><div class="quality-actions quality-table-actions">${t.status==="quarantined"?`<a class="secondary" href="/api/quarantine/${t.id}/pdf" target="_blank">预览PDF</a><button class="secondary" data-restore="${t.id}" title="恢复到移动前的PDF下载目录">恢复到PDF原目录</button>`:"已恢复"}</div></td>
      </tr>`).join(""):'<tr><td colspan="5" class="metadata-empty">隔离区没有记录</td></tr>',a.quarantineBody.querySelectorAll("[data-restore]").forEach(t=>{t.addEventListener("click",()=>Ct(t.dataset.restore))})}async function qt(){if(!confirm("将按当前新规则完整审核正式目录中的全部 PDF；检测完成后三类问题论文自动移动到对应目录，但不会删除PDF。确定开始吗？"))return;const t=await $("/api/audits",{knowledge_base:a.auditKb.value,mode:"full"});e.currentAuditId=t.audit_id,await h()}async function _t(t,s){if(!e.currentAuditId)return;const i=s?.textContent||"";s&&(s.disabled=!0,s.textContent=t==="resume"?"正在继续…":"正在暂停…");try{await $(`/api/audits/${b(e.currentAuditId)}/${t}`,{}),await h()}catch(r){alert(`操作失败：${r.message}`)}finally{s?.isConnected&&(s.disabled=!1,s.textContent=i)}}async function R(t,s,i){const r=e.audits.find(m=>m.id===t),n=r?.knowledge_base?N[r.knowledge_base]||r.knowledge_base:"全部知识库";if(!confirm(`确定处理这次“${n}”审核任务吗？

${s?"删除旧记录后，将立即对同一范围的现存 PDF 重新审核；三类问题论文自动移动到对应目录，但不会删除PDF。":"只删除审核任务和审核结果，删除后不会自动重新审核。"}
${s?"不会永久删除 PDF；重新审核完成后会自动移动三类问题论文，且都可恢复。":"不会删除或移动任何 PDF。"}`))return;const c=i?.textContent||"";i&&(i.disabled=!0,i.textContent=s?"正在重新创建…":"正在删除…");try{if(!s&&!(await fetch("/api/directory-imports/config")).ok)throw new Error("当前仍是旧版后端。为避免旧接口误创建重审任务，请先重启后端，再执行“仅删除审核记录”。");const m=s?`/api/audits/${b(t)}/delete-and-reaudit`:`/api/audits/${b(t)}`;let p=await fetch(m,{method:s?"POST":"DELETE"}),f=await p.json().catch(()=>({}));if(s&&p.status===404&&(p=await fetch(`/api/audits/${b(t)}`,{method:"DELETE"}),f=await p.json().catch(()=>({}))),!p.ok)throw new Error(f.error||"删除审核记录失败");e.currentAuditId=s&&f.reaudit_id||null,e.auditOffset=0,await h(),alert(s?"旧审核记录已删除，新的审核任务已经创建；完成后会自动分流三类问题论文，但不会删除PDF。":"审核记录已删除；没有删除或移动任何 PDF，也没有创建新的审核任务。")}catch(m){alert(`操作失败：${m.message}`)}finally{i?.isConnected&&(i.disabled=!1,i.textContent=c)}}async function Lt(t,s){const i=s==="relevant"?prompt("可选：填写保留理由")||"":prompt("请填写审核理由：")||"";if(s!=="relevant"&&!i)return;(await $(`/api/audits/items/${t}/review`,{decision:s,reviewer:P(),note:i})).metadata_refresh_queued&&s==="relevant"&&alert("已确认保留；最终知识库 Excel 已进入自动刷新队列。"),await h()}async function kt(t){if(!confirm("只允许隔离已人工确认的问题论文。文件将移动到 data/quarantine，可恢复。继续吗？"))return;(await $(`/api/audits/items/${t}/quarantine`,{reviewer:P()})).metadata_refresh_queued&&alert("论文已移入隔离区，对应元数据 Excel 已进入自动重建队列。"),await h()}async function xt(){const t=e.audits.find(p=>p.id===e.currentAuditId);if(!t||t.status!=="finished"){alert("请等待当前审核任务完成后再执行批量移动。");return}const s=e.auditStatus==="suggested_quarantine",i=e.auditStatus==="manual_review",r=e.auditStatus==="identity_mismatch";if(!s&&!i&&!r)return;const n=e.auditKnowledgeBase?N[e.auditKnowledgeBase]||e.auditKnowledgeBase:"全部知识库",c=r?`将本次审核中“${n}”范围内已有的身份不匹配记录重新核验。

只读取 data/paper_metadata 和这批 PDF，不扫描全库；可验证 DOI A 的论文恢复正式目录，证据不足的论文保留正式目录并标记“身份待验证”，只有确认 DOI B 的论文才保留在 data/Identity mismatch 并尝试官方来源重新匹配下载。`:`将本次审核中“${n}”范围内全部“${s?"建议隔离":r?"重新核验身份不匹配":"待人工复核"}”论文移动到 ${s?"data/quarantine":r?"仅这批既有身份不匹配记录":"data/check"}？

该操作处理全部匹配论文，不只处理当前页面。`;if(!confirm(c))return;const m=a.auditBulkAction.textContent;a.auditBulkAction.disabled=!0,a.auditBulkAction.textContent=s?"正在全部隔离…":r?"正在重新核验…":"正在全部复核…";try{const p=s?"bulk-quarantine":r?"identity-reverify":"bulk-check",f=await $(`/api/audits/${b(t.id)}/${p}`,{knowledge_base:e.auditKnowledgeBase,reviewer:P()});if(e.auditOffset=0,await h(),r){alert(f.started?`已启动身份重新核验：${Number(f.total||0).toLocaleString()} 篇。不会扫描全库；只有确认 DOI B 的论文才会继续走官方来源重新匹配下载。`:"当前筛选范围没有可重新核验的身份不匹配论文，或这些论文已在处理中。");return}const q=(f.failures||[]).slice(0,3).map(_=>`记录 ${_.item_id}：${_.error}`).join(`
`),F=f.failed?`；失败 ${Number(f.failed).toLocaleString()} 篇${q?`

失败示例：
${q}`:""}`:"";alert(`批量处理完成：匹配 ${Number(f.matched||0).toLocaleString()} 篇，成功移动 ${Number(f.moved||0).toLocaleString()} 篇${F}。`)}catch(p){alert(`批量处理失败：${p.message}`)}finally{a.auditBulkAction.isConnected&&(a.auditBulkAction.disabled=!1,a.auditBulkAction.textContent=m)}}async function Ct(t){if(!confirm("将论文恢复到移动前的 PDF 原下载路径（通常为 data/pdfs/...）？"))return;(await $(`/api/quarantine/${t}/restore`,{reviewer:P()})).metadata_refresh_queued&&alert("论文已恢复，对应元数据 Excel 已进入自动重建队列。"),await h()}async function $(t,s){const i=await fetch(t,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(s)}),r=await i.json();if(!i.ok)throw new Error(r.error||"操作失败");return r}function P(){return a.qualityReviewer.value.trim()||"人工审核"}function It(t){return t==null?"-":`${Math.round(Number(t)*100)}%`}function Dt(t){return String(t||"").split(/[\\/]/).pop()||""}function j(){const t=e.metadataItems||[];a.metadataMetrics.csv.textContent=t.length.toLocaleString(),a.metadataMetrics.pdf.textContent=t.reduce((i,r)=>i+Number(r.success_pdf_count||0),0).toLocaleString(),a.metadataMetrics.running.textContent=t.filter(i=>["queued","running"].includes(i.metadata_status)).length.toLocaleString(),a.metadataMetrics.finished.textContent=t.filter(i=>i.output_exists).length.toLocaleString();const s=t.filter(i=>{const r=e.metadataStatus==="all"||i.metadata_status===e.metadataStatus,n=`${i.filename||""} ${i.id||""} ${C(i)}`.toLowerCase();return r&&(!e.metadataQuery||n.includes(e.metadataQuery))});if(!s.length){a.metadataBody.innerHTML='<tr><td colspan="7" class="metadata-empty">没有符合条件的 DOI CSV</td></tr>';return}a.metadataBody.innerHTML=s.map(i=>{const r=Number(i.metadata_total||i.success_pdf_count||0),n=Number(i.metadata_completed||0),d=r?Math.min(100,Math.round(n/r*100)):0,u=["queued","running"].includes(i.metadata_status),c=Number(i.success_pdf_count||0)>0,m=!!(i.output_exists||i.metadata_status!=="pending"),p=u?"处理中":m?"重新生成":"生成 Excel",f=i.download_url?`<a class="secondary metadata-action" href="${o(i.download_url)}" download>下载 Excel</a>`:"";return`
        <tr>
          <td>
            <strong class="metadata-filename">${o(i.filename||i.id)}</strong>
            <span class="metadata-job-id">${o(i.id)}</span>
          </td>
          <td>${o(C(i))}</td>
          <td><strong class="success-count">${Number(i.success_pdf_count||0).toLocaleString()}</strong></td>
          <td>
            <div class="metadata-progress-copy"><span>${n.toLocaleString()} / ${r.toLocaleString()}</span><em>${d}%</em></div>
            <div class="metadata-progress-track"><i style="width:${d}%"></i></div>
            <small>${Number(i.metadata_success||0).toLocaleString()} 成功 · ${Number(i.metadata_failed||0).toLocaleString()} 失败</small>
          </td>
          <td>
            <span class="badge metadata-${o(i.metadata_status)}">${it[i.metadata_status]||i.metadata_status}</span>
            ${i.metadata_message?`<small class="metadata-message" title="${o(i.metadata_message)}">${o(i.metadata_message)}</small>`:""}
          </td>
          <td>${O(i.metadata_finished_at)}</td>
          <td>
            <div class="metadata-actions">
              <button type="button" class="secondary metadata-action" data-generate="${o(i.id)}" data-force="${m?"1":"0"}" ${!c||u?"disabled":""}>${p}</button>
              ${f}
            </div>
          </td>
        </tr>`}).join(""),a.metadataBody.querySelectorAll("[data-generate]").forEach(i=>{i.addEventListener("click",()=>Et(i.dataset.generate,i.dataset.force==="1",i))})}async function Et(t,s,i){i.disabled=!0,i.textContent=s?"重新生成中":"正在启动";try{const r=await fetch(`/api/metadata/${b(t)}/generate`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({force:s})}),n=await r.json();if(!r.ok)throw new Error(n.error||"元数据任务启动失败");await k()}catch(r){alert(r.message),await k()}}async function Nt(){await U(),e.view==="metadata"&&await k(),e.view==="quality"&&await h()}function Pt(){e.overviewTimer&&window.clearInterval(e.overviewTimer),e.overviewTimer=window.setInterval(Nt,2500)}async function w(){await At(),e.view==="downloads"&&e.currentJobId&&await I(e.currentJobId)}async function At(){try{const t=await fetch("/api/jobs"),s=await t.json();if(!t.ok)throw new Error(s.error||"加载失败");e.jobs=s.jobs||[],e.downloadActivity=s.download_activity||await Ft(e.jobs),!e.currentJobId&&e.jobs.length&&(e.currentJobId=e.jobs[0].id),a.serverState.textContent="在线",K()}catch{a.serverState.textContent="离线"}}async function Ft(t){const s=(t||[]).filter(r=>["running","queued"].includes(r.status)),i=await Promise.all(s.map(async r=>{try{const n=await fetch(`/api/jobs/${b(r.id)}`);return n.ok?await n.json():null}catch{return null}}));return{downloading_items:i.reduce((r,n)=>r+(n?.items||[]).filter(d=>d.status==="downloading").length,0),queued_items:i.reduce((r,n)=>r+(n?.items||[]).filter(d=>d.status==="queued").length,0),running_jobs:s.filter(r=>r.status==="running").length,queued_jobs:s.filter(r=>r.status==="queued").length}}async function I(t){const s=await fetch(`/api/jobs/${b(t)}`);s.ok&&(e.currentJob=await s.json(),e.currentJobId=t,K(),Q(),await jt(t),["finished","error","review_required"].includes(e.currentJob.status)&&E(),e.exportStatus?.status==="running"&&g())}async function jt(t){try{const s=await fetch(`/api/jobs/${b(t)}/export/success`);if(!s.ok)return;e.exportStatus=await s.json(),x()}catch{e.exportStatus=null,x()}}function K(){if(!e.jobs.length){a.jobsList.innerHTML='<div class="empty-list">没有任务</div>';return}a.jobsList.innerHTML=e.jobs.map(t=>{const s=t.total?Math.round(t.completed/t.total*100):0,i=X(t),r=i?`<em class="duplicate-badge">重复 · 第 ${Number(t.upload_count||1)} 次</em>`:"";return`
        <button type="button" class="job-card ${t.id===e.currentJobId?"active":""} ${i?"duplicate":""}" data-id="${t.id}">
          <strong><span>${o(t.filename)}</span>${r}</strong>
          <span>${C(t)} · ${y[t.status]||t.status} · ${t.completed}/${t.total} · ${s}%</span>
          <span class="upload-count">上传次数：${Number(t.upload_count||1)}</span>
          <i style="width:${s}%"></i>
        </button>`}).join(""),a.jobsList.querySelectorAll(".job-card").forEach(t=>{t.addEventListener("click",()=>I(t.dataset.id))})}function Q(){const t=e.currentJob;if(!t)return;const s=Jt("downloading"),i=t.total?Math.round(t.completed/t.total*100):0;a.title.textContent=t.filename;const r=X(t)?` · 重复上传 · 第 ${Number(t.upload_count||1)} 次`:` · 上传次数 ${Number(t.upload_count||1)}`;a.meta.textContent=`${C(t)} · ${y[t.status]||t.status}${r} · ${t.message||"等待调度"} · ${O(t.created_at)}`,a.savePath.textContent=`保存路径：${t.pdf_output_path||"-"}`,a.savePath.title=t.pdf_output_path||"";const n=t.total>0&&t.completed<t.total;a.pause.disabled=!n||!["running","queued"].includes(t.status),a.resume.disabled=!n||!["paused","error","interrupted"].includes(t.status);const d=Number(t.failed||0)+Number(t.broken||0)+Number(t.timeout||0),u=["running","queued"].includes(t.status);a.retryFailed.disabled=d<=0||u,a.exportSuccess.disabled=Number(t.success||0)<=0,a.metrics.total.textContent=t.total||0,a.metrics.success.textContent=t.success||0,a.metrics.successRate.textContent=D(t.success,t.completed),a.metrics.successLabel.textContent="当前保留成功",a.metrics.failed.textContent=t.failed||0,a.metrics.failedRate.textContent=D(t.failed,t.completed),a.metrics.broken.textContent=t.broken||0,a.metrics.brokenRate.textContent=D(t.broken,t.completed);const c=t.status==="finished";a.metrics.failedLabel.textContent=c?"最终失败":"阶段失败",a.metrics.brokenLabel.textContent=c?"最终损坏":"阶段损坏",a.metrics.failedCard.title=c?"全部下载渠道均未取得可用 PDF":"当前渠道暂时失败；系统会在本阶段结束后继续尝试其他全部下载渠道",a.metrics.brokenCard.title=c?"全部渠道结束后，取得的文件仍未通过 PDF 统一校验":"当前渠道取得的文件未通过 PDF 校验；系统会继续尝试其他全部下载渠道",a.metrics.active.textContent=s,a.progressLabel.textContent=`${t.completed||0} / ${t.total||0}`,a.progressFill.style.width=`${i}%`,Tt(),Ot(),x(),T()}function x(){const t=e.currentJob,s=e.exportStatus;if(a.exportSuccess.disabled=!t||Number(t.success||0)<=0||s?.status==="running",a.exportDownload.classList.add("disabled"),a.exportDownload.removeAttribute("href"),!t){a.exportStatus.textContent="未导出";return}if(!s||s.status==="idle"){a.exportStatus.textContent="未导出";return}if(s.status==="running"){a.exportStatus.textContent=`打包中 ${s.completed||0}/${s.total||0}`;return}if(s.status==="ready"){a.exportStatus.textContent=`已生成 ${s.included||0} 个 · ${G(s.size||0)}`,s.download_url&&(a.exportDownload.href=s.download_url,a.exportDownload.classList.remove("disabled"));return}if(s.status==="error"){a.exportStatus.textContent=s.message||"导出失败";return}a.exportStatus.textContent=s.message||s.status}function Tt(){const t=(e.currentJob?.phases||[]).filter(i=>i.phase_key==="validation");if(Number(e.currentJob?.completed||0)<Number(e.currentJob?.total||0)&&t.every(i=>i.status!=="running")){a.phases.innerHTML='<div class="phase-empty">当前仍有论文等待下载或正在下载；PDF 统一校验尚未开始，旧轮次校验结果已失效</div>';return}if(!t.length){a.phases.innerHTML='<div class="phase-empty">PDF 校验将在所有下载来源处理完成后开始</div>';return}a.phases.innerHTML=t.map(i=>{const r=i.total||0,n=i.completed||0,d=r?Math.round(n/r*100):0;return`
        <div class="phase ${i.status}">
          <div class="phase-head">
            <strong>${o(i.label)}</strong>
            <span>${y[i.status]||i.status} · 第 ${i.run_id||0} 轮</span>
          </div>
          <div class="phase-line">
            <span>${n} / ${r}</span>
            <i><b style="width:${d}%"></b></i>
            <em>${d}%</em>
          </div>
          <div class="phase-counts">
            <span>通过 ${i.success||0}</span>
            <span>失败 ${i.failed||0}</span>
            <span>损坏 ${i.broken||0}</span>
          </div>
        </div>`}).join("")}function Ot(){const t=e.currentJob?.download_source_counts||{},s=Number(e.currentJob?.success||0),i=["Sci-Hub","OpenAlex","PMC","Europe PMC","Crossref","Semantic Scholar","DOAJ","DOI official page","publisher address"],r=Object.keys(t).filter(d=>!i.includes(d)),n=[...i,...r];a.downloadSourceSummary.innerHTML=`
    <strong class="download-source-title">下载来源成功统计</strong>
    <div class="download-source-cards">
      ${n.map(d=>`
        <div class="download-source-card">
          <span>${o(d)}</span>
          <div class="download-source-value">
            <b>${Number(t[d]||0).toLocaleString()}</b>
            <em>${D(Number(t[d]||0),s)}</em>
          </div>
        </div>`).join("")}
    </div>`}function T(){const t=e.currentJob;if(!t){a.body.innerHTML="";return}const s=(t.items||[]).filter(i=>{const r=e.status==="all"||i.status===e.status,n=!e.query||i.doi.toLowerCase().includes(e.query);return r&&n});a.body.innerHTML=s.slice(0,1e3).map(i=>{const r=i.status==="success"?`/api/pdfs/${b(t.id)}/${i.id}`:"",n=t.status!=="finished"&&["failed","broken","timeout"].includes(i.status)?`阶段${y[i.status]||i.status}`:y[i.status]||i.status;return`
        <tr>
          <td class="doi">${o(i.doi)}</td>
          <td><span class="badge ${o(i.status)}">${o(n)}</span></td>
          <td class="download-source">${o(i.download_source||"-")}</td>
          <td class="message">${i.error||i.identity_reason?`<button type="button" class="detail-button" data-id="${i.id}">详情</button>`:"-"}</td>
          <td>${r?`<button type="button" class="link-button" data-pdf="${r}">预览</button>`:""}</td>
        </tr>`}).join(""),a.body.querySelectorAll("[data-pdf]").forEach(i=>{i.addEventListener("click",()=>Mt(i.dataset.pdf))}),a.body.querySelectorAll("[data-id]").forEach(i=>{i.addEventListener("click",()=>{const r=(e.currentJob?.items||[]).find(n=>String(n.id)===i.dataset.id);r&&Bt(r)})})}function Mt(t){e.selectedPdf=t,a.pdfFrame.src=t,a.openPdf.href=t,a.openPdf.classList.remove("disabled"),a.previewEmpty.classList.add("hidden")}function Bt(t){a.detailDoi.textContent=t.doi;const s=e.currentJob?.attempts?.[String(t.id)]||{},i=[];t.error&&i.push(`最终状态原因:
${t.error}`),t.canonical_title&&i.push(`DOI官方标题：${t.canonical_title}
标题相似度：${It(t.title_similarity)}`),t.identity_reason&&i.push(`PDF身份校验：${t.identity_status||"-"}
${t.identity_reason}`),Object.values(s).forEach(r=>{i.push(`[${Vt(r.channel)}] 第 ${r.attempt_no} 次 · ${y[r.status]||r.status}
${r.error||"无错误信息"}`)}),a.detailMessage.textContent=i.join(`

`)||"没有错误信息",a.modal.classList.remove("hidden")}function Z(){a.modal.classList.add("hidden")}function Rt(t){return a.duplicateMessage.textContent=`检测到这个文件以前已经上传过 ${t.previous_count||1} 次。本次将记录为第 ${t.upload_count||2} 次上传，确认后才会开始新的下载任务。`,a.duplicateMatches.innerHTML=(t.matches||[]).map(s=>`
        <div class="duplicate-match">
          <strong>${o(s.filename||s.id)}</strong>
          <span>${C(s)} · ${y[s.status]||s.status} · ${s.completed||0}/${s.total||0} · ${O(s.created_at)}</span>
        </div>`).join(""),a.duplicateMatches.innerHTML||(a.duplicateMatches.innerHTML='<div class="duplicate-match"><span>没有找到可展示的历史任务，但文件指纹已存在。</span></div>'),a.duplicateModal.classList.remove("hidden"),new Promise(s=>{e.duplicateResolver=s})}function A(t){if(a.duplicateModal.classList.contains("hidden"))return;a.duplicateModal.classList.add("hidden");const s=e.duplicateResolver;e.duplicateResolver=null,s&&s(!!t)}function Jt(t){return(e.currentJob?.items||[]).filter(s=>s.status===t).length}function g(){E(),e.pollTimer=window.setInterval(w,2500)}function E(){e.pollTimer&&window.clearInterval(e.pollTimer),e.pollTimer=null}function o(t){return String(t??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#039;")}function O(t){return t?new Date(t*1e3).toLocaleString():"-"}function D(t,s){return s?`${(Number(t||0)/Number(s)*100).toFixed(1)}%`:"0%"}function G(t){const s=Number(t||0);return s>=1024*1024*1024?`${(s/1024/1024/1024).toFixed(2)} GB`:s>=1024*1024?`${(s/1024/1024).toFixed(1)} MB`:s>=1024?`${(s/1024).toFixed(1)} KB`:`${s} B`}function C(t){const s=N[t.knowledge_base]||"未分类知识库",i=at[t.source]||"未知来源",r=st[t.language]||"未分类语言";return`${s}/${i}/${r}`}function X(t){return!!(Number(t?.duplicate_upload||0)||Number(t?.upload_count||1)>1)}function b(t){return encodeURIComponent(t||"")}function Vt(t){return{scihub:"渠道 1 Sci-Hub",validation:"PDF 校验",openalex:"渠道 2 OpenAlex/OA",library:"渠道 3 图书馆/出版社"}[t]||t}ot();L();z();Promise.all([w(),U(),mt()]).then(()=>{e.currentJob&&!["finished","error","review_required"].includes(e.currentJob.status)&&g()});Pt();
