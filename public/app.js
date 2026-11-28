const state = {
  items: [],
  tab: 'all',
  sources: [],
  verified: loadVerified(),
  falseAlarms: loadFalseAlarms(),
  updating: false,
};

const batanesTerms = ['Batanes', 'Basco', 'Itbayat', 'Ivana', 'Mahatao', 'Sabtang', 'Uyugan'];
const electionTerms = ['election', 'poll', 'polling', 'precinct', 'voting', 'ballot', 'comelec', 'NAMFREL', 'voter', 'campaign'];
const municipalityCoordinates = {
  Basco: { x: 47, y: 18 },
  Mahatao: { x: 48, y: 38 },
  Ivana: { x: 51, y: 58 },
  Uyugan: { x: 58, y: 62 },
  Sabtang: { x: 68, y: 77 },
  Itbayat: { x: 25, y: 12 },
};
const cyberPattern = /\b(phishing|fake website|fake page|scam|hacked|hacking|data leak|cyberattack|digital impersonation|unauthorized access)\b/i;
const misinformationPattern = /\b(misinformation|disinformation|fake news|false claim|false report|fabricated|manipulated|deepfake)\b/i;
const incidentRules = [
  ['Vote buying or vote inducement', /\b(vote[- ]buying|buying votes|buy votes|cash[- ]for[- ]votes|vote[- ]bribery|freebies|giveaways|cash distributed|vote inducement)\b/i],
  ['Campaign prohibition', /\b(campaigning|campaign materials|campaign activity|political ads?)\b.{0,70}\b(polling|precinct|voting cent(?:er|re)|school)\b|\b(polling|precinct|voting cent(?:er|re)|school)\b.{0,70}\b(campaigning|campaign materials)\b/i],
  ['Liquor, firearms or weapons', /\b(liquor|alcohol|firearms?|guns?|weapons?|bladed weapons?|election liquor ban)\b/i],
  ['Violence, threat or intimidation', /\b(violence|violent|assault|threat(?:s|ened)?|intimidat\w*|harass\w*|coercion|attack(?:ed)?|coercive)\b/i],
  ['Ballot or precinct irregularity', /\b(ballot tamper\w*|missing ballots?|precinct irregularit\w*|count discrepanc\w*|machine malfunc\w*|voter suppression|disrupted voting)\b/i],
  ['Misinformation or manipulation', misinformationPattern],
  ['Cyber threat', cyberPattern],
  ['Election complaint or violation', /\b(complaint filed|incident reported|election violation|polling irregularit\w*|voting irregularit\w*|obstructed voting|COMELEC complaint)\b/i],
];

