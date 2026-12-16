'use strict';
const $ = q => document.querySelector(q);
const all = q => [...document.querySelectorAll(q)];
const root = document.documentElement;
const appearance = matchMedia('(prefers-color-scheme: dark)');
let useSystem = !root.dataset.theme;
function theme(dark) {
  const next = dark ? 'Light' : 'Dark';
  root.dataset.theme = dark ? 'dark' : 'light';
  $('#theme span').textContent = next;
  $('#theme use').setAttribute('href', dark ? '#sun' : '#moon');
  $('#theme').setAttribute('aria-label', 'Switch to ' + next.toLowerCase() + ' mode');
  $('meta[name=theme-color]').content = dark ? '#15161a' : '#f9f8f5';
}
theme(useSystem ? appearance.matches : root.dataset.theme === 'dark');
appearance.addEventListener('change', e => { if (useSystem) theme(e.matches); });
$('#theme').onclick = () => {
  useSystem = false;
  theme(root.dataset.theme !== 'dark');
  try { localStorage.setItem('lr-theme', root.dataset.theme); } catch {}
};
const menu = $('.menu');
function openMenu(open) {
  $('#links').classList.toggle('open', open);
  menu.setAttribute('aria-expanded', String(open));
  menu.setAttribute('aria-label', open ? 'Close menu' : 'Menu');
  $('.menu use').setAttribute('href', open ? '#close' : '#menu-icon');
}
menu.onclick = () => openMenu(menu.getAttribute('aria-expanded') !== 'true');
document.addEventListener('click', e => { if (!e.target.closest('.menu')) openMenu(false); });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
    openMenu(false);
    menu.focus();
  }
});
document.addEventListener('focusin', e => { if (!e.target.closest('.mast')) openMenu(false); });

const shot = $('#studio');
const zoom = $('#zoom');
const views = all('[data-shot]');
for (const view of views) {
  view.onclick = () => {
    if (view.getAttribute('aria-pressed') === 'true') return;
    for (const v of views) v.setAttribute('aria-pressed', String(view === v));
    shot.classList.remove('swap');
    shot.onload = () => shot.classList.add('swap');
    shot.alt = view.dataset.alt;
    shot.src = 'guide/images/' + view.dataset.shot + '.png';
  };
}
$('.screen').onclick = () => {
  $('#zoom img').src = shot.src;
  $('#zoom img').alt = shot.alt;
  zoom.showModal();
};
zoom.onclick = e => { if (e.target === zoom) zoom.close(); };

for (const btn of all('[data-copy]')) {
  let timer;
  btn.onclick = async () => {
    const code = document.getElementById(btn.dataset.copy);
    const status = btn.querySelector('span');
    try {
      await navigator.clipboard.writeText(code.textContent);
      status.textContent = 'Copied';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selected = window.getSelection();
      selected.removeAllRanges();
      selected.addRange(range);
      status.textContent = 'Selected';
    }
    clearTimeout(timer);
    timer = setTimeout(() => { status.textContent = 'Copy'; }, 2000);
  };
}

// The displayed Verilog is a synchronous 8-bit counter. Each sample represents
// the output just after a rising edge, with the initial sample taken at reset.
const leds = Array.from({length: 8}, (_, i) => {
  const led = document.createElement('span');
  led.textContent = 'D' + (7 - i);
  $('#leds').append(led);
  return led;
});
const trace = $('#trace');
function svg(tag, attrs, text = '') {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
  el.textContent = text;
  trace.append(el);
  return el;
}
const width = 24;
const base = 50;
for (let i = 0; i <= 16; ++i) {
  const x = base + i * width;
  svg('path', {d:'M' + x + ' 0v98',class:'grid'});
}
const waves = [0,1,2].map(bit => {
  svg('text', {x:2, y:21 + bit*32}, 'D' + bit);
  return svg('path', {});
});
let clock = null;
let samples = [0];
const run = $('#run');
const step = $('#step');
function draw() {
  const count = samples[samples.length - 1];
  $('#value').textContent = '0x' + count.toString(16).toUpperCase().padStart(2,'0') + ' · ' + count;
  leds.forEach((led, i) => {
    const on = (count >> (7 - i)) & 1;
    led.classList.toggle('on', !!on);
    led.setAttribute('aria-label', led.textContent + (on ? ' on' : ' off'));
  });
  waves.forEach((path, bit) => {
    const lines = samples.map((n,i) => {
      const y = 26 + bit*32 - 20*((n >> bit) & 1);
      return (i ? 'V' : 'M' + base + ' ') + y + 'h' + width;
    });
    path.setAttribute('d', lines.join(''));
  });
}
function tick() {
  samples.push((samples[samples.length - 1] + 1) & 255);
  if (samples.length > 16) samples.shift();
  draw();
}
function play(active) {
  clearInterval(clock);
  clock = active ? setInterval(tick, 1000 / Number($('#rate').value)) : null;
  run.textContent = active ? 'Pause' : 'Run';
  run.setAttribute('aria-pressed', String(active));
  step.disabled = active;
}
run.onclick = () => play(clock === null);
step.onclick = tick;
$('#reset').onclick = () => { play(false); samples = [0]; draw(); };
$('#rate').onchange = () => { if (clock !== null) play(true); };
document.addEventListener('visibilitychange', () => { if (document.hidden) play(false); });
draw();

// Source: results/external-ecp5-2026-12-14/runs.csv, rounded after aggregation.
const benchmarks = {
  total: [271.5,411.7,568.7,'All three flows missed the clock target on SHA-512.'],
  aes: [78.4,91.1,139.0,'All three flows met 50 MHz on the 25F device.'],
  sha: [131.3,206.6,331.3,'All three flows missed 50 MHz. LogicRook reached an estimated 48.06 MHz.'],
  vex: [28.1,30.0,44.9,'LogicRook used 245 more combinational cells than the stock flow and reached a higher estimated clock.'],
  jpeg: [33.7,84.0,53.4,'This measures the inverse DCT block. The full JPEG decoder failed synthesis in all three Windows flows.']
};
$('#design').onchange = e => {
  const [current,stock,previous,note] = benchmarks[e.target.value];
  const values = [current,stock,previous];
  const max = Math.max(...values);
  all('.bar-row').forEach((row, i) => {
    row.querySelector('i').style.width = (values[i] / max * 100) + '%';
    row.querySelector('strong').textContent = values[i].toFixed(1) + ' s';
  });
  $('#finding').textContent = note;
};
