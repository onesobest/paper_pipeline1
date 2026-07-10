import "./styles.css";

const state = {
  jobs: [],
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
      <form id="upload-form" class="upload">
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
      <div class="side-head">
        <span>任务</span>
        <button id="refresh-jobs" type="button" class="icon-button" title="刷新">↻</button>
      </div>
      <div id="jobs-list" class="jobs-list"></div>
    </aside>

    <section class="main-panel">
      <header class="job-header">
        <div class="title-block">
          <h2 id="job-title">未选择任务</h2>
          <div id="job-meta" class="subtle">-</div>
          <div id="job-save-path" class="save-path">保存路径：-</div>
        </div>
        <div class="actions">
          <button id="resume-job" type="button" class="secondary" disabled>继续下载</button>
          <button id="retry-scihub" type="button" class="secondary" disabled>重试渠道 1</button>
          <button id="retry-openalex" type="button" class="secondary" disabled>重试渠道 2</button>
          <button id="retry-library" type="button" class="secondary" disabled>重试渠道 3</button>
          <button id="export-success" type="button" class="secondary" disabled>导出成功PDF</button>
          <a id="export-download" class="secondary disabled" href="#" download>下载ZIP</a>
          <span id="export-status" class="export-status">未导出</span>
        </div>
      </header>

      <section class="metrics">
        <div class="metric"><b id="metric-total">0</b><span>总数</span></div>
        <div class="metric ok"><div class="metric-value"><b id="metric-success">0</b><em id="metric-success-rate">0%</em></div><span>成功</span></div>
        <div class="metric danger"><div class="metric-value"><b id="metric-failed">0</b><em id="metric-failed-rate">0%</em></div><span>失败</span></div>
        <div class="metric warn"><div class="metric-value"><b id="metric-broken">0</b><em id="metric-broken-rate">0%</em></div><span>损坏</span></div>
        <div class="metric"><b id="metric-active">0</b><span>下载中</span></div>
      </section>

      <div class="progress-line">
        <span id="progress-label">0 / 0</span>
        <div class="progress-track"><div id="progress-fill"></div></div>
      </div>

      <section id="phase-strip" class="phase-strip"></section>

      <section class="work-area">
        <div class="table-panel">
          <div class="toolbar">
            <div id="status-tabs" class="tabs"></div>
            <input id="search-input" type="search" placeholder="搜索 DOI" />
          </div>
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>DOI</th>
                  <th>状态</th>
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
  form: document.querySelector("#upload-form"),
  dropzone: document.querySelector("#upload-dropzone"),
  file: document.querySelector("#file-input"),
  selectedFileName: document.querySelector("#selected-file-name"),
  selectedUploadCard: document.querySelector("#selected-upload-card"),
  uploadSubmit: document.querySelector("#upload-submit"),
  clearUpload: document.querySelector("#clear-upload"),
  jobsList: document.querySelector("#jobs-list"),
  refresh: document.querySelector("#refresh-jobs"),
  resume: document.querySelector("#resume-job"),
  retryScihub: document.querySelector("#retry-scihub"),
  retryOpenalex: document.querySelector("#retry-openalex"),
  retryLibrary: document.querySelector("#retry-library"),
  exportSuccess: document.querySelector("#export-success"),
  exportDownload: document.querySelector("#export-download"),
  exportStatus: document.querySelector("#export-status"),
  phases: document.querySelector("#phase-strip"),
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
  metrics: {
    total: document.querySelector("#metric-total"),
    success: document.querySelector("#metric-success"),
    successRate: document.querySelector("#metric-success-rate"),
    failed: document.querySelector("#metric-failed"),
    failedRate: document.querySelector("#metric-failed-rate"),
    broken: document.querySelector("#metric-broken"),
    brokenRate: document.querySelector("#metric-broken-rate"),
    active: document.querySelector("#metric-active"),
  },
};

