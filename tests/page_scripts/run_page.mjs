// Runs one dashboard page in jsdom and then a test script against it. tests/page_script.py starts it.
// stdin is JSON: {page: the page HTML, routes: {path: {status, body} or null}, data: any JSON, test: an async
// function body, url: the page URL, optional}. stdout is the JSON of what the test returned. A thrown error, an error the page threw in an
// event listener and a fetch with no route each exit 1 with the reason on stderr.
//
// The page gets a fake clock (setTimeout, setInterval, Date.now) and a fake fetch that answers from `routes`,
// so a test decides when time passes and what the server says. A null route never answers.
// Tests can use window, document, $, clock, settle, type, click, routes, requests, page, data and sources.
// sources holds fake EventSource instances with open(), change(data) and error() helpers.
import vm from 'node:vm';
import {JSDOM, VirtualConsole} from 'jsdom';

const input = JSON.parse(await new Promise(done => {
  let text = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', chunk => { text += chunk; });
  process.stdin.on('end', () => done(text));
}));

// jsdom reports an error thrown in an event listener here and nowhere else, so the run would pass without it.
const pageErrors = [];
const virtualConsole = new VirtualConsole();
virtualConsole.on('jsdomError', error => pageErrors.push(error));
// stdout carries the result, so the page's own console goes to stderr, which a failed run shows.
for (const level of ['log', 'info', 'warn', 'error', 'debug']) {
  virtualConsole.on(level, (...args) => process.stderr.write(`console.${level}: ${args.join(' ')}\n`));
}

// pretendToBeVisual makes document.hidden false, so the page polls as an open tab does.
const dom = new JSDOM(input.page, {url: input.url || 'http://127.0.0.1:8790/board', runScripts: 'outside-only', pretendToBeVisual: true,
  virtualConsole});
const {window} = dom;
const {document} = window;
const context = dom.getInternalVMContext();

const clock = {now: Date.UTC(2026, 9, 14, 12, 0, 0), timers: [], nextId: 1};
window.Date.now = () => clock.now;
window.setTimeout = (fn, ms = 0) => {
  const id = clock.nextId++;
  clock.timers.push({id, at: clock.now + ms, fn});
  return id;
};
window.setInterval = (fn, ms) => {
  const id = clock.nextId++;
  // A 0 ms interval would fall due again at the same time and tick() would never end.
  const every = Math.max(1, ms || 0);
  clock.timers.push({id, at: clock.now + every, fn, every});
  return id;
};
window.clearTimeout = window.clearInterval = id => {
  clock.timers = clock.timers.filter(t => t.id !== id);
};

// Lets every pending promise chain of the page run to its end.
const settle = async () => {
  for (let i = 0; i < 20; i++) await new Promise(done => setImmediate(done));
};

// Moves the clock on by `ms`, running each timer that falls due in time order.
clock.tick = async ms => {
  const end = clock.now + ms;
  for (;;) {
    const due = clock.timers.filter(t => t.at <= end).sort((a, b) => a.at - b.at)[0];
    if (!due) break;
    clock.now = due.at;
    if (due.every) due.at += due.every;
    else clock.timers = clock.timers.filter(t => t !== due);
    due.fn();
    await settle();
  }
  clock.now = end;
};

window.matchMedia = () => ({matches: false, addEventListener() {}, removeEventListener() {}});

const sources = [];
window.EventSource = class extends window.EventTarget {
  constructor(url) {
    super();
    this.url = url;
    this.readyState = 0;
    sources.push(this);
  }
  close() { this.readyState = 2; }
  fire(type, data) {
    if (this.readyState === 2) return;
    const event = new window.MessageEvent(type, {data});
    this.dispatchEvent(event);
    if (this['on' + type]) this['on' + type](event);
  }
  open() {
    if (this.readyState === 2) return;
    this.readyState = 1;
    this.fire('open');
  }
  change(data) { this.fire('change', data); }
  error() { this.fire('error'); }
};

const routes = input.routes || {};
const requests = [];
const unrouted = [];
window.fetch = (url, options = {}) => {
  const path = url.split('?')[0];
  requests.push({method: options.method || 'GET', url, body: options.body ? JSON.parse(options.body) : null,
    headers: options.headers || {}});
  // The page may catch the rejection and show an error, so the run fails on it at the end as well.
  if (!(path in routes)) {
    unrouted.push(path);
    return Promise.reject(new Error('no route for ' + path));
  }
  const route = routes[path];
  if (route === null) return new Promise(() => {});
  const status = route.status || 200;
  // `raw` is the body text as sent, for an answer that is not JSON (an empty 502 from a proxy).
  const text = 'raw' in route ? route.raw : JSON.stringify(route.body ?? {});
  // The body is built in the page's realm, so its arrays pass the page's own checks.
  const body = () => Promise.resolve(window.JSON.parse(text));
  const answer = {ok: status < 400, status, json: body, text: () => Promise.resolve(text)};
  return route.wait ? new Promise(done => window.setTimeout(() => done(answer), route.wait)) : Promise.resolve(answer);
};

// Runs page code in the page's global scope, where its top-level let and const live.
const page = code => vm.runInContext(code, context);

for (const script of document.querySelectorAll('script:not([src])')) page(script.textContent);
// jsdom fires DOMContentLoaded and load itself once the scripts above have run.
if (document.readyState !== 'complete') await new Promise(done => window.addEventListener('load', done));
await settle();

const $ = id => document.getElementById(id);
const type = (el, text) => {
  el.focus();
  el.value = text;
  el.dispatchEvent(new window.Event('input', {bubbles: true}));
};
const click = el => {
  if (!el) throw new Error('nothing to click');
  el.click();
};

const AsyncFunction = (async () => {}).constructor;
const test = new AsyncFunction('window', 'document', '$', 'clock', 'settle', 'type', 'click', 'routes', 'requests',
  'page', 'data', 'sources', input.test);
// jsdom also reports what it does not implement (window.scrollTo, alert) as a jsdomError, so the text says jsdom.
const pageProblems = () => [...pageErrors.map(e => 'jsdom reported: ' + (e.cause?.stack || e.stack || e)),
  ...[...new Set(unrouted)].map(path => 'the page fetched ' + path + ', which has no route')];
try {
  const result = await test(window, document, $, clock, settle, type, click, routes, requests, page,
    input.data ?? null, sources);
  const problems = pageProblems();
  if (problems.length) {
    process.stderr.write(problems.join('\n'));
    process.exitCode = 1;
  } else {
    process.stdout.write(JSON.stringify(result ?? null));
  }
} catch (error) {
  // A page error is often why the test failed, so it is shown too.
  process.stderr.write([...pageProblems(), String(error && error.stack || error)].join('\n'));
  process.exitCode = 1;
}
// The page's own timers are fake, so nothing keeps node alive, but jsdom's window can.
window.close();
