const $ = (id) => document.getElementById(id);
const state = {
  liveLeads: JSON.parse(localStorage.getItem('liveLeads') || '[]'),
  advancedLeads: JSON.parse(localStorage.getItem('advancedLeads') || '[]'),
  drafts: JSON.parse(localStorage.getItem('outreachDrafts') || '[]'),
  followups: JSON.parse(localStorage.getItem('followups') || '[]'),
  audits: JSON.parse(localStorage.getItem('audits') || '[]'),
  followupTab: localStorage.getItem('followupTab') || 'pending1',
};
const save = () => {
  localStorage.setItem('liveLeads', JSON.stringify(state.liveLeads));
  localStorage.setItem('advancedLeads', JSON.stringify(state.advancedLeads));
  localStorage.setItem('outreachDrafts', JSON.stringify(state.drafts));
  localStorage.setItem('followups', JSON.stringify(state.followups));
  localStorage.setItem('audits', JSON.stringify(state.audits));
  localStorage.setItem('followupTab', state.followupTab);
};
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#039;' }[c]));
const toast = (message, error = false) => { const el = $('toast'); el.textContent = message; el.hidden = false; el.style.borderColor = error ? 'var(--danger)' : 'var(--accent)'; setTimeout(() => { el.hidden = true; }, 4200); };
const setMessage = (id, message, type = '') => { const el = $(id); el.textContent = message; el.className = `message ${type}`; el.hidden = !message; };
async function api(path, options = {}) {
  const response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
  return body;
}
function leadColumns(rows) {
  const preferred = ['Business Name','Website','Contact Email','Phone','Location','Category','AI Score','AI Score Reason','Status','Source URL','Scraped Date','Scraped Time'];
  const keys = new Set(rows.flatMap((r) => Object.keys(r)));
  return [...preferred.filter((k) => keys.has(k)), ...[...keys].filter((k) => !preferred.includes(k)).slice(0, 14)];
}
function searchRows(rows, query) {
  const q = String(query || '').trim().toLowerCase();
  return q ? rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q)) : rows;
}
function renderTable(container, rows, tableId = '') {
  if (!rows.length) { container.innerHTML = '<div class="message">No verified records are available yet.</div>'; return; }
  const cols = leadColumns(rows);
  container.innerHTML = `<table ${tableId ? `id="${tableId}"` : ''}><thead><tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${cols.map((c) => { const v = r[c] ?? ''; return `<td>${String(v).startsWith('http') ? `<a href="${escapeHtml(v)}" target="_blank" rel="noreferrer">Open</a>` : escapeHtml(v)}</td>`; }).join('')}</tr>`).join('')}</tbody></table>`;
}
function renderLeads() {
  $('leadCount').textContent = state.liveLeads.length.toLocaleString();
  let rows = state.liveLeads;
  const query = [$('leadSearch').value, $('jobFilter').value].filter(Boolean).join(' ');
  rows = searchRows(rows, query);
  $('liveLeadFilterCount').textContent = `${rows.length} of ${state.liveLeads.length}`;
  renderTable($('leadsTable').parentElement, rows, 'leadsTable');
}
function renderAdvanced() {
  const rows = searchRows(state.advancedLeads, $('advancedSearch').value);
  $('advancedFilterCount').textContent = `${rows.length} of ${state.advancedLeads.length}`;
  renderTable($('advancedResults'), rows, 'advancedLeadsTable');
}
function renderIntegrations(extra = {}) {
  const configured = extra.configured || {};
  const names = [['Google Sheets','GOOGLE_SHEET_ID'],['Airtable','AIRTABLE_API_KEY'],['Gmail SMTP','GMAIL_ACCOUNT'],['Public search APIs','BRAVE_SEARCH_API_KEY']];
  $('integrationCards').innerHTML = names.map(([label,key]) => `<div class="integration-item"><strong>${label}</strong><span>${configured[key] ? 'Configured' : 'Not configured'}</span></div>`).join('');
}
function renderAirtableStatus(status = {}) {
  $('airtableMetrics').innerHTML = [['Connected', status.connected ? 'Yes' : 'No'], ['Records', status.total_records ?? 0], ['Last sync', status.last_sync_time || 'Not synced'], ['Errors', status.sync_errors || 'None']].map(([label,value]) => `<div class="status-item"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join('');
}
function renderChannels() {
  const channels = [['Facebook','Meta Graph Nodes','https://www.facebook.com'],['Instagram','Visual Media Feed','https://www.instagram.com'],['LinkedIn','B2B Professional Leads','https://www.linkedin.com'],['TikTok','Short-form creator graph','https://www.tiktok.com'],['X (Twitter)','Real-time feed stream','https://twitter.com'],['YouTube','Video channel extractor','https://www.youtube.com'],['Google Maps','Geo local business hub','https://maps.google.com'],['Multi Channel','Aggregated data node','https://www.google.com']];
  $('channels').innerHTML = channels.map(([name,desc,url]) => `<div class="channel-card"><div class="section-tag">${escapeHtml(name)}</div><strong>${escapeHtml(name)}</strong><span>${escapeHtml(desc)}</span><br><a href="${url}" target="_blank" rel="noreferrer">Open platform ↗</a></div>`).join('');
}
function renderDrafts() {
  const box = $('outreachResults');
  const counts = [['Prepared', state.drafts.filter((d) => d.status === 'Prepared').length], ['Sent', state.drafts.filter((d) => d.status === 'Sent').length], ['No email', state.drafts.filter((d) => d.status === 'No public email').length], ['Failed', state.drafts.filter((d) => d.status === 'Failed').length]];
  $('outreachMetrics').innerHTML = counts.map(([label,count]) => `<div class="status-item"><span>${label}</span><strong>${count}</strong></div>`).join('');
  if (!state.drafts.length) { box.innerHTML = '<div class="message">Run a live scrape or prepare outreach from the current leads to generate reviewable drafts.</div>'; return; }
  box.innerHTML = state.drafts.map((d, i) => `<article class="draft-card"><h3>${escapeHtml(d.company_name || d['Business Name'] || 'Unknown company')} · ${escapeHtml(d.status || '')}</h3><div class="draft-meta">Website: ${escapeHtml(d.website || '—')} · Email: ${escapeHtml(d.email || 'No public email found')}</div>${d.subject ? `<input value="${escapeHtml(d.subject)}" readonly aria-label="Email subject" />` : ''}${d.body ? `<textarea readonly aria-label="Email body">${escapeHtml(d.body)}</textarea>` : ''}${d.learned?.length ? `<details><summary>Website facts learned</summary><ul>${d.learned.map((x) => `<li>${escapeHtml(x)}</li>`).join('')}</ul></details>` : ''}${d.error_message ? `<div class="message error">${escapeHtml(d.error_message)}</div>` : ''}<div class="draft-meta">${escapeHtml((d.log || []).join(' → '))}</div>${d.status === 'Prepared' ? `<button class="primary-button" data-send-draft="${i}">Approve & Send</button>` : ''}</article>`).join('');
  box.querySelectorAll('[data-send-draft]').forEach((button) => button.addEventListener('click', () => sendDraft(Number(button.dataset.sendDraft))));
}
function renderAudits() {
  $('auditResults').innerHTML = state.audits.length ? state.audits.map((a) => `<article class="audit-card"><h3>${escapeHtml(a.company_name || a['Business Name'] || a.website || 'Website audit')}</h3><div class="audit-score">${escapeHtml(a.score ?? a.total_score ?? '—')}</div><p>${escapeHtml(a.summary || a.overall_summary || 'Audit completed.')}</p><details><summary>Audit details</summary><pre>${escapeHtml(JSON.stringify(a, null, 2))}</pre></details></article>`).join('') : '<div class="message">No audit results yet.</div>';
}
function followupBuckets() {
  const records = state.followups;
  return {
    pending1: records.filter((r) => r.follow_up_1_status === 'Pending Approval' && r.lead_status === 'Active'),
    pending2: records.filter((r) => r.follow_up_2_status === 'Pending Approval' && r.lead_status === 'Active'),
    sent: records.filter((r) => r.follow_up_1_status === 'Sent' || r.follow_up_2_status === 'Sent'),
    replied: records.filter((r) => r.lead_status === 'Replied'),
    completed: records.filter((r) => r.lead_status === 'Completed'),
  };
}
function renderFollowupTabs() {
  const labels = [['pending1','Pending Follow-up #1'],['pending2','Pending Follow-up #2'],['sent','Sent Follow-ups'],['replied','Replied Leads'],['completed','Completed Leads']];
  const buckets = followupBuckets();
  $('followupTabs').innerHTML = labels.map(([key,label]) => `<button role="tab" aria-selected="${state.followupTab === key}" class="tab-button ${state.followupTab === key ? 'active' : ''}" data-follow-tab="${key}">${label} <span>${buckets[key].length}</span></button>`).join('');
  $('followupTabs').querySelectorAll('[data-follow-tab]').forEach((button) => button.addEventListener('click', () => { state.followupTab = button.dataset.followTab; save(); renderFollowups(); }));
}
function renderFollowupTable(records) {
  const filtered = searchRows(records, $('followupSearch').value);
  if (!filtered.length) return '<div class="message">No records in this tab.</div>';
  return `<div class="table-wrap"><table><thead><tr><th>Company</th><th>Website</th><th>Email</th><th>Lead status</th><th>Follow-up #1</th><th>Follow-up #2</th></tr></thead><tbody>${filtered.map((r) => `<tr><td>${escapeHtml(r.company_name)}</td><td>${escapeHtml(r.website)}</td><td>${escapeHtml(r.email)}</td><td>${escapeHtml(r.lead_status)}</td><td>${escapeHtml(r.follow_up_1_status)}</td><td>${escapeHtml(r.follow_up_2_status)}</td></tr>`).join('')}</tbody></table></div>`;
}
function renderFollowups() {
  const records = state.followups;
  const counts = [['Pending #1', followupBuckets().pending1.length],['Pending #2', followupBuckets().pending2.length],['Sent', followupBuckets().sent.length],['Replied', followupBuckets().replied.length],['Completed', followupBuckets().completed.length]];
  $('followupMetrics').innerHTML = counts.map(([label,count]) => `<div class="mini-metric"><strong>${count}</strong><span>${label}</span></div>`).join('');
  renderFollowupTabs();
  const bucket = followupBuckets()[state.followupTab] || [];
  if (!['pending1','pending2'].includes(state.followupTab)) { $('followupResults').innerHTML = renderFollowupTable(bucket); return; }
  const number = state.followupTab === 'pending1' ? 1 : 2;
  const filtered = searchRows(bucket, $('followupSearch').value);
  $('followupResults').innerHTML = filtered.length ? filtered.map((record) => { const i = records.indexOf(record); const subjectKey = `follow_up_${number}_subject`; const bodyKey = `follow_up_${number}_body`; return `<article class="followup-card"><h3>${escapeHtml(record.company_name || 'Unknown company')} · Follow-up #${number}</h3><div class="draft-meta">Website: ${escapeHtml(record.website || '')} · Email: ${escapeHtml(record.email || '')}</div><label>Subject<input data-follow-field="${i}" data-field="${subjectKey}" value="${escapeHtml(record[subjectKey] || '')}" /></label><label>Email draft<textarea data-follow-field="${i}" data-field="${bodyKey}">${escapeHtml(record[bodyKey] || '')}</textarea></label><div class="button-row"><button class="primary-button" data-send-follow="${i}" data-number="${number}">Approve & Send Follow-up #${number}</button><button class="secondary-button" data-reply-follow="${i}">Mark Replied</button></div></article>`; }).join('') : '<div class="message">No leads are ready for approval in this tab.</div>';
  $('followupResults').querySelectorAll('[data-follow-field]').forEach((field) => field.addEventListener('input', () => { state.followups[Number(field.dataset.followField)][field.dataset.field] = field.value; save(); }));
  $('followupResults').querySelectorAll('[data-send-follow]').forEach((button) => button.addEventListener('click', () => sendFollowup(Number(button.dataset.sendFollow), Number(button.dataset.number))));
  $('followupResults').querySelectorAll('[data-reply-follow]').forEach((button) => button.addEventListener('click', () => markReplied(Number(button.dataset.replyFollow))));
}
async function loadConfig() { try { const data = await api('/api/config'); $('apiStatus').textContent = 'API online'; $('apiStatus').style.color = 'var(--success)'; renderIntegrations(data); } catch (e) { $('apiStatus').textContent = 'API unavailable'; toast(e.message, true); } }
async function scrape(event) { event.preventDefault(); setMessage('scrapeMessage', 'Running public-web discovery…'); try { const data = await api('/api/scrape', { method:'POST', body: JSON.stringify({ platform:$('scrapePlatform').value, keyword:$('scrapeKeyword').value, location:$('scrapeLocation').value }) }); state.liveLeads = data.leads || []; state.drafts = data.outreach_drafts || []; save(); renderLeads(); renderDrafts(); setMessage('scrapeMessage', `${state.liveLeads.length} verified leads returned. ${state.drafts.length} outreach drafts prepared.`, 'success'); toast('Live scrape completed'); } catch (e) { setMessage('scrapeMessage', e.message, 'error'); toast(e.message, true); } }
async function advanced(event) { event.preventDefault(); setMessage('advancedMessage', 'Searching real public websites and validating contacts…'); try { const data = await api('/api/advanced', { method:'POST', body: JSON.stringify({ country:$('advancedCountry').value, state:$('advancedState').value, city:$('advancedCity').value, category:$('advancedCategory').value, keyword:$('advancedKeyword').value }) }); state.advancedLeads = data.leads || []; save(); renderAdvanced(); setMessage('advancedMessage', `${state.advancedLeads.length} verified advanced leads found across ${(data.cities || []).slice(0,8).join(', ')}.`, 'success'); toast('Advanced search completed'); } catch (e) { setMessage('advancedMessage', e.message, 'error'); toast(e.message, true); } }
async function prepareOutreach() { try { const data = await api('/api/outreach/prepare', { method:'POST', body: JSON.stringify({ leads:state.liveLeads }) }); state.drafts = data.drafts || []; save(); renderDrafts(); toast(data.message || 'Outreach prepared'); } catch(e) { toast(e.message, true); } }
async function sendDraft(index) { try { const data = await api('/api/outreach/send', { method:'POST', body: JSON.stringify({ draft:state.drafts[index] }) }); state.drafts[index] = data.result; if (data.follow_up_record) state.followups.push(data.follow_up_record); save(); renderDrafts(); renderFollowups(); toast(data.result?.status === 'Sent' ? 'Approved outreach sent' : (data.result?.error_message || 'Outreach failed'), data.result?.status !== 'Sent'); } catch(e) { toast(e.message, true); } }
async function runAudit() { const leads = $('auditSource').value === 'advanced' ? state.advancedLeads : state.liveLeads; if (!leads.length) return toast('No leads available for this audit source', true); try { const data = await api('/api/audit', { method:'POST', body:JSON.stringify({ leads, source:$('auditSource').value }) }); state.audits = data.audits || []; save(); renderAudits(); (data.reports || []).forEach((r) => { const a = document.createElement('a'); a.href = `data:application/pdf;base64,${r.data_base64}`; a.download = r.filename; a.textContent = `Download ${r.filename}`; a.className = 'ghost-button'; $('auditResults').appendChild(a); }); toast('Website audits generated'); } catch(e) { toast(e.message, true); } }
async function verifyAirtable() { try { const data = await api('/api/airtable/verify', { method:'POST' }); renderAirtableStatus(data.status || {}); toast(data.status?.sync_errors || (data.ok ? 'Airtable connection verified' : 'Airtable verification failed'), !data.ok); loadConfig(); } catch(e) { toast(e.message, true); } }
async function syncAirtable() { try { const data = await api('/api/airtable/sync', { method:'POST', body:JSON.stringify({ live_leads:state.liveLeads, advanced_leads:state.advancedLeads, follow_ups:state.followups }) }); renderAirtableStatus(data.status || {}); toast(data.status?.sync_errors || `Synced ${data.synced?.join(', ') || 'record count'}`, !data.ok); } catch(e) { toast(e.message, true); } }
async function sendReport() { if (!state.liveLeads.length) return toast('No live leads to report', true); try { const data = await api('/api/report', { method:'POST', body:JSON.stringify({ leads:state.liveLeads, recipient:$('reportRecipient').value || null }) }); toast(data.message, !data.ok); } catch(e) { toast(e.message, true); } }
async function loadFollowups(check = false) { try { const data = await api(`/api/followups/load?check_replies=${check}`, { method:'POST' }); state.followups = data.records || []; save(); renderFollowups(); toast(data.message || (check ? 'Reply check completed' : 'Follow-ups refreshed'), false); } catch(e) { toast(e.message, true); } }
async function persistFollowups() { const data = await api('/api/followups/save', { method:'POST', body:JSON.stringify({ records:state.followups }) }); if (!data.saved) throw new Error(data.message || 'Follow-up save failed'); return data; }
async function sendFollowup(index, number) { try { const result = await api('/api/followups/send', { method:'POST', body:JSON.stringify({ record:state.followups[index], number }) }); state.followups[index] = result.record; save(); renderFollowups(); toast(result.record?.status === 'Failed' || result.record?.[`follow_up_${number}_status`] === 'Failed' ? (result.record.error_message || 'Follow-up failed') : `Approved & sent follow-up #${number}`, result.record?.[`follow_up_${number}_status`] === 'Failed'); } catch(e) { toast(e.message, true); } }
async function markReplied(index) { try { const result = await api('/api/followups/replied', { method:'POST', body:JSON.stringify({ records:[state.followups[index]] }) }); state.followups[index] = result.record; save(); renderFollowups(); toast('Lead marked replied'); } catch(e) { toast(e.message, true); } }
function downloadCsv() { if (!state.liveLeads.length) return toast('No leads to download', true); const cols = leadColumns(state.liveLeads); const csv = [cols, ...state.liveLeads.map((r) => cols.map((c) => `"${String(r[c] ?? '').replaceAll('"','""')}"`))].map((r) => r.join(',')).join('\n'); const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type:'text/csv' })); a.download = 'nxsurge_live_leads.csv'; a.click(); URL.revokeObjectURL(a.href); }
function applyTheme(mode) { const resolved = mode === 'system' ? (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') : mode; document.documentElement.classList.toggle('light', resolved === 'light'); localStorage.setItem('themeMode', mode); if ($('themeMode')) $('themeMode').value = mode; }
function setup() {
  const nav = ['Public web','Facebook','Instagram','LinkedIn','TikTok','X (Twitter)','YouTube','Google','Job Titles','Multi Channel'];
  $('platformNav').innerHTML = nav.map((x, i) => `<button class="${i === 0 ? 'active' : ''}" data-platform="${escapeHtml(x)}">${escapeHtml(x)}</button>`).join('');
  $('platformNav').querySelectorAll('button').forEach((button) => button.addEventListener('click', () => { $('platformNav').querySelectorAll('button').forEach((x) => x.classList.remove('active')); button.classList.add('active'); $('scrapePlatform').value = button.dataset.platform; }));
  $('scrapeForm').addEventListener('submit', scrape); $('advancedForm').addEventListener('submit', advanced); $('leadSearch').addEventListener('input', renderLeads); $('jobFilter').addEventListener('input', renderLeads); $('advancedSearch').addEventListener('input', renderAdvanced); $('followupSearch').addEventListener('input', renderFollowups); $('downloadLeads').addEventListener('click', downloadCsv); $('prepareOutreach').addEventListener('click', prepareOutreach); $('auditButton').addEventListener('click', runAudit); $('verifyAirtable').addEventListener('click', verifyAirtable); $('syncAirtable').addEventListener('click', syncAirtable); $('sendReport').addEventListener('click', sendReport); $('refreshFollowups').addEventListener('click', () => loadFollowups(false)); $('checkReplies').addEventListener('click', () => loadFollowups(true)); $('refreshConfig').addEventListener('click', loadConfig); $('themeToggle').addEventListener('click', () => applyTheme(document.documentElement.classList.contains('light') ? 'dark' : 'light')); $('themeMode').addEventListener('change', (event) => applyTheme(event.target.value));
  applyTheme(localStorage.getItem('themeMode') || (localStorage.getItem('theme') === 'light' ? 'light' : 'dark')); renderChannels(); renderLeads(); renderAdvanced(); renderDrafts(); renderAudits(); renderFollowups(); renderAirtableStatus(); loadConfig();
}
document.addEventListener('DOMContentLoaded', setup);
