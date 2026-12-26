'use strict';
const $ = q => document.querySelector(q);
const all = q => [...document.querySelectorAll(q)];
const root = document.documentElement;
const appearance = matchMedia('(prefers-color-scheme: dark)');
// The inline head script already applied a stored choice or the system setting.
let stored = null;
try { stored = localStorage.getItem('lr-theme'); } catch {}
let useSystem = stored !== 'dark' && stored !== 'light';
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
if (shot) {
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
}

// Without this script, the links open the video files.
const player = $('#player');
const theater = $('#theater');
const videos = all('[data-video]');
for (const link of videos) {
  link.onclick = e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (theater) return show(link);
    if (!link.hasAttribute('aria-current')) {
      for (const v of videos) v.removeAttribute('aria-current');
      link.setAttribute('aria-current', 'true');
      player.poster = 'videos/' + link.dataset.video + '.webp';
      player.src = link.getAttribute('href');
      player.setAttribute('aria-label', link.querySelector('b').textContent);
    }
    player.scrollIntoView({block: 'nearest'});
    player.play().catch(() => {});
  };
}
// The video page plays in a dialog. The address names the open video, so the link can be shared.
let current = null;
function show(link) {
  current = link;
  const place = videos.indexOf(link);
  $('#now').textContent = link.querySelector('b').textContent;
  $('#about').textContent = link.querySelector('small').textContent;
  $('#previous').disabled = place === 0;
  $('#next').disabled = place === videos.length - 1;
  player.poster = link.dataset.video + '.webp';
  player.src = link.getAttribute('href');
  if (!theater.open) theater.showModal();
  history.replaceState(null, '', '#' + link.dataset.video);
  player.play().catch(() => {});
}
function named() {
  const link = videos.find(v => '#' + v.dataset.video === location.hash);
  if (link) show(link);
}
if (theater) {
  $('#previous').onclick = () => show(videos[videos.indexOf(current) - 1]);
  $('#next').onclick = () => show(videos[videos.indexOf(current) + 1]);
  theater.onclick = e => { if (e.target === theater) theater.close(); };
  theater.onclose = () => {
    player.pause();
    player.removeAttribute('src');
    player.load();
    history.replaceState(null, '', location.pathname + location.search);
    current.focus();
  };
  window.addEventListener('hashchange', named);
  named();
}

for (const btn of all('[data-copy]')) {
  let timer;
  btn.onclick = async () => {
    const code = document.getElementById(btn.dataset.copy);
    const status = btn.querySelector('span');
    try {
      const copy = code.cloneNode(true);
      for (const field of copy.querySelectorAll('input')) field.replaceWith(code.querySelector('#' + field.id).value);
      await navigator.clipboard.writeText(copy.textContent);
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
// The visitor can change the added constant. Like an HDL edit in Studio, a
// change restarts the model from reset.
if ($('#leds')) {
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
let amount = 1;
const run = $('#run');
const step = $('#step');
const size = $('#step-size');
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
  samples.push((samples[samples.length - 1] + amount) & 255);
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
function restart() { play(false); samples = [0]; draw(); }
run.onclick = () => play(clock === null);
step.onclick = tick;
$('#reset').onclick = restart;
size.oninput = () => {
  const digits = size.value.replace(/\D/g, '');
  if (digits !== size.value) size.value = digits;
  const n = Number(digits);
  const valid = digits !== '' && n >= 1 && n <= 255;
  size.setAttribute('aria-invalid', String(!valid));
  size.style.width = Math.max(1, digits.length) + 'ch';
  if (!valid || n === amount) return;
  amount = n;
  step.textContent = 'Step +' + n;
  restart();
};
size.onblur = () => { if (size.getAttribute('aria-invalid') === 'true') { size.value = amount; size.oninput(); } };
$('#rate').onchange = () => { if (clock !== null) play(true); };
document.addEventListener('visibilitychange', () => { if (document.hidden) play(false); });
draw();
}

// Source: results/external-ecp5-2026-12-14/runs.csv, rounded after aggregation.
const benchmarks = {
  total: [271.5,411.7,568.7,'All three flows missed the clock target on SHA-512.'],
  aes: [78.4,91.1,139.0,'All three flows met 50 MHz on the 25F device.'],
  sha: [131.3,206.6,331.3,'All three flows missed 50 MHz. LogicRook reached an estimated 48.06 MHz.'],
  vex: [28.1,30.0,44.9,'LogicRook used 245 more combinational cells than the stock flow and reached a higher estimated clock.'],
  jpeg: [33.7,84.0,53.4,'This measures the inverse DCT block. The full JPEG decoder failed synthesis in all three Windows flows.']
};
if ($('#design')) $('#design').onchange = e => {
  const [current,stock,previous,note] = benchmarks[e.target.value];
  const values = [current,stock,previous];
  const max = Math.max(...values);
  all('.bar-row').forEach((row, i) => {
    row.querySelector('i').style.width = (values[i] / max * 100) + '%';
    row.querySelector('strong').textContent = values[i].toFixed(1) + ' s';
  });
  $('#finding').textContent = note;
};
