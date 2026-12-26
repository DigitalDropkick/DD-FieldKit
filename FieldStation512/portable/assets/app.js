'use strict';
const el = id => document.getElementById(id);
const ram = el('ram'), cpu = el('cpu'), net = el('net'), ubuntu = el('ubuntu');
const guest = () => ubuntu.checked ? 'ubuntu' : 'field';
const gib = m => (m / 1024).toFixed(1).replace(/\.0$/, '') + ' GiB';
let system, timer, closed = false, posting = false;

async function call(action, request = {}) {
  const res = await fetch(action, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(request)});
  if (!res.ok) throw Error(res.status);
  return res.json();
}
function update() {
  el('ramVal').textContent = gib(+ram.value);
  el('cpuVal').textContent = cpu.value;
  el('start').textContent = 'Start ' + (ubuntu.checked ? 'Ubuntu' : 'FieldStation');
  el('hint').textContent = ubuntu.checked
    ? (system.Host === 'windows' ? 'Requires an existing WSL 2 distribution with GUI support and access to this drive.' : 'Uses the portable Ubuntu disk, Secure Boot firmware and TPM.')
    : 'Let Saved start automatically. For a temporary session choose RAM in the VM boot menu.';
  el('network').textContent = net.checked
    ? 'Use a trusted network. NAT shares connectivity without a separate LAN address.' + (ubuntu.checked ? ' Ubuntu may reconnect to Tailscale.' : '')
    : 'Offline. No host drives or folders are attached.';
}
function show(state) {
  const busy = state.Busy;
  el('choices').disabled = el('start').disabled = busy || !!system.Problem;
  el('exit').disabled = busy;
  el('start').hidden = busy;
  el('power').hidden = !state.CanPower;
  el('status').textContent = system.Problem || state.Message;
  el('status').className = system.Problem || state.Failed ? 'error' : '';
}
async function execute(action) {
  if (closed || posting) return;
  posting = true;
  try {
    if (action === 'start') {
      el('start').disabled = true;
      show(await call(action, {Guest:guest(), RAM:+ram.value, CPU:+cpu.value, Online:net.checked}));
    } else if (action === 'exit') {
      await call(action);
      clearInterval(timer);
      closed = true;
      el('exit').disabled = el('choices').disabled = el('start').disabled = true;
      el('status').textContent = 'Picker closed. You can close this tab.';
    } else {
      show(await call(action));
    }
  } catch {
    if (action === 'start') {
      el('status').textContent = 'Resources changed. Refresh before trying again.';
      el('status').className = 'error';
      clearInterval(timer);
    } else {
      el('status').textContent = 'Picker unavailable. Verify guest shutdown before unplugging.';
      el('start').disabled = true;
    }
  } finally { posting = false; }
}
async function init() {
  system = await call('limits');
  el('host').textContent = ({darwin:'Mac',linux:'Linux',windows:'Windows'})[system.Host];
  el('engine').textContent = system.Engine === 'kvm' ? 'KVM acceleration' : 'Software emulation · slower startup';
  el('available').textContent = gib(system.Available) + ' available on this host';
  if (system.Host === 'darwin') {
    ubuntu.disabled = true;
    el('ubuntuInfo').textContent = 'Requires the Linux TPM runtime';
  }
  if (system.Host === 'windows') el('ubuntuInfo').textContent = 'Requires WSL 2 with GUI support';
  ram.max = Math.max(3072,system.MaxRAM);
  ram.value = Math.min(4096, +ram.max);
  cpu.max = system.MaxCPU;
  cpu.value = Math.min(2,system.MaxCPU);
  el('choices').addEventListener('input', update);
  update();
  for (const action of ['start','exit','power']) el(action).onclick = () => execute(action);
  el('auto').onclick = () => toggleAuto();
  await refreshAuto();
  await execute('status');
  timer = setInterval(() => execute('status'), 1800);
}
async function autoCall(action) {
  const res = await fetch('autolaunch', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({Action:action})});
  if (!res.ok) throw Error(res.status);
  return res.json();
}
async function refreshAuto(enabled, message) {
  if (enabled === undefined) {
    try { enabled = (await autoCall('status')).enabled; }
    catch { el('autoNote').textContent = 'Auto-launch status is unavailable for this drive.'; el('auto').hidden = true; return; }
  }
  el('auto').hidden = false;
  el('auto').disabled = false;
  el('auto').textContent = enabled ? 'Turn off auto-launch' : 'Enable auto-launch on this computer';
  if (message) el('autoNote').textContent = message;
  else el('autoNote').textContent = enabled
    ? 'Auto-launch is on. This picker opens whenever the drive is plugged in after you sign in.'
    : 'One click installs a local watcher for your user on this computer. Later inserts open this picker automatically.';
}
async function toggleAuto() {
  el('auto').disabled = true;
  const enable = el('auto').textContent === 'Enable auto-launch on this computer';
  try {
    const result = await autoCall(enable ? 'install' : 'remove');
    if (result.message) { await refreshAuto(result.enabled, result.message); return; }
    await refreshAuto(result.enabled);
  } catch {
    el('auto').disabled = false;
    el('autoNote').textContent = 'Auto-launch was not changed. Check the host security policy.';
  }
}
init().catch(() => {el('status').textContent = 'Reopen the VM launcher from your TUF.';});
