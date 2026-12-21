// Home page mockups: a cursor clicks through each one and the numbers change. Each loop runs only
// while it is on screen, has a pause button, and stays still for people who ask for reduced motion.
const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function demo(root, run, opts = {}) {
  const cur = root.querySelector(":scope > .dm-cursor");
  const btn = root.querySelector(":scope > .dm-pause");
  const st = { visible: false, paused: false, stopped: false };
  new IntersectionObserver(([e]) => { st.visible = e.isIntersecting; }, { threshold: 0.3 }).observe(root);
  const setPaused = (p) => {
    st.paused = p;
    root.classList.toggle("is-paused", p);
    if (btn) btn.setAttribute("aria-label", p ? "Play the animation" : "Pause the animation");
  };
  btn?.addEventListener("click", () => setPaused(!st.paused));
  const gate = async () => { while (!st.visible || st.paused) await sleep(200); };
  const wait = async (ms) => { for (let t = 0; t < ms; t += 100) { await gate(); await sleep(100); } };
  const pos = (el) => {
    const r = root.getBoundingClientRect(), q = el.getBoundingClientRect();
    return [q.left - r.left + Math.min(q.width * 0.55, 60), q.top - r.top + q.height * 0.6];
  };
  const move = async (el) => {
    await gate();
    if (st.stopped) throw new Error("stopped");
    const [x, y] = pos(el);
    cur.style.setProperty("--cx", `${x}px`);
    cur.style.setProperty("--cy", `${y}px`);
    root.classList.add("is-live");
    await wait(800);
  };
  const click = async (el) => {
    await move(el);
    cur.classList.remove("is-click"); void cur.getBoundingClientRect(); cur.classList.add("is-click");
    el.classList.add("is-press"); await sleep(160); el.classList.remove("is-press");
    await wait(250);
  };
  const type = async (el, text) => {
    el.textContent = ""; el.classList.add("is-typed", "caret");
    for (const ch of text) { await gate(); el.textContent += ch; await sleep(26); }
    el.classList.remove("caret");
  };
  // a person taking over (clicking a tab or a source) stops the tour for good
  const stop = () => { st.stopped = true; root.classList.remove("is-live"); cur?.remove(); btn?.remove(); };
  const api = { root, wait, move, click, type, stop, $: (s) => root.querySelector(s), $$: (s) => [...root.querySelectorAll(s)] };
  opts.setup?.(api);
  if (RM) { cur?.remove(); btn?.remove(); return; }
  const r = root.getBoundingClientRect();
  cur.style.setProperty("--cx", `${r.width * 0.7}px`); cur.style.setProperty("--cy", `${Math.min(r.height * 0.6, 400)}px`);
  (async () => { try { await wait(700); for (;;) await run(api); } catch { /* stopped */ } })();
}

const swap = (el, i) => {
  const v = JSON.parse(el.dataset.v);
  el.animate?.([{ opacity: 0.2, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }], { duration: 380, easing: "ease-out" });
  el.textContent = v[i];
};
const redraw = (box) => { box.classList.remove("draw"); void box.getBoundingClientRect(); box.classList.add("draw"); };

// hero: the Overview page. Date range, the trend switched to spend, then a business question
const hero = document.querySelector('[data-demo="hero"]');
if (hero) demo(hero, async ({ $, $$, click, wait, type }) => {
  const range = $("[data-range]"), menu = $("[data-menu]"), chart = $("[data-chart]");
  const ask = $("[data-ask]"), answer = $("[data-answer]");
  let ri = 0, metric = "conv";
  const trend = () => $$("[data-trend], [data-trend-d]").forEach((el) => { el.textContent = JSON.parse(el.dataset[metric])[ri]; });
  const setRange = (i) => {
    ri = i;
    $$("[data-v]").forEach((el) => swap(el, i));
    $("[data-range-label]").textContent = i ? "Last 7 days" : "Last 30 days";
    menu.querySelectorAll("[data-opt]").forEach((o) => o.classList.toggle("is-on", o.dataset.opt === (i ? "7" : "30")));
    chart.classList.toggle("is-alt", !!i);
    trend();
  };
  const setMetric = (m) => {
    metric = m;
    $$("[data-tab]").forEach((t) => t.classList.toggle("is-on", t.dataset.tab === m));
    chart.classList.toggle("is-spend", m === "spend");
    trend();
  };
  await click(range); menu.classList.add("is-open"); await wait(500);
  await click(menu.querySelector('[data-opt="7"]')); menu.classList.remove("is-open"); setRange(1); await wait(2000);
  await click($('[data-tab="spend"]')); setMetric("spend"); await wait(2200);
  await click(ask); await type(ask, ask.dataset.text); await click($("[data-go]")); answer.classList.add("is-on"); await wait(4200);
  answer.classList.remove("is-on"); ask.textContent = "Ask a business question"; ask.classList.remove("is-typed");
  await click($('[data-tab="conv"]')); setMetric("conv"); await wait(600);
  await click(range); menu.classList.add("is-open"); await wait(500);
  await click(menu.querySelector('[data-opt="30"]')); menu.classList.remove("is-open"); setRange(0); await wait(2400);
});

