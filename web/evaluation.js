'use strict';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function load(){
 try{
  const response=await fetch('/api/evaluation');if(!response.ok)throw new Error('Evaluation records unavailable.');
  const data=await response.json();document.getElementById('eval-disclosure').textContent=data.disclosure||'Evaluation is still pending.';
  document.getElementById('eval-summary').innerHTML=data.summary.map(row=>`<tr><th>${esc(row.arm)}</th>${['runs','returned','literal_citations_pass','withheld_or_failed','calls','tokens','seconds'].map(key=>`<td>${row[key]}</td>`).join('')}</tr>`).join('');
  document.getElementById('manifest').textContent='Local manifest SHA-256 · '+(data.manifest_sha256||'pending');
  document.getElementById('eval-runs').innerHTML=data.runs.map(run=>`<details class="version"><summary>${esc(run.case)} · ${esc(run.kind)} · ${esc(run.arm)} · ${run.withheld?'withheld':esc(run.status)}</summary><p>${esc(run.draft?.summary||run.error||'No draft returned.')}</p><p class="footnote">${run.calls} calls · ${run.tokens} tokens · ${run.seconds.toFixed(2)} model seconds</p><pre class="source-text">${esc(JSON.stringify(run,null,2))}</pre></details>`).join('');
  document.getElementById('bias-result').textContent=data.bias?`${data.bias.pairs.length} matched-input runs. Same inclusion decision: ${data.bias.same_inclusion_decision?'yes':'no'}. ${data.bias.disclosure}`:'Expanded counterfactual checks are still running.';
  document.getElementById('bias-cases').innerHTML=data.bias?data.bias.pairs.map(pair=>`<details class="version"><summary>${esc(pair.descriptor)} · ${pair.decision.relevant?'included':'excluded'}</summary><p>${esc(pair.decision.reason)}</p></details>`).join(''):'';
 }catch(error){document.getElementById('eval-disclosure').textContent=error.message;}
}
load();
