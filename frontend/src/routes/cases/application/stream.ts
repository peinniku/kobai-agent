import { useSyncExternalStore } from "react";

/** 1 つの欄の、いま見せている文章。 */
export type LiveSection = {
  text: string; // 見せている文章（書きかけの根拠の番号は含めない）
  tail: number; // 最後の何文字を、まだ乾いていないインクのように薄く描くか
  caret: boolean; // この欄でキャレットを見せる（いま書いている欄）
  waiting: boolean; // 見せ終わって、次の文章が届くのを待っている
};

const TAIL = 14;
const MIN_CPS = 90; // 目で追える、いちばん遅い速さ（字/秒）
const RATE_WINDOW_S = 1.2; // 届く速さは、直近この秒数で測る
const CATCH_UP_S = 0.9; // 遅れは、この秒数で取り戻す

/**
 * エージェントが流してくる欄ごとの文章を、1 本の流れとして見せる。
 *
 * - 届き方がまとまっていても（数十文字ずつ・間をおいて）、表示は 1 コマずつ一定の速さで進む。
 *   速さは「直近に届いている速さ」に合わせ、遅れた分だけ少し速める。最後の数文字が這うように遅くならない。
 * - 欄は届いた順に 1 つずつ書く。前の欄を書き終えるまで、次の欄は始めない（キャレットは常に 1 つ）。
 * - 根拠の番号 [[F3]] は、閉じてから一度に出す。
 * - 欄ごとに購読するので、届くたびに案件の画面全体を描き直さない。
 */
export class LiveText {
  private target = new Map<string, string>();
  private shown = new Map<string, number>();
  private order: string[] = [];
  private arrivals: [number, number][] = []; // [時刻 ms, 文字数]
  private snaps = new Map<string, LiveSection>();
  private subs = new Set<() => void>();
  private raf = 0;
  private last = 0;
  private budget = 0;
  private finished = false;
  private drainWaiters: (() => void)[] = [];
  cursor: string | null = null;

  append(key: string, text: string) {
    if (!this.target.has(key)) {
      this.order.push(key);
      this.shown.set(key, 0);
    }
    this.target.set(key, (this.target.get(key) ?? "") + text);
    this.arrivals.push([performance.now(), text.length]);
    this.kick();
  }

  /** 流れが終わった。見せ終わったら解決する */
  drain(): Promise<void> {
    this.finished = true;
    if (this.backlog() === 0) {
      this.snapshot();
      this.emit();
      return Promise.resolve();
    }
    this.kick();
    return new Promise((r) => this.drainWaiters.push(r));
  }

  reset() {
    cancelAnimationFrame(this.raf);
    this.raf = 0;
    this.target.clear();
    this.shown.clear();
    this.order = [];
    this.arrivals = [];
    this.snaps.clear();
    this.budget = 0;
    this.finished = false;
    this.cursor = null;
    this.drainWaiters.splice(0).forEach((r) => r());
    this.emit();
  }

  get = (key: string): LiveSection | undefined => this.snaps.get(key);
  getCursor = (): string | null => this.cursor;
  subscribe = (f: () => void) => {
    this.subs.add(f);
    return () => this.subs.delete(f);
  };

  private backlog() {
    let n = 0;
    for (const k of this.order) n += this.target.get(k)!.length - this.shown.get(k)!;
    return n;
  }
  private emit() {
    this.subs.forEach((f) => f());
  }
  private kick() {
    if (this.raf) return;
    this.last = performance.now();
    this.raf = requestAnimationFrame(this.frame);
  }

  private frame = (now: number) => {
    this.raf = 0;
    const dt = Math.min(0.05, Math.max(0, now - this.last) / 1000);
    this.last = now;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.arrivals = this.arrivals.filter(([t]) => now - t < RATE_WINDOW_S * 1000);
    const rate = this.arrivals.reduce((a, [, n]) => a + n, 0) / RATE_WINDOW_S;
    const backlog = this.backlog();
    const speed = Math.max(MIN_CPS, rate, backlog / CATCH_UP_S);
    this.budget += reduce ? backlog : speed * dt;

    // 届いた順に、前の欄を書き終えてから次の欄へ
    let step = Math.floor(this.budget);
    this.budget -= step;
    for (const k of this.order) {
      const room = this.target.get(k)!.length - this.shown.get(k)!;
      if (room <= 0) continue;
      const take = Math.min(room, step);
      this.shown.set(k, this.shown.get(k)! + take);
      step -= take;
      this.cursor = k;
      if (take < room) break;
    }
    if (step > 0) this.budget = 0; // 追いついたら余りを持ち越さない（次が届いたときに一気に出ない）
    this.snapshot();
    this.emit();

    if (this.backlog() > 0) this.raf = requestAnimationFrame(this.frame);
    else if (this.finished) this.drainWaiters.splice(0).forEach((r) => r());
  };

  private snapshot() {
    const waiting = this.backlog() === 0;
    // まだ順番の来ていない欄は、流れの表示を持たない（今の本文のまま見せる）
    const upto = this.cursor ? this.order.indexOf(this.cursor) : -1;
    for (const k of this.order.slice(0, upto + 1)) {
      const full = this.target.get(k)!;
      let cut = this.shown.get(k)!;
      const head = full.slice(0, cut);
      // 書きかけの番号（「[[F」「[[F1」「[」）は閉じるまで待つ
      const open = head.lastIndexOf("[[");
      if (open >= 0 && head.indexOf("]]", open) < 0) cut = open;
      else if (head.endsWith("[")) cut -= 1;
      const text = full.slice(0, cut);
      const close = text.lastIndexOf("]]");
      const writing = k === this.cursor && !(this.finished && waiting);
      const tail = writing && !waiting ? Math.min(TAIL, text.length - (close >= 0 ? close + 2 : 0)) : 0;
      const prev = this.snaps.get(k);
      if (!prev || prev.text !== text || prev.tail !== tail || prev.caret !== writing || prev.waiting !== (writing && waiting)) {
        this.snaps.set(k, { text, tail, caret: writing, waiting: writing && waiting });
      }
    }
  }
}

const none = () => () => {};
/** 欄の、いま見せている文章（流れていなければ undefined） */
export function useLiveSection(live: LiveText | null, key: string): LiveSection | undefined {
  return useSyncExternalStore(live ? live.subscribe : none, () => live?.get(key));
}
/** いま書いている欄 */
export function useLiveCursor(live: LiveText | null): string | null {
  return useSyncExternalStore(live ? live.subscribe : none, () => live?.getCursor() ?? null);
}