// workspace: four tabs that a person can use, toured by the cursor until they do
const ws = document.querySelector('[data-demo="workspace"]');
if (ws) {
  const tabsEl = [...ws.querySelectorAll('[role="tab"]')];
  const select = (i, focus) => {
    tabsEl.forEach((t, k) => {
      const on = k === i;
      t.setAttribute("aria-selected", on ? "true" : "false"); t.tabIndex = on ? 0 : -1;
      const p = document.getElementById(t.getAttribute("aria-controls"));
      p.hidden = !on;
      if (on) p.querySelectorAll("[data-chart]").forEach(redraw);
    });
    if (focus) tabsEl[i].focus();
  };
  demo(ws, async ({ click, wait }) => {
    for (let i = 1; i <= tabsEl.length; i++) {
      await wait(4200);
      const n = i % tabsEl.length;
      await click(tabsEl[n]); select(n);
    }
  }, {
    setup: ({ stop }) => {
      tabsEl.forEach((t, i) => {
        t.addEventListener("click", (e) => { if (e.isTrusted) stop(); select(i); });
        t.addEventListener("keydown", (e) => {
          const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
          if (!d) return; e.preventDefault(); stop();
          select((i + d + tabsEl.length) % tabsEl.length, true);
        });
      });
    },
  });
}

// connect: each source in turn, with the three steps
const cx = document.querySelector('[data-demo="connect"]');
if (cx) {
  const nodes = [...cx.querySelectorAll("[data-node]")], steps = [...cx.querySelectorAll("[data-step]")];
  const show = (n) => {
    nodes.forEach((x) => x.classList.toggle("is-on", x === n));
    cx.querySelector("[data-card-icon]").src = `/assets/icons/${n.dataset.icon}.svg`;
    cx.querySelector("[data-card-name]").textContent = `${n.dataset.name} · ${n.dataset.live === "1" ? "Live" : "Coming soon"}`;
    cx.querySelector("[data-card-note]").textContent = n.dataset.note;
  };
  demo(cx, async ({ click, wait }) => {
    for (let i = 0; i < nodes.length; i++) {
      await click(nodes[i]); show(nodes[i]);
      steps.forEach((s, k) => s.classList.toggle("is-on", k === i % 3));
      await wait(2600);
    }
  }, { setup: ({ stop }) => nodes.forEach((n) => n.addEventListener("click", (e) => { if (e.isTrusted) stop(); show(n); })) });
}

// ChatGPT: a question, the getmatics call, the answer
const gpt = document.querySelector('[data-demo="gpt"]');
// the first answer is in place before anything moves (and stays for reduced motion)
const fillGpt = (root, c) => {
  root.querySelector('[data-m="q"]').textContent = c.dataset.q;
  root.querySelector("[data-tool-t]").textContent = c.dataset.tool;
  root.querySelector('[data-m="a"]').innerHTML = c.innerHTML;
  root.querySelectorAll(".msg, .tool").forEach((x) => x.classList.add("is-on"));
  root.querySelector(".tool").classList.add("is-done");
};
if (gpt) fillGpt(gpt, gpt.querySelector("template[data-conv]").content.children[0]);
if (gpt) demo(gpt, async ({ $, click, wait, type }) => {
  const convs = [...$("template[data-conv]").content.children];
  const q = $('[data-m="q"]'), tool = $('[data-m="tool"]'), a = $('[data-m="a"]'), input = $("[data-gpt-in]");
  await wait(3500);
  for (const c of convs) {
    [q, tool, a].forEach((x) => x.classList.remove("is-on", "is-done"));
    await click(input); await type(input, c.dataset.q); await click($("[data-send]"));
    input.textContent = "Message ChatGPT"; input.classList.remove("is-typed");
    q.textContent = c.dataset.q; q.classList.add("is-on"); await wait(600);
    $("[data-tool-t]").textContent = "Reading getmatics…"; tool.classList.add("is-on"); await wait(1400);
    $("[data-tool-t]").textContent = c.dataset.tool; tool.classList.add("is-done"); await wait(400);
    a.innerHTML = c.innerHTML; a.classList.add("is-on"); await wait(5200);
  }
});

// agency: filter to who needs attention, open one
const ag = document.querySelector('[data-demo="agency"]');
if (ag) demo(ag, async ({ $, $$, click, wait }) => {
  const f = (k) => $(`[data-f="${k}"]`);
  await wait(800);
  await click(f("bad")); f("bad").classList.add("is-on"); f("all").classList.remove("is-on");
  $$("[data-s]").forEach((r) => r.classList.toggle("is-dim", r.dataset.s !== "bad")); await wait(1400);
  const row = $("[data-open]"); await click(row); row.classList.add("is-on"); $("[data-detail]").classList.add("is-on"); await wait(4200);
  await click(f("all")); f("all").classList.add("is-on"); f("bad").classList.remove("is-on");
  row.classList.remove("is-on"); $("[data-detail]").classList.remove("is-on");
  $$("[data-s]").forEach((r) => r.classList.remove("is-dim")); await wait(2200);
});
