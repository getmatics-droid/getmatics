// Motion for every page, built on Motion (motion.dev). The effects follow well-known React Bits
// components (split and blurred headline, spotlight cards, count up, animated list, scroll stack)
// but run on plain HTML, so the pages stay readable without scripts.
import { animate, inView, scroll, stagger } from "motion";

const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = <T extends HTMLElement = HTMLElement>(s: string, r: ParentNode = document) => r.querySelector<T>(s);
const $$ = <T extends HTMLElement = HTMLElement>(s: string, r: ParentNode = document) => [...r.querySelectorAll<T>(s)];
const ease = [0.2, 0.7, 0.2, 1] as const;
(window as any).gmReady = true;

/* ---- header menus ---- */
const top = $("[data-top]")!, menu = $("[data-menu]")!, burger = $("[data-burger]")!, scrim = $("[data-scrim]")!;
const wide = matchMedia("(min-width: 1024px)");
const drops = $$("[data-drop]");
let timer = 0;
const open = (d: HTMLElement | null) => {
  drops.forEach((x) => {
    x.classList.toggle("is-open", x === d);
    x.querySelector("button")!.setAttribute("aria-expanded", String(x === d));
  });
  const on = !!d || menu.classList.contains("is-on");
  top.classList.toggle("is-open", on);
  scrim.classList.toggle("is-on", !!d && wide.matches);
};
drops.forEach((d) => {
  const b = d.querySelector("button")!;
  let byHover = 0;
  b.addEventListener("click", () => {
    // a mouse opens the menu on the way to the button, so its click must not close it again
    if (d.classList.contains("is-open") && Date.now() - byHover < 400) return;
    open(d.classList.contains("is-open") ? null : d);
  });
  d.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse" && wide.matches) { clearTimeout(timer); if (!d.classList.contains("is-open")) byHover = Date.now(); open(d); } });
  d.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse" && wide.matches) timer = window.setTimeout(() => open(null), 180); });
  d.addEventListener("focusout", (e) => { if (wide.matches && e.relatedTarget && !d.contains(e.relatedTarget as Node)) open(null); });
});
const drawer = (on: boolean) => { menu.classList.toggle("is-on", on); burger.setAttribute("aria-expanded", String(on)); document.body.style.overflow = on ? "hidden" : ""; open(null); };
burger.addEventListener("click", () => drawer(!menu.classList.contains("is-on")));
addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const d = drops.find((x) => x.classList.contains("is-open"));
  if (d) { open(null); d.querySelector("button")!.focus(); } else if (menu.classList.contains("is-on")) { drawer(false); burger.focus(); }
});
scrim.addEventListener("click", () => open(null));
wide.addEventListener("change", () => drawer(false));
const stuck = () => top.classList.toggle("is-stuck", scrollY > 8);
addEventListener("scroll", stuck, { passive: true }); stuck();

/* ---- numbers count up from zero when they come into view ---- */
export function count(el: HTMLElement, dur = 1.4) {
  const to = Number(el.dataset.count), pre = el.dataset.pre ?? "", post = el.dataset.post ?? "";
  const put = (v: number) => { el.textContent = pre + Math.round(v).toLocaleString("en-US") + post; };
  if (still) return put(to);
  animate(0, to, { duration: dur, ease, onUpdate: put });
}

if (still) {
  $$("[data-rise], [data-hero-in], [data-words]").forEach((e) => { e.style.opacity = "1"; });
} else {
  /* headline: words come in one after the other out of a blur */
  $$("h1[data-words]").forEach((h) => {
    const split = (n: Node) => {
      [...n.childNodes].forEach((c) => {
        if (c.nodeType !== 3) return split(c);
        const f = document.createDocumentFragment();
        c.textContent!.split(/(\s+)/).forEach((w) => {
          if (!w.trim()) return f.append(w);
          const s = document.createElement("span"); s.className = "w"; s.textContent = w; s.style.opacity = "0"; f.append(s);
        });
        c.replaceWith(f);
      });
    };
    split(h); h.classList.add("is-split");
    animate(h.querySelectorAll(".w"), { opacity: [0, 1], y: [22, 0], filter: ["blur(10px)", "blur(0px)"] }, { duration: 0.75, delay: stagger(0.055), ease });
  });
  const ins = $$("[data-hero-in]");
  if (ins.length) animate(ins, { opacity: [0, 1], y: [18, 0] }, { duration: 0.8, delay: stagger(0.12, { startDelay: 0.4 }), ease });

  /* sections rise; siblings follow each other */
  $$("[data-rise]").forEach((el) => {
    const i = [...el.parentElement!.children].filter((c) => c.hasAttribute("data-rise")).indexOf(el);
    inView(el, () => { animate(el, { opacity: [0, 1], y: [28, 0] }, { duration: 0.8, delay: Math.min(i, 5) * 0.08, ease }).then(() => { el.style.transform = ""; }); }, { margin: "0px 0px -8% 0px" });
  });

  /* inside the product pictures: bars grow, lists fill in, lines draw */
  $$(".mk").forEach((m) => {
    const grow = $$("[data-grow]", m), up = $$("[data-up]", m), list = $$("[data-list] > *", m), line = $$(".tr__l", m);
    grow.forEach((g) => { g.style.transformOrigin = "0 50%"; g.style.transform = "scaleX(0)"; });
    up.forEach((g) => { g.style.transform = "scaleY(0)"; });
    list.forEach((g) => { g.style.opacity = "0"; });
    inView(m, () => {
      if (grow.length) animate(grow, { scaleX: [0, 1] }, { duration: 0.9, delay: stagger(0.12, { startDelay: 0.2 }), ease });
      if (up.length) animate(up, { scaleY: [0, 1] }, { duration: 0.7, delay: stagger(0.025, { startDelay: 0.2 }), ease });
      if (list.length) animate(list, { opacity: [0, 1], x: [-14, 0] }, { duration: 0.5, delay: stagger(0.11, { startDelay: 0.2 }), ease });
      if (line.length) animate(line, { pathLength: [0, 1] }, { duration: 1.6, ease });
    }, { amount: 0.3 });
  });

  /* stacked panels: each one shrinks a little as the next slides over it */
  const stk = $$(".stk");
  if (stk.length && matchMedia("(min-width: 900px) and (min-height: 641px)").matches)
    stk.slice(0, -1).forEach((s, i) => scroll(animate(s, { scale: [1, 0.94 + i * 0.012] }, { ease: "linear" }), { target: stk[i + 1], offset: ["start end", "start 120px"] }));
}
$$(".facts [data-count]").forEach((el) => inView(el, () => count(el)));

/* cards: a soft light follows the pointer */
$$(".pc, a.card").forEach((c) => c.addEventListener("pointermove", (e) => {
  const r = c.getBoundingClientRect();
  c.style.setProperty("--x", `${e.clientX - r.left}px`); c.style.setProperty("--y", `${e.clientY - r.top}px`);
}));

/* the floating "Add to Claude or ChatGPT" button */
const add = $("[data-add]")!, panel = add.querySelector("details")!;
$("[data-add-close]")!.addEventListener("click", () => {
  add.hidden = true;
  try { localStorage.setItem("gm-add-closed", String(Date.now())); } catch { /* storage blocked: it is back on the next page */ }
});
document.addEventListener("click", (e) => { if (!add.contains(e.target as Node)) panel.open = false; });
add.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !panel.open) return;
  e.stopPropagation(); panel.open = false; panel.querySelector("summary")!.focus();
});
