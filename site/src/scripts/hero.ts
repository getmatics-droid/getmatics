// Home hero: the dashboard tilts flat while you scroll, and three views take turns.
import { animate, scroll, stagger } from "motion";
import { count } from "./site";

const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const stage = document.querySelector<HTMLElement>("[data-stage]")!;
const dash = stage.querySelector<HTMLElement>("[data-dash]")!;
const views = [...stage.querySelectorAll<HTMLElement>("[data-view]")];
const rail = [...stage.querySelectorAll<HTMLElement>("[data-rail]")];
const dots = [...stage.querySelectorAll<HTMLButtonElement>("[data-dots] button:not([data-pause])")];
const pause = stage.querySelector<HTMLButtonElement>("[data-pause]")!;
const HOLD = 7000;
let at = 0, spent = 0, last = 0, paused = still, seen = false, over = false, typing = 0;

function type() {
  const el = views[0].querySelector<HTMLElement>("[data-type]")!, text = el.dataset.type!;
  clearInterval(typing);
  if (still) return;
  let n = 0; el.textContent = "\u200b"; el.classList.add("is-typing");
  typing = window.setInterval(() => { el.textContent = text.slice(0, ++n); if (n >= text.length) clearInterval(typing); }, 42);
}
function enter(i: number) {
  if (still) return;
  const v = views[i];
  if (i === 0) {
    v.querySelectorAll<HTMLElement>("[data-count]").forEach((e) => count(e, 1.1)); type();
    animate(v.querySelectorAll(".hb u"), { scaleX: [0, 1], originX: 0 } as any, { duration: 0.8, delay: stagger(0.08) });
    animate(v.querySelectorAll(".ac__l"), { pathLength: [0, 1] }, { duration: 1.4 });
  } else {
    animate(v.querySelectorAll(i === 1 ? ".v2__q, .v2__h, .v2__a p:not(.v2__h), .v2 tr" : ".rp__two li, .rp__k > div"), { opacity: [0, 1], y: [10, 0] }, { duration: 0.5, delay: stagger(0.09, { startDelay: 0.2 }) });
    if (i === 2) animate(v.querySelectorAll(".rp__b i"), { scaleY: [0, 1] }, { duration: 0.6, delay: stagger(0.02, { startDelay: 0.3 }) });
  }
}
function show(i: number) {
  at = i; spent = 0;
  views.forEach((v, k) => v.classList.toggle("is-on", k === i));
  rail.forEach((r) => r.classList.toggle("is-on", r.dataset.rail === String(i)));
  dots.forEach((d, k) => d.setAttribute("aria-pressed", String(k === i)));
  enter(i);
}
const setPaused = (p: boolean) => { paused = p; pause.classList.toggle("is-paused", p); pause.setAttribute("aria-label", p ? "Play" : "Pause"); };
dots.forEach((d, i) => d.addEventListener("click", () => { show(i); setPaused(true); }));
pause.addEventListener("click", () => setPaused(!paused));
if (still) setPaused(true);
dash.addEventListener("pointerenter", () => { over = true; }); dash.addEventListener("pointerleave", () => { over = false; });
new IntersectionObserver(([e]) => { if (e.isIntersecting && !seen) enter(at); seen = e.isIntersecting; }, { threshold: 0.15 }).observe(dash);
requestAnimationFrame(function tick(t) {
  const dt = Math.min(t - last, 100); last = t;
  if (seen && !paused && !over && !document.hidden) { spent += dt; if (spent > HOLD) show((at + 1) % views.length); }
  dots[at].style.setProperty("--p", paused ? "100%" : `${(spent / HOLD) * 100}%`);
  requestAnimationFrame(tick);
});
if (!still) {
  animate(stage, { opacity: [0, 1], y: [50, 0] }, { duration: 1, delay: 0.35, ease: [0.2, 0.7, 0.2, 1] });
  if (innerWidth > 899) scroll(animate(dash, { rotateX: [9, 0], scale: [0.965, 1] }, { ease: "linear" }), { target: stage, offset: ["start end", "start 25%"] });
}
