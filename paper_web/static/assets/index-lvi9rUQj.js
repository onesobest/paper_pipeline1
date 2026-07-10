(function(){const t=document.createElement("link").relList;if(t&&t.supports&&t.supports("modulepreload"))return;for(const n of document.querySelectorAll('link[rel="modulepreload"]'))o(n);new MutationObserver(n=>{for(const c of n)if(c.type==="childList")for(const p of c.addedNodes)p.tagName==="LINK"&&p.rel==="modulepreload"&&o(p)}).observe(document,{childList:!0,subtree:!0});function r(n){const c={};return n.integrity&&(c.integrity=n.integrity),n.referrerPolicy&&(c.referrerPolicy=n.referrerPolicy),n.crossOrigin==="use-credentials"?c.credentials="include":n.crossOrigin==="anonymous"?c.credentials="omit":c.credentials="same-origin",c}function o(n){if(n.ep)return;n.ep=!0;const c=r(n);fetch(n.href,c)}})();const a={jobs:[],currentJobId:null,currentJob:null,query:"",status:"all",pollTimer:null,selectedPdf:"",exportStatus:null,duplicateResolver:null,selectedUploadCheck:null,uploadCheckToken:0},d={queued:"排队",running:"运行",downloading:"下载中",finished:"完成",success:"成功",failed:"失败",broken:"损坏",timeout:"超时",skipped:"跳过",interrupted:"中断",error:"异常"},j=["all","queued","downloading","success","failed","broken","timeout"],P={vaccine_vector:"疫苗载体",antigen_antibody_detection:"抗原抗体检测"},_={cnki:"CNKI",wos:"WOS",unknown:"未知来源"},I={zh:"中文",en:"英文"};document.querySelector("#app").innerHTML=`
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
`;const s={serverState:document.querySelector("#server-state"),form:document.querySelector("#upload-form"),dropzone:document.querySelector("#upload-dropzone"),file:document.querySelector("#file-input"),selectedFileName:document.querySelector("#selected-file-name"),selectedUploadCard:document.querySelector("#selected-upload-card"),uploadSubmit:document.querySelector("#upload-submit"),clearUpload:document.querySelector("#clear-upload"),jobsList:document.querySelector("#jobs-list"),refresh:document.querySelector("#refresh-jobs"),resume:document.querySelector("#resume-job"),retryScihub:document.querySelector("#retry-scihub"),retryOpenalex:document.querySelector("#retry-openalex"),retryLibrary:document.querySelector("#retry-library"),exportSuccess:document.querySelector("#export-success"),exportDownload:document.querySelector("#export-download"),exportStatus:document.querySelector("#export-status"),phases:document.querySelector("#phase-strip"),title:document.querySelector("#job-title"),meta:document.querySelector("#job-meta"),savePath:document.querySelector("#job-save-path"),search:document.querySelector("#search-input"),tabs:document.querySelector("#status-tabs"),body:document.querySelector("#items-body"),progressLabel:document.querySelector("#progress-label"),progressFill:document.querySelector("#progress-fill"),pdfFrame:document.querySelector("#pdf-frame"),openPdf:document.querySelector("#open-pdf"),previewEmpty:document.querySelector("#preview-empty"),modal:document.querySelector("#detail-modal"),closeDetail:document.querySelector("#close-detail"),detailDoi:document.querySelector("#detail-doi"),detailMessage:document.querySelector("#detail-message"),duplicateModal:document.querySelector("#duplicate-modal"),closeDuplicate:document.querySelector("#close-duplicate"),cancelDuplicate:document.querySelector("#cancel-duplicate"),confirmDuplicate:document.querySelector("#confirm-duplicate"),duplicateMessage:document.querySelector("#duplicate-message"),duplicateMatches:document.querySelector("#duplicate-matches"),metrics:{total:document.querySelector("#metric-total"),success:document.querySelector("#metric-success"),successRate:document.querySelector("#metric-success-rate"),failed:document.querySelector("#metric-failed"),failedRate:document.querySelector("#metric-failed-rate"),broken:document.querySelector("#metric-broken"),brokenRate:document.querySelector("#metric-broken-rate"),active:document.querySelector("#metric-active")}};s.form.addEventListener("submit",F);s.file.addEventListener("change",w);s.clearUpload.addEventListener("click",L);s.dropzone.addEventListener("click",e=>{e.target!==s.file&&s.file.click()});s.dropzone.addEventListener("keydown",e=>{(e.key==="Enter"||e.key===" ")&&(e.preventDefault(),s.file.click())});["dragenter","dragover"].forEach(e=>{s.dropzone.addEventListener(e,t=>{t.preventDefault(),s.dropzone.classList.add("drag-over")})});["dragleave","drop"].forEach(e=>{s.dropzone.addEventListener(e,t=>{t.preventDefault(),s.dropzone.classList.remove("drag-over")})});s.dropzone.addEventListener("drop",e=>{const t=Array.from(e.dataTransfer?.files||[]).find(N);if(!t){alert("请选择 .csv 或 .xlsx 文件");return}const r=new DataTransfer;r.items.add(t),s.file.files=r.files,w()});s.refresh.addEventListener("click",f);s.resume.addEventListener("click",z);s.retryScihub.addEventListener("click",()=>S("scihub"));s.retryOpenalex.addEventListener("click",()=>S("openalex"));s.retryLibrary.addEventListener("click",()=>S("library"));s.exportSuccess.addEventListener("click",A);s.closeDetail.addEventListener("click",C);s.closeDuplicate.addEventListener("click",()=>v(!1));s.cancelDuplicate.addEventListener("click",()=>v(!1));s.confirmDuplicate.addEventListener("click",()=>v(!0));s.modal.addEventListener("click",e=>{e.target===s.modal&&C()});s.duplicateModal.addEventListener("click",e=>{e.target===s.duplicateModal&&v(!1)});s.search.addEventListener("input",()=>{a.query=s.search.value.trim().toLowerCase(),g()});function U(){s.tabs.innerHTML=j.map(e=>`<button type="button" data-status="${e}">${e==="all"?"全部":d[e]}</button>`).join(""),s.tabs.querySelectorAll("button").forEach(e=>{e.addEventListener("click",()=>{a.status=e.dataset.status,$(),g()})}),$()}function $(){s.tabs.querySelectorAll("button").forEach(e=>{e.classList.toggle("active",e.dataset.status===a.status)})}function N(e){return/\.(csv|xlsx)$/i.test(e?.name||"")}function m(e=a.selectedUploadCheck){const t=s.file.files[0];if(s.selectedFileName.textContent=t?t.name:"支持 CSV / XLSX，也可点击选择",s.clearUpload.disabled=!t,!t){s.selectedUploadCard.className="selected-upload-card hidden",s.selectedUploadCard.innerHTML="";return}const r=!!e?.duplicate_upload,o=e?.checking?"检查中":`已上传 ${Number(e?.previous_count||0)} 次`,n=e?.total?` · ${Number(e.total).toLocaleString()} DOI`:"",c=T(t.size),p=r?'<em class="duplicate-badge">重复</em>':"",M=e?.error?`<span class="selected-file-error">${i(e.error)}</span>`:"";s.selectedUploadCard.className=`selected-upload-card ${r?"duplicate":""}`,s.selectedUploadCard.innerHTML=`
    <div class="selected-file-row">
      <strong>${i(t.name)}</strong>
      <span>${o}${n}</span>
      ${p}
      <small>${c}</small>
    </div>
    ${M}
  `}async function w(){const e=s.file.files[0];a.selectedUploadCheck=null;const t=++a.uploadCheckToken;if(m({checking:!!e}),!!e)try{const r=await k(e);if(t!==a.uploadCheckToken)return;a.selectedUploadCheck=r,m(r)}catch(r){if(t!==a.uploadCheckToken)return;a.selectedUploadCheck={error:r.message,previous_count:0,duplicate_upload:!1},m(a.selectedUploadCheck)}}function L(){a.uploadCheckToken+=1,a.selectedUploadCheck=null,s.file.value="",m()}async function F(e){e.preventDefault();const t=s.file.files[0];if(!t)return;const r=s.uploadSubmit;r.disabled=!0,r.textContent="检查重复中";try{const o=a.selectedUploadCheck&&!a.selectedUploadCheck.error?a.selectedUploadCheck:await k(t);if(o.duplicate_upload&&!await G(o))return;r.textContent="上传中";const n=await O(t);a.currentJobId=n.job_id,L(),await f(),l()}catch(o){alert(o.message)}finally{r.disabled=!1,r.textContent="上传"}}async function k(e){const t=new FormData;t.append("file",e);const r=await fetch("/api/uploads/check",{method:"POST",body:t}),o=await r.json();if(!r.ok)throw new Error(o.error||"重复检查失败");return o}async function O(e){const t=new FormData;t.append("file",e);const r=await fetch("/api/jobs",{method:"POST",body:t}),o=await r.json();if(!r.ok)throw new Error(o.error||"上传失败");return o}async function S(e){if(!a.currentJobId)return;const r={scihub:s.retryScihub,openalex:s.retryOpenalex,library:s.retryLibrary}[e];r.disabled=!0;try{const o=await fetch(`/api/jobs/${u(a.currentJobId)}/retry/${e}`,{method:"POST"}),n=await o.json();if(!o.ok)throw new Error(n.error||"重试失败");await y(a.currentJobId),l()}catch(o){alert(o.message)}finally{r.disabled=!1}}async function z(){if(a.currentJobId){s.resume.disabled=!0;try{const e=await fetch(`/api/jobs/${u(a.currentJobId)}/resume`,{method:"POST"}),t=await e.json();if(!e.ok)throw new Error(t.error||"继续下载失败");await y(a.currentJobId),l()}catch(e){alert(e.message)}finally{s.resume.disabled=!1}}}async function A(){if(a.currentJobId){s.exportSuccess.disabled=!0;try{const e=await fetch(`/api/jobs/${u(a.currentJobId)}/export/success`,{method:"POST"}),t=await e.json();if(!e.ok)throw new Error(t.error||"导出失败");a.exportStatus=t,b(),l()}catch(e){alert(e.message)}finally{b()}}}async function f(){await H(),a.currentJobId&&await y(a.currentJobId)}async function H(){try{const e=await fetch("/api/jobs"),t=await e.json();if(!e.ok)throw new Error(t.error||"加载失败");a.jobs=t.jobs||[],!a.currentJobId&&a.jobs.length&&(a.currentJobId=a.jobs[0].id),s.serverState.textContent="在线",q()}catch{s.serverState.textContent="离线"}}async function y(e){const t=await fetch(`/api/jobs/${u(e)}`);t.ok&&(a.currentJob=await t.json(),a.currentJobId=e,q(),R(),await B(e),["finished","error"].includes(a.currentJob.status)&&E(),a.exportStatus?.status==="running"&&l())}async function B(e){try{const t=await fetch(`/api/jobs/${u(e)}/export/success`);if(!t.ok)return;a.exportStatus=await t.json(),b()}catch{a.exportStatus=null,b()}}function q(){if(!a.jobs.length){s.jobsList.innerHTML='<div class="empty-list">没有任务</div>';return}s.jobsList.innerHTML=a.jobs.map(e=>{const t=e.total?Math.round(e.completed/e.total*100):0,r=J(e),o=r?`<em class="duplicate-badge">重复 · 第 ${Number(e.upload_count||1)} 次</em>`:"";return`
        <button type="button" class="job-card ${e.id===a.currentJobId?"active":""} ${r?"duplicate":""}" data-id="${e.id}">
          <strong><span>${i(e.filename)}</span>${o}</strong>
          <span>${x(e)} · ${d[e.status]||e.status} · ${e.completed}/${e.total} · ${t}%</span>
          <span class="upload-count">上传次数：${Number(e.upload_count||1)}</span>
          <i style="width:${t}%"></i>
        </button>`}).join(""),s.jobsList.querySelectorAll(".job-card").forEach(e=>{e.addEventListener("click",()=>y(e.dataset.id))})}function R(){const e=a.currentJob;if(!e)return;const t=Q("downloading"),r=e.total?Math.round(e.completed/e.total*100):0;s.title.textContent=e.filename;const o=J(e)?` · 重复上传 · 第 ${Number(e.upload_count||1)} 次`:` · 上传次数 ${Number(e.upload_count||1)}`;s.meta.textContent=`${x(e)} · ${d[e.status]||e.status}${o} · ${e.message||"等待调度"} · ${D(e.created_at)}`,s.savePath.textContent=`保存路径：${e.pdf_output_path||"-"}`,s.savePath.title=e.pdf_output_path||"",s.resume.disabled=e.total<=0||e.completed>=e.total;const n=Number(e.failed||0)+Number(e.broken||0),c=["running","queued"].includes(e.status);s.retryScihub.disabled=n<=0||c,s.retryOpenalex.disabled=n<=0||c,s.retryLibrary.disabled=n<=0||c,s.exportSuccess.disabled=Number(e.success||0)<=0,s.metrics.total.textContent=e.total||0,s.metrics.success.textContent=e.success||0,s.metrics.successRate.textContent=h(e.success,e.completed),s.metrics.failed.textContent=e.failed||0,s.metrics.failedRate.textContent=h(e.failed,e.completed),s.metrics.broken.textContent=e.broken||0,s.metrics.brokenRate.textContent=h(e.broken,e.completed),s.metrics.active.textContent=t,s.progressLabel.textContent=`${e.completed||0} / ${e.total||0}`,s.progressFill.style.width=`${r}%`,X(),b(),g()}function b(){const e=a.currentJob,t=a.exportStatus;if(s.exportSuccess.disabled=!e||Number(e.success||0)<=0||t?.status==="running",s.exportDownload.classList.add("disabled"),s.exportDownload.removeAttribute("href"),!e){s.exportStatus.textContent="未导出";return}if(!t||t.status==="idle"){s.exportStatus.textContent="未导出";return}if(t.status==="running"){s.exportStatus.textContent=`打包中 ${t.completed||0}/${t.total||0}`;return}if(t.status==="ready"){s.exportStatus.textContent=`已生成 ${t.included||0} 个 · ${T(t.size||0)}`,t.download_url&&(s.exportDownload.href=t.download_url,s.exportDownload.classList.remove("disabled"));return}if(t.status==="error"){s.exportStatus.textContent=t.message||"导出失败";return}s.exportStatus.textContent=t.message||t.status}function X(){const e=a.currentJob?.phases||[];if(!e.length){s.phases.innerHTML='<div class="phase-empty">暂无阶段记录</div>';return}s.phases.innerHTML=e.map(t=>{const r=t.total?Math.round(t.completed/t.total*100):0;return`
        <div class="phase ${t.status}">
          <div class="phase-head">
            <strong>${i(t.label)}</strong>
            <span>${d[t.status]||t.status} · 第 ${t.run_id||0} 轮</span>
          </div>
          <div class="phase-line">
            <span>${t.completed||0} / ${t.total||0}</span>
            <i><b style="width:${r}%"></b></i>
            <em>${r}%</em>
          </div>
          <div class="phase-counts">
            <span>成功 ${t.success||0}</span>
            <span>失败 ${t.failed||0}</span>
            <span>损坏 ${t.broken||0}</span>
          </div>
        </div>`}).join("")}function g(){const e=a.currentJob;if(!e){s.body.innerHTML="";return}const t=(e.items||[]).filter(r=>{const o=a.status==="all"||r.status===a.status,n=!a.query||r.doi.toLowerCase().includes(a.query);return o&&n});s.body.innerHTML=t.slice(0,1e3).map(r=>{const o=r.status==="success"?`/api/pdfs/${u(e.id)}/${r.id}`:"";return`
        <tr>
          <td class="doi">${i(r.doi)}</td>
          <td><span class="badge ${i(r.status)}">${d[r.status]||r.status}</span></td>
          <td class="message">${r.error?`<button type="button" class="detail-button" data-id="${r.id}">详情</button>`:"-"}</td>
          <td>${o?`<button type="button" class="link-button" data-pdf="${o}">预览</button>`:""}</td>
        </tr>`}).join(""),s.body.querySelectorAll("[data-pdf]").forEach(r=>{r.addEventListener("click",()=>K(r.dataset.pdf))}),s.body.querySelectorAll("[data-id]").forEach(r=>{r.addEventListener("click",()=>{const o=(a.currentJob?.items||[]).find(n=>String(n.id)===r.dataset.id);o&&V(o)})})}function K(e){a.selectedPdf=e,s.pdfFrame.src=e,s.openPdf.href=e,s.openPdf.classList.remove("disabled"),s.previewEmpty.classList.add("hidden")}function V(e){s.detailDoi.textContent=e.doi;const t=a.currentJob?.attempts?.[String(e.id)]||{},r=[];e.error&&r.push(`最终状态原因:
${e.error}`),Object.values(t).forEach(o=>{r.push(`[${W(o.channel)}] 第 ${o.attempt_no} 次 · ${d[o.status]||o.status}
${o.error||"无错误信息"}`)}),s.detailMessage.textContent=r.join(`

`)||"没有错误信息",s.modal.classList.remove("hidden")}function C(){s.modal.classList.add("hidden")}function G(e){return s.duplicateMessage.textContent=`检测到这个文件以前已经上传过 ${e.previous_count||1} 次。本次将记录为第 ${e.upload_count||2} 次上传，确认后才会开始新的下载任务。`,s.duplicateMatches.innerHTML=(e.matches||[]).map(t=>`
        <div class="duplicate-match">
          <strong>${i(t.filename||t.id)}</strong>
          <span>${x(t)} · ${d[t.status]||t.status} · ${t.completed||0}/${t.total||0} · ${D(t.created_at)}</span>
        </div>`).join(""),s.duplicateMatches.innerHTML||(s.duplicateMatches.innerHTML='<div class="duplicate-match"><span>没有找到可展示的历史任务，但文件指纹已存在。</span></div>'),s.duplicateModal.classList.remove("hidden"),new Promise(t=>{a.duplicateResolver=t})}function v(e){if(s.duplicateModal.classList.contains("hidden"))return;s.duplicateModal.classList.add("hidden");const t=a.duplicateResolver;a.duplicateResolver=null,t&&t(!!e)}function Q(e){return(a.currentJob?.items||[]).filter(t=>t.status===e).length}function l(){E(),a.pollTimer=window.setInterval(f,2500)}function E(){a.pollTimer&&window.clearInterval(a.pollTimer),a.pollTimer=null}function i(e){return String(e??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#039;")}function D(e){return e?new Date(e*1e3).toLocaleString():"-"}function h(e,t){return t?`${(Number(e||0)/Number(t)*100).toFixed(1)}%`:"0%"}function T(e){const t=Number(e||0);return t>=1024*1024*1024?`${(t/1024/1024/1024).toFixed(2)} GB`:t>=1024*1024?`${(t/1024/1024).toFixed(1)} MB`:t>=1024?`${(t/1024).toFixed(1)} KB`:`${t} B`}function x(e){const t=P[e.knowledge_base]||"未分类知识库",r=_[e.source]||"未知来源",o=I[e.language]||"未分类语言";return`${t}/${r}/${o}`}function J(e){return!!(Number(e?.duplicate_upload||0)||Number(e?.upload_count||1)>1)}function u(e){return encodeURIComponent(e||"")}function W(e){return{scihub:"渠道 1 Sci-Hub",validation:"PDF 校验",openalex:"渠道 2 OpenAlex/OA",library:"渠道 3 图书馆/出版社"}[e]||e}U();m();f().then(l);