el.form.addEventListener("submit", uploadFile);
el.file.addEventListener("change", inspectSelectedFile);
el.clearUpload.addEventListener("click", clearSelectedUpload);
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
el.resume.addEventListener("click", resumeJob);
el.retryScihub.addEventListener("click", () => retryChannel("scihub"));
el.retryOpenalex.addEventListener("click", () => retryChannel("openalex"));
el.retryLibrary.addEventListener("click", () => retryChannel("library"));
el.exportSuccess.addEventListener("click", startSuccessExport);
el.closeDetail.addEventListener("click", closeDetail);
el.closeDuplicate.addEventListener("click", () => closeDuplicateConfirm(false));
el.cancelDuplicate.addEventListener("click", () => closeDuplicateConfirm(false));
el.confirmDuplicate.addEventListener("click", () => closeDuplicateConfirm(true));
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

async function retryChannel(channel) {
  if (!state.currentJobId) return;
  const buttonByChannel = {
    scihub: el.retryScihub,
    openalex: el.retryOpenalex,
    library: el.retryLibrary,
  };
  const button = buttonByChannel[channel];
  button.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${jobPath(state.currentJobId)}/retry/${channel}`, { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "重试失败");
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

async function refreshAll() {
  await loadJobs();
  if (state.currentJobId) await loadJob(state.currentJobId);
}

async function loadJobs() {
  try {
    const response = await fetch("/api/jobs");
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "加载失败");
    state.jobs = payload.jobs || [];
    if (!state.currentJobId && state.jobs.length) state.currentJobId = state.jobs[0].id;
    el.serverState.textContent = "在线";
    renderJobs();
  } catch {
    el.serverState.textContent = "离线";
  }
}

async function loadJob(jobId) {
  const response = await fetch(`/api/jobs/${jobPath(jobId)}`);
  if (!response.ok) return;
  state.currentJob = await response.json();
  state.currentJobId = jobId;
  renderJobs();
  renderJob();
  await loadExportStatus(jobId);
  if (["finished", "error"].includes(state.currentJob.status)) stopPolling();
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
  el.resume.disabled = job.total <= 0 || job.completed >= job.total;
  const retryable = Number(job.failed || 0) + Number(job.broken || 0);
  const isBusy = ["running", "queued"].includes(job.status);
  el.retryScihub.disabled = retryable <= 0 || isBusy;
  el.retryOpenalex.disabled = retryable <= 0 || isBusy;
  el.retryLibrary.disabled = retryable <= 0 || isBusy;
  el.exportSuccess.disabled = Number(job.success || 0) <= 0;
  el.metrics.total.textContent = job.total || 0;
  el.metrics.success.textContent = job.success || 0;
  el.metrics.successRate.textContent = formatRate(job.success, job.completed);
  el.metrics.failed.textContent = job.failed || 0;
  el.metrics.failedRate.textContent = formatRate(job.failed, job.completed);
  el.metrics.broken.textContent = job.broken || 0;
  el.metrics.brokenRate.textContent = formatRate(job.broken, job.completed);
  el.metrics.active.textContent = active;
  el.progressLabel.textContent = `${job.completed || 0} / ${job.total || 0}`;
  el.progressFill.style.width = `${pct}%`;
  renderPhases();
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
  const phases = state.currentJob?.phases || [];
  if (!phases.length) {
    el.phases.innerHTML = `<div class="phase-empty">暂无阶段记录</div>`;
    return;
  }
  el.phases.innerHTML = phases
    .map((phase) => {
      const pct = phase.total ? Math.round((phase.completed / phase.total) * 100) : 0;
      return `
        <div class="phase ${phase.status}">
          <div class="phase-head">
            <strong>${escapeHtml(phase.label)}</strong>
            <span>${statusLabels[phase.status] || phase.status} · 第 ${phase.run_id || 0} 轮</span>
          </div>
          <div class="phase-line">
            <span>${phase.completed || 0} / ${phase.total || 0}</span>
            <i><b style="width:${pct}%"></b></i>
            <em>${pct}%</em>
          </div>
          <div class="phase-counts">
            <span>成功 ${phase.success || 0}</span>
            <span>失败 ${phase.failed || 0}</span>
            <span>损坏 ${phase.broken || 0}</span>
          </div>
        </div>`;
    })
    .join("");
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
      return `
        <tr>
          <td class="doi">${escapeHtml(item.doi)}</td>
          <td><span class="badge ${escapeHtml(item.status)}">${statusLabels[item.status] || item.status}</span></td>
          <td class="message">${item.error ? `<button type="button" class="detail-button" data-id="${item.id}">详情</button>` : "-"}</td>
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
refreshAll().then(startPolling);