function loadVerified() {
  try {
    const saved = JSON.parse(localStorage.getItem('namfrel-verified') || '{}');
    return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
  } catch {
    return {};
  }
}
function saveVerified() {
  localStorage.setItem('namfrel-verified', JSON.stringify(state.verified));
}
function loadFalseAlarms() {
  try {
    const saved = JSON.parse(localStorage.getItem('namfrel-false-alarms') || '{}');
    return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
  } catch {
    return {};
  }
}
function saveFalseAlarms() {
  localStorage.setItem('namfrel-false-alarms', JSON.stringify(state.falseAlarms));
}
function allText(item) {
  return `${item.headline} ${item.snippet || ''} ${item.sources.map(source => source.source).join(' ')}`;
}
function isBatanes(item) {
  const text = `${item.headline} ${item.snippet || ''}`;
  const place = batanesTerms.find(term => new RegExp(`\\b${term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').test(text));
  if (!place) return null;
  const election = electionTerms.find(term => new RegExp(`\\b${term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').test(text));
  return election ? `${place} · ${election}` : place;
}
function municipality(item) {
  const text = allText(item);
  return batanesTerms.slice(1).find(term => new RegExp(`\\b${term}\\b`, 'i').test(text)) || '';
}
function monitoringPhase(item) {
  const value = item.published ? new Date(item.published) : null;
  if (!value || Number.isNaN(value.getTime())) return 'unknown';
  const manila = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Manila', year: 'numeric', month: '2-digit', day: '2-digit' }).format(value);
  if (manila < '2026-11-28') return 'before';
  if (manila === '2026-11-28') return 'during';
  return 'after';
}
function urgency(item) {
  const text = allText(item);
  if (/violence|assault|attack|threat|unauthorized access|data leak|cyberattack|gun|weapon/i.test(text)) return 'Critical';
  if (/vote buying|intimidation|ballot|precinct irregular|hacked|phishing|disinformation/i.test(text)) return 'High';
  if (incidentCategory(item)) return 'Medium';
  return 'Routine';
}
function incidentCategory(item) {
  const text = allText(item);
  return incidentRules.find(([, pattern]) => pattern.test(text))?.[0] || '';
}
function esc(value) {
  return String(value || '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
}
function dateText(value) {
  if (!value) return 'Date unavailable';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Date unavailable';
  return new Intl.DateTimeFormat('en-PH', {
    timeZone: 'Asia/Manila',
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(date);
}
function updateSourceFilter() {
  const select = document.querySelector('#source-filter');
  const value = select.value;
  select.innerHTML = '<option value="">All sources</option>' + state.sources.map(source =>
    `<option value="${esc(source.name)}">${esc(source.name)}</option>`).join('');
  select.value = value;
}
function isVerified(item) {
  return Boolean(state.verified[item.id]);
}
function visibleItems() {
  const query = document.querySelector('#search').value.trim().toLowerCase();
  const source = document.querySelector('#source-filter').value;
  const phase = document.querySelector('#phase-filter').value;
  const location = document.querySelector('#location-filter').value;
  let items = state.tab === 'verified'
    ? Object.values(state.verified).map(entry => entry.item).filter(Boolean)
    : state.tab === 'false-alarms'
      ? Object.values(state.falseAlarms).map(entry => entry.item).filter(Boolean)
      : state.items;
  items = items.filter(item => {
    const match = isBatanes(item);
    if (state.tab === 'batanes' && !match) return false;
    if (state.tab === 'incidents' && (!match || !incidentCategory(item))) return false;
    if (phase !== 'all' && monitoringPhase(item) !== phase) return false;
    if (location && municipality(item) !== location) return false;
    if (query && !allText(item).toLowerCase().includes(query)) return false;
    if (source && !item.sources.some(itemSource => itemSource.source === source)) return false;
    return true;
  });
  items.sort((a, b) => (b.published || '').localeCompare(a.published || ''));
  return items;
}
function renderCard(item) {
  const match = isBatanes(item);
  const incident = incidentCategory(item);
  const place = municipality(item);
  const phase = monitoringPhase(item);
  const risk = urgency(item);
  const sources = [...new Set(item.sources.map(source => source.source))];
  const links = item.sources.filter(source => source.link).map((source, index) =>
    `<a class="open-link" href="${esc(source.link)}" target="_blank" rel="noopener noreferrer">${index === 0 ? 'Open original' : `Also in ${esc(source.source)}`} ↗</a>`).join('');
  const cyber = cyberPattern.test(allText(item)) ? '<span class="cyber-badge">⚠ CYBER</span>' : '';
  const misinformation = misinformationPattern.test(allText(item)) ? '<span class="misinfo-badge">MISINFORMATION</span>' : '';
  const verified = state.verified[item.id];
  const falseAlarm = state.falseAlarms[item.id];
  const verifiedBadge = verified ? `<span class="verified-badge">✓ VERIFIED BY TEAM · ${esc(dateText(verified.verifiedAt))}</span>` : '';
  const falseAlarmBadge = falseAlarm ? `<span class="false-alarm-badge">⚑ FALSE ALARM · ${esc(dateText(falseAlarm.flaggedAt))}</span>` : '';
  return `<article class="story-card" data-id="${esc(item.id)}">
    <div class="story-top"><div class="source-list">${sources.map(source => `<span class="source-pill">${esc(source)}</span>`).join('')}</div><time class="story-time">${esc(dateText(item.published))}</time></div>
    <h2>${item.sources[0]?.link ? `<a href="${esc(item.sources[0].link)}" target="_blank" rel="noopener noreferrer">${esc(item.headline)}</a>` : esc(item.headline)}</h2>
    ${item.snippet ? `<p class="snippet">${esc(item.snippet)}</p>` : ''}
    <div class="story-bottom">
      <div class="badges">${match ? `<span class="match-badge">BATANES · ${esc(match)}</span>` : ''}${place ? `<span class="location-badge">${esc(place)}</span>` : ''}<span class="phase-badge">${esc(phase.toUpperCase())}</span><span class="urgency-badge urgency-${risk.toLowerCase()}">${esc(risk.toUpperCase())}</span>${incident ? `<span class="incident-badge">${esc(incident)}</span>` : ''}${cyber}${misinformation}${verifiedBadge}${falseAlarmBadge}</div>
      <div class="story-actions"><div class="open-links">${links}</div>
        <button class="verify-button ${verified ? 'is-verified' : ''}" type="button" data-verify="${esc(item.id)}">${verified ? '✓ Verified by team' : 'Mark as verified'}</button>
        <button class="false-alarm-button ${falseAlarm ? 'is-false-alarm' : ''}" type="button" data-false-alarm="${esc(item.id)}">${falseAlarm ? '⚑ False alarm flagged' : 'Flag false alarm'}</button>
      </div>
    </div>
  </article>`;
}
function render() {
  const batanesItems = state.items.filter(item => isBatanes(item));
  const incidentItems = batanesItems.filter(item => incidentCategory(item));
  const digitalItems = batanesItems.filter(item =>
    cyberPattern.test(allText(item)) || misinformationPattern.test(allText(item)));
  const verifiedItems = Object.values(state.verified).filter(entry => entry && entry.item);
  const falseAlarmItems = Object.values(state.falseAlarms).filter(entry => entry && entry.item);
  document.querySelector('#all-count').textContent = state.items.length;
  document.querySelector('#batanes-count').textContent = batanesItems.length;
  document.querySelector('#incident-count').textContent = incidentItems.length;
  document.querySelector('#verified-count').textContent = verifiedItems.length;
  document.querySelector('#false-alarm-count').textContent = falseAlarmItems.length;
  document.querySelector('#metric-batanes').textContent = batanesItems.length;
  document.querySelector('#metric-incidents').textContent = incidentItems.length;
  document.querySelector('#metric-digital').textContent = digitalItems.length;
  document.querySelector('#metric-verified').textContent = verifiedItems.length;
  renderMunicipalityMap(batanesItems);
  const items = visibleItems();
  document.querySelector('#result-count').textContent = `${items.length} ${items.length === 1 ? 'story' : 'stories'}`;
  document.querySelector('#story-list').innerHTML = items.map(renderCard).join('');
  document.querySelector('#empty-state').hidden = items.length > 0;
  document.querySelector('#empty-state h2').textContent = state.tab === 'verified'
    ? 'No verified stories yet'
    : state.tab === 'false-alarms'
      ? 'No false alarms yet'
      : 'No matching stories';
  document.querySelector('#empty-state p').textContent = state.tab === 'verified'
    ? 'Mark an article as verified to keep it on this page.'
    : state.tab === 'false-alarms'
      ? 'Flag a report as false alarm to keep it on this page.'
      : 'Try a different search or check back after the next feed update.';
  document.querySelector('#export').disabled = state.tab === 'false-alarms'
    ? falseAlarmItems.length === 0
    : verifiedItems.length === 0;
}
function renderMunicipalityMap(items) {
  const map = document.querySelector('#municipality-map');
  const counts = Object.fromEntries(batanesTerms.slice(1).map(place => [
    place,
    items.filter(item => municipality(item) === place).length,
  ]));
  map.innerHTML = '<strong class="map-title">Municipality activity</strong>' +
    batanesTerms.slice(1).map(place => {
      const point = municipalityCoordinates[place];
      return `<button type="button" class="map-point" data-location="${esc(place)}" style="left:${point.x}%;top:${point.y}%" title="${esc(place)}: ${counts[place]} reports"><span>${counts[place]}</span><small>${esc(place)}</small></button>`;
    }).join('');
}
function toggleVerified(id) {
  if (state.verified[id]) {
    delete state.verified[id];
  } else {
    const item = state.items.find(story => story.id === id)
      || state.falseAlarms[id]?.item
      || state.verified[id]?.item;
    if (!item) return;
    state.verified[id] = { id, verifiedAt: new Date().toISOString(), item };
    delete state.falseAlarms[id];
    saveFalseAlarms();
  }
  saveVerified();
  render();
}
function toggleFalseAlarm(id) {
  if (state.falseAlarms[id]) {
    delete state.falseAlarms[id];
  } else {
    const item = state.items.find(story => story.id === id)
      || state.verified[id]?.item
      || state.falseAlarms[id]?.item;
    if (!item) return;
    state.falseAlarms[id] = { id, flaggedAt: new Date().toISOString(), item };
    delete state.verified[id];
    saveVerified();
  }
  saveFalseAlarms();
  render();
}
async function refresh(force = false) {
  if (state.updating) return;
  state.updating = true;
  const button = document.querySelector('#refresh');
  button.disabled = true;
  document.querySelector('.refresh-icon').classList.add('spinning');
  try {
    const response = await fetch(force ? '/api/refresh' : '/api/news', force ? { method: 'POST' } : {});
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    const data = await response.json();
    state.items = data.items || [];
    state.sources = data.sources || [];
    for (const item of state.items) {
      if (state.verified[item.id]) state.verified[item.id].item = item;
      if (state.falseAlarms[item.id]) state.falseAlarms[item.id].item = item;
    }
    saveVerified();
    updateSourceFilter();
    const ok = state.sources.filter(source => source.status === 'ok').length;
    const skipped = state.sources.filter(source => source.status !== 'ok');
    document.querySelector('#last-updated').textContent = data.lastUpdated
      ? `Updated ${dateText(data.lastUpdated)} · ${ok}/${state.sources.length} feeds online`
      : 'Waiting for first feed update';
    document.querySelector('#last-updated').title = skipped.length
      ? skipped.map(source => `${source.name}: ${source.error}`).join('\n')
      : 'All configured feeds are online';
    render();
  } catch (error) {
    document.querySelector('#last-updated').textContent = `Feed update failed: ${error.message}`;
    document.querySelector('#result-count').textContent = 'Could not load news';
  } finally {
    state.updating = false;
    button.disabled = false;
    document.querySelector('.refresh-icon').classList.remove('spinning');
  }
}
async function exportVerified() {
  const falseAlarmView = state.tab === 'false-alarms';
  const entries = Object.values(falseAlarmView ? state.falseAlarms : state.verified).filter(entry => entry && entry.item);
  const headers = ['Headline', 'Sources', 'Published date', 'Monitoring phase', 'Province / municipality', 'Incident type', 'Urgency', 'Cyber threat', 'Misinformation', 'Assessment', 'Assessed by', 'Assessment date', 'Feed snippet', 'Original links'];
  const rows = entries.map(entry => {
    const item = entry.item;
    return [
      item.headline,
      [...new Set(item.sources.map(source => source.source))].join('; '),
      dateText(item.published),
      monitoringPhase(item),
      municipality(item) || 'Batanes',
      incidentCategory(item) || 'Not classified',
      urgency(item),
      cyberPattern.test(allText(item)) ? 'Yes' : 'No',
      misinformationPattern.test(allText(item)) ? 'Yes' : 'No',
      falseAlarmView ? 'False alarm' : 'Verified',
      'NAMFREL team',
      dateText(falseAlarmView ? entry.flaggedAt : entry.verifiedAt),
      item.snippet || '',
      item.sources.map(source => source.link).filter(Boolean).join('; '),
    ];
  });
  const response = await fetch('/api/export/verified.xlsx', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rows: [headers, ...rows] }),
  });
  if (!response.ok) throw new Error(`Excel export failed (${response.status})`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = state.tab === 'false-alarms'
    ? 'namfrel-batanes-false-alarms.xlsx'
    : 'namfrel-batanes-verified-incidents.xlsx';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function setTab(tab) {
  state.tab = tab;
  document.querySelector('#source-filter').value = '';
  document.querySelectorAll('.tab').forEach(button => button.classList.toggle('active', button.dataset.tab === tab));
  const assessedView = tab === 'verified' || tab === 'false-alarms';
  document.querySelector('.phase-control').style.display = assessedView ? 'none' : '';
  document.querySelector('.location-control').style.display = assessedView ? 'none' : '';
  document.querySelector('#source-filter').closest('.select-wrap').style.display = assessedView ? 'none' : '';
  document.querySelector('.verified-control').style.display = tab === 'verified' || tab === 'false-alarms' ? '' : 'none';
  document.querySelector('#refresh').style.display = tab === 'verified' ? 'none' : '';
  document.querySelector('#search').placeholder = tab === 'verified'
    ? 'Search verified articles...'
    : tab === 'false-alarms'
      ? 'Search false alarms...'
      : 'Search headlines and snippets...';
  render();
}

document.querySelectorAll('.tab').forEach(button => button.addEventListener('click', () => setTab(button.dataset.tab)));
document.querySelector('#search').addEventListener('input', render);
document.querySelector('#source-filter').addEventListener('change', render);
document.querySelector('#phase-filter').addEventListener('change', render);
document.querySelector('#location-filter').addEventListener('change', render);
document.querySelector('#municipality-map').addEventListener('click', event => {
  const point = event.target.closest('[data-location]');
  if (!point) return;
  document.querySelector('#location-filter').value = point.dataset.location;
  render();
});
document.querySelector('#story-list').addEventListener('click', event => {
  const button = event.target.closest('[data-verify]');
  if (button) toggleVerified(button.dataset.verify);
  const falseAlarmButton = event.target.closest('[data-false-alarm]');
  if (falseAlarmButton) toggleFalseAlarm(falseAlarmButton.dataset.falseAlarm);
});
document.querySelector('#refresh').addEventListener('click', () => refresh(true));
document.querySelector('#export').addEventListener('click', () => {
  exportVerified().catch(error => {
    document.querySelector('#last-updated').textContent = error.message;
  });
});
document.querySelector('#theme-toggle').addEventListener('click', () => {
  document.body.classList.toggle('dark');
  localStorage.setItem('namfrel-theme', document.body.classList.contains('dark') ? 'dark' : 'light');
});
if (localStorage.getItem('namfrel-theme') === 'dark') document.body.classList.add('dark');
document.querySelector('.verified-control').style.display = 'none';
refresh();
setInterval(() => refresh(), 300000);
