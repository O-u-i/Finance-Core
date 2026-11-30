// Run via agent-browser eval in an owned, authenticated synthetic sandbox page.
// Does not create tokens, read financial facts, or touch the system clipboard.
(async () => {
  const require = (ok, reason) => { if (!ok) throw Error(reason); };
  const wait = async predicate => {
    const end=Date.now()+3000;
    while(!predicate()){require(Date.now()<end,'Reader selection did not update');await new Promise(r=>setTimeout(r,20));}
  };
  const response=await fetch('/api/v3/workspaces',{credentials:'same-origin'});
  require(response.ok,'Owned sandbox session required');
  const workspaces=(await response.json()).data;
  require(workspaces.length===1 && workspaces[0].kind==='sandbox' && workspaces[0].displayName.startsWith('Synthetic '),'Refuse non-synthetic or ambiguous Vault');
  const panel=document.querySelector('[data-section-key="reader-access"]');
  require(!!panel,'Open Settings first');
  const field=[...panel.querySelectorAll('.select-field')].find(p=>p.querySelector('label')?.textContent==='Readable range');
  require(field.querySelector('select').value==='selected','Selected items must be the default');
  const submit=panel.querySelector('button[type="submit"]');
  require(submit.disabled,'An empty selection must not issue a token');
  const pick=async mode=>{
    field.querySelector('button').click();
    await wait(()=>!!document.querySelector('[role="listbox"]'));
    const index=[...field.querySelector('select').options].findIndex(o=>o.value===mode);
    document.querySelectorAll('[role="listbox"] [role="option"]')[index].click();
    await wait(()=>field.querySelector('select').value===mode);
  };
  await wait(()=>!!panel.querySelector('fieldset input[type="checkbox"]'));
  const search=panel.querySelector('input[type="search"]');
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(search,'whole-vault');
  search.dispatchEvent(new Event('input',{bubbles:true}));
  await wait(()=>panel.querySelectorAll('input[type="checkbox"]').length===1);
  panel.querySelector('input[type="checkbox"]').click();
  await wait(()=>!submit.disabled && panel.textContent.includes('1 selected'));
  await pick('all');
  await pick('selected');
  await wait(()=>!!panel.querySelector('fieldset input[type="checkbox"]'));
  require(submit.disabled && !panel.querySelector('input[type="checkbox"]:checked'),'Changing the range must clear prior selection');
  return {ok:true,defaultRange:'selected',search:true,selectionCleared:true,financialRead:false,tokenCreated:false};
})()
