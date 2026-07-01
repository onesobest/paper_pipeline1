(function(){const t=document.createElement("link").relList;if(t&&t.supports&&t.supports("modulepreload"))return;for(const n of document.querySelectorAll('link[rel="modulepreload"]'))a(n);new MutationObserver(n=>{for(const i of n)if(i.type==="childList")for(const m of i.addedNodes)m.tagName==="LINK"&&m.rel==="modulepreload"&&a(m)}).observe(document,{childList:!0,subtree:!0});function o(n){const i={};return n.integrity&&(i.integrity=n.integrity),n.referrerPolicy&&(i.referrerPolicy=n.referrerPolicy),n.crossOrigin==="use-credentials"?i.credentials="include":n.crossOrigin==="anonymous"?i.credentials="omit":i.credentials="same-origin",i}function a(n){if(n.ep)return;n.ep=!0;const i=o(n);fetch(n.href,i)}})();const s={jobs:[],currentJobId:null,currentJob:null,query:"",status:"all",pollTimer:null,selectedPdf:"",exportStatus:null},c={queued:"排队",running:"运行",downloading:"下载中",finished:"完成",success:"成功",failed:"失败",broken:"损坏",timeout:"超时",skipped:"跳过",interrupted:"中断",error:"异常"},g=["all","queued","downloading","success","failed","broken","timeout"];document.querySelector("#app").innerHTML=`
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
        <input id="file-input" name="file" type="file" accept=".csv,.xlsx" />
        <button type="submit">上传</button>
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
  </main>
`;const r={serverState:document.querySelector("#server-state"),form:document.querySelector("#upload-form"),file:document.querySelector("#file-input"),jobsList:document.querySelector("#jobs-list"),refresh:document.querySelector("#refresh-jobs"),resume:document.querySelector("#resume-job"),retryScihub:document.querySelector("#retry-scihub"),retryOpenalex:document.querySelector("#retry-openalex"),retryLibrary:document.querySelector("#retry-library"),exportSuccess:document.querySelector("#export-success"),exportDownload:document.querySelector("#export-download"),exportStatus:document.querySelector("#export-status"),phases:document.querySelector("#phase-strip"),title:document.querySelector("#job-title"),meta:document.querySelector("#job-meta"),search:document.querySelector("#search-input"),tabs:document.querySelector("#status-tabs"),body:document.querySelector("#items-body"),progressLabel:document.querySelector("#progress-label"),progressFill:document.querySelector("#progress-fill"),pdfFrame:document.querySelector("#pdf-frame"),openPdf:document.querySelector("#open-pdf"),previewEmpty:document.querySelector("#preview-empty"),modal:document.querySelector("#detail-modal"),closeDetail:document.querySelector("#close-detail"),detailDoi:document.querySelector("#detail-doi"),detailMessage:document.querySelector("#detail-message"),metrics:{total:document.querySelector("#metric-total"),success:document.querySelector("#metric-success"),successRate:document.querySelector("#metric-success-rate"),failed:document.querySelector("#metric-failed"),failedRate:document.querySelector("#metric-failed-rate"),broken:document.querySelector("#metric-broken"),brokenRate:document.querySelector("#metric-broken-rate"),active:document.querySelector("#metric-active")}};r.form.addEventListener("submit",q);r.refresh.addEventListener("click",p);r.resume.addEventListener("click",L);r.retryScihub.addEventListener("click",()=>y("scihub"));r.retryOpenalex.addEventListener("click",()=>y("openalex"));r.retryLibrary.addEventListener("click",()=>y("library"));r.exportSuccess.addEventListener("click",j);r.closeDetail.addEventListener("click",x);r.modal.addEventListener("click",e=>{e.target===r.modal&&x()});r.search.addEventListener("input",()=>{s.query=r.search.value.trim().toLowerCase(),v()});function $(){r.tabs.innerHTML=g.map(e=>`<button type="button" data-status="${e}">${e==="all"?"全部":c[e]}</button>`).join(""),r.tabs.querySelectorAll("button").forEach(e=>{e.addEventListener("click",()=>{s.status=e.dataset.status,h(),v()})}),h()}function h(){r.tabs.querySelectorAll("button").forEach(e=>{e.classList.toggle("active",e.dataset.status===s.status)})}async function q(e){e.preventDefault();const t=r.file.files[0];if(!t)return;const o=new FormData;o.append("file",t);const a=r.form.querySelector("button");a.disabled=!0,a.textContent="上传中";try{const n=await fetch("/api/jobs",{method:"POST",body:o}),i=await n.json();if(!n.ok)throw new Error(i.error||"上传失败");s.currentJobId=i.job_id,r.file.value="",await p(),d()}catch(n){alert(n.message)}finally{a.disabled=!1,a.textContent="上传"}}async function y(e){if(!s.currentJobId)return;const o={scihub:r.retryScihub,openalex:r.retryOpenalex,library:r.retryLibrary}[e];o.disabled=!0;try{const a=await fetch(`/api/jobs/${s.currentJobId}/retry/${e}`,{method:"POST"}),n=await a.json();if(!a.ok)throw new Error(n.error||"重试失败");await b(s.currentJobId),d()}catch(a){alert(a.message)}finally{o.disabled=!1}}async function L(){if(s.currentJobId){r.resume.disabled=!0;try{const e=await fetch(`/api/jobs/${s.currentJobId}/resume`,{method:"POST"}),t=await e.json();if(!e.ok)throw new Error(t.error||"继续下载失败");await b(s.currentJobId),d()}catch(e){alert(e.message)}finally{r.resume.disabled=!1}}}async function j(){if(s.currentJobId){r.exportSuccess.disabled=!0;try{const e=await fetch(`/api/jobs/${s.currentJobId}/export/success`,{method:"POST"}),t=await e.json();if(!e.ok)throw new Error(t.error||"导出失败");s.exportStatus=t,l(),d()}catch(e){alert(e.message)}finally{l()}}}async function p(){await k(),s.currentJobId&&await b(s.currentJobId)}async function k(){try{const e=await fetch("/api/jobs"),t=await e.json();if(!e.ok)throw new Error(t.error||"加载失败");s.jobs=t.jobs||[],!s.currentJobId&&s.jobs.length&&(s.currentJobId=s.jobs[0].id),r.serverState.textContent="在线",S()}catch{r.serverState.textContent="离线"}}async function b(e){const t=await fetch(`/api/jobs/${e}`);t.ok&&(s.currentJob=await t.json(),s.currentJobId=e,S(),J(),await E(e),["finished","error"].includes(s.currentJob.status)&&w(),s.exportStatus?.status==="running"&&d())}async function E(e){try{const t=await fetch(`/api/jobs/${e}/export/success`);if(!t.ok)return;s.exportStatus=await t.json(),l()}catch{s.exportStatus=null,l()}}function S(){if(!s.jobs.length){r.jobsList.innerHTML='<div class="empty-list">没有任务</div>';return}r.jobsList.innerHTML=s.jobs.map(e=>{const t=e.total?Math.round(e.completed/e.total*100):0;return`
        <button type="button" class="job-card ${e.id===s.currentJobId?"active":""}" data-id="${e.id}">
          <strong>${u(e.filename)}</strong>
          <span>${c[e.status]||e.status} · ${e.completed}/${e.total} · ${t}%</span>
          <i style="width:${t}%"></i>
        </button>`}).join(""),r.jobsList.querySelectorAll(".job-card").forEach(e=>{e.addEventListener("click",()=>b(e.dataset.id))})}function J(){const e=s.currentJob;if(!e)return;const t=I("downloading"),o=e.total?Math.round(e.completed/e.total*100):0;r.title.textContent=e.filename,r.meta.textContent=`${c[e.status]||e.status} · ${e.message||"等待调度"} · ${T(e.created_at)}`,r.resume.disabled=e.total<=0||e.completed>=e.total;const a=Number(e.failed||0)+Number(e.broken||0),n=["running","queued"].includes(e.status);r.retryScihub.disabled=a<=0||n,r.retryOpenalex.disabled=a<=0||n,r.retryLibrary.disabled=a<=0||n,r.exportSuccess.disabled=Number(e.success||0)<=0,r.metrics.total.textContent=e.total||0,r.metrics.success.textContent=e.success||0,r.metrics.successRate.textContent=f(e.success,e.completed),r.metrics.failed.textContent=e.failed||0,r.metrics.failedRate.textContent=f(e.failed,e.completed),r.metrics.broken.textContent=e.broken||0,r.metrics.brokenRate.textContent=f(e.broken,e.completed),r.metrics.active.textContent=t,r.progressLabel.textContent=`${e.completed||0} / ${e.total||0}`,r.progressFill.style.width=`${o}%`,C(),l(),v()}function l(){const e=s.currentJob,t=s.exportStatus;if(r.exportSuccess.disabled=!e||Number(e.success||0)<=0||t?.status==="running",r.exportDownload.classList.add("disabled"),r.exportDownload.removeAttribute("href"),!e){r.exportStatus.textContent="未导出";return}if(!t||t.status==="idle"){r.exportStatus.textContent="未导出";return}if(t.status==="running"){r.exportStatus.textContent=`打包中 ${t.completed||0}/${t.total||0}`;return}if(t.status==="ready"){r.exportStatus.textContent=`已生成 ${t.included||0} 个 · ${O(t.size||0)}`,t.download_url&&(r.exportDownload.href=t.download_url,r.exportDownload.classList.remove("disabled"));return}if(t.status==="error"){r.exportStatus.textContent=t.message||"导出失败";return}r.exportStatus.textContent=t.message||t.status}function C(){const e=s.currentJob?.phases||[];if(!e.length){r.phases.innerHTML='<div class="phase-empty">暂无阶段记录</div>';return}r.phases.innerHTML=e.map(t=>{const o=t.total?Math.round(t.completed/t.total*100):0;return`
        <div class="phase ${t.status}">
          <div class="phase-head">
            <strong>${u(t.label)}</strong>
            <span>${c[t.status]||t.status} · 第 ${t.run_id||0} 轮</span>
          </div>
          <div class="phase-line">
            <span>${t.completed||0} / ${t.total||0}</span>
            <i><b style="width:${o}%"></b></i>
            <em>${o}%</em>
          </div>
          <div class="phase-counts">
            <span>成功 ${t.success||0}</span>
            <span>失败 ${t.failed||0}</span>
            <span>损坏 ${t.broken||0}</span>
          </div>
        </div>`}).join("")}function v(){const e=s.currentJob;if(!e){r.body.innerHTML="";return}const t=(e.items||[]).filter(o=>{const a=s.status==="all"||o.status===s.status,n=!s.query||o.doi.toLowerCase().includes(s.query);return a&&n});r.body.innerHTML=t.slice(0,1e3).map(o=>{const a=o.status==="success"?`/api/pdfs/${e.id}/${o.id}`:"";return`
        <tr>
          <td class="doi">${u(o.doi)}</td>
          <td><span class="badge ${u(o.status)}">${c[o.status]||o.status}</span></td>
          <td class="message">${o.error?`<button type="button" class="detail-button" data-id="${o.id}">详情</button>`:"-"}</td>
          <td>${a?`<button type="button" class="link-button" data-pdf="${a}">预览</button>`:""}</td>
        </tr>`}).join(""),r.body.querySelectorAll("[data-pdf]").forEach(o=>{o.addEventListener("click",()=>P(o.dataset.pdf))}),r.body.querySelectorAll("[data-id]").forEach(o=>{o.addEventListener("click",()=>{const a=(s.currentJob?.items||[]).find(n=>String(n.id)===o.dataset.id);a&&D(a)})})}function P(e){s.selectedPdf=e,r.pdfFrame.src=e,r.openPdf.href=e,r.openPdf.classList.remove("disabled"),r.previewEmpty.classList.add("hidden")}function D(e){r.detailDoi.textContent=e.doi;const t=s.currentJob?.attempts?.[String(e.id)]||{},o=[];e.error&&o.push(`最终状态原因:
${e.error}`),Object.values(t).forEach(a=>{o.push(`[${F(a.channel)}] 第 ${a.attempt_no} 次 · ${c[a.status]||a.status}
${a.error||"无错误信息"}`)}),r.detailMessage.textContent=o.join(`

`)||"没有错误信息",r.modal.classList.remove("hidden")}function x(){r.modal.classList.add("hidden")}function I(e){return(s.currentJob?.items||[]).filter(t=>t.status===e).length}function d(){w(),s.pollTimer=window.setInterval(p,2500)}function w(){s.pollTimer&&window.clearInterval(s.pollTimer),s.pollTimer=null}function u(e){return String(e??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#039;")}function T(e){return e?new Date(e*1e3).toLocaleString():"-"}function f(e,t){return t?`${(Number(e||0)/Number(t)*100).toFixed(1)}%`:"0%"}function O(e){const t=Number(e||0);return t>=1024*1024*1024?`${(t/1024/1024/1024).toFixed(2)} GB`:t>=1024*1024?`${(t/1024/1024).toFixed(1)} MB`:t>=1024?`${(t/1024).toFixed(1)} KB`:`${t} B`}function F(e){return{scihub:"渠道 1 Sci-Hub",validation:"PDF 校验",openalex:"渠道 2 OpenAlex/OA",library:"渠道 3 图书馆/出版社"}[e]||e}$();p().then(d);
