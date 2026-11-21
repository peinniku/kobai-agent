import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Download, LoaderCircle } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";
import { FADE_RIGHT, useMoreToRight } from "@/lib/overflow";
import { openOriginal, usePageImage } from "./actions";
import { type DocView, type Extraction, type Segment, formatLabel } from "./model";

type Doc = Extraction["document"];

/**
 * 原本を、形に近い見た目で見せる。選んだ値の出所（active）をハイライトして、そこまで送る。
 * PDF はページの上に行を元の位置で置き、Excel・CSV は表、メールは本文、Word・HTML は段落で見せる。
 * スキャンは画像のまま（出所の位置は分からないので、引用は右の欄で見比べる）。
 */
export function OriginalView({ doc, active }: { doc: Doc; active: Segment | undefined }) {
  const view = useQuery(q.documentView(doc.id));
  const [opening, setOpening] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);
  const viewable = doc.media_type === "application/pdf" || doc.media_type.startsWith("image/");

  return (
    <section aria-label="原本" className="flex min-h-0 flex-col overflow-hidden rounded-xl bg-panel shadow-card">
      <header className="flex items-center gap-3 border-b border-line px-4 py-2.5">
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium text-ink">{doc.filename}</div>
          <div className="text-xs text-ink-3">
            {formatLabel(doc.format, doc.filename)}・{Math.max(1, Math.round(doc.size / 1024))} KB
          </div>
        </div>
        <Button
          size="sm"
          variant="ghost"
          disabled={opening}
          onClick={async () => {
            setOpening(true);
            setOpenError(null);
            try {
              await openOriginal(doc);
            } catch (e) {
              setOpenError(e instanceof Error ? e.message : "原本を開けませんでした");
            } finally {
              setOpening(false);
            }
          }}
        >
          {opening ? (
            <LoaderCircle className="size-3.5 animate-spin" />
          ) : viewable ? (
            <ExternalLink className="size-3.5" />
          ) : (
            <Download className="size-3.5" />
          )}
          {viewable ? "原本を開く" : "原本を保存"}
        </Button>
      </header>
      {openError && <p className="px-4 pt-2 text-xs text-fail-ink">{openError}</p>}
      <div className="min-h-0 flex-1 overflow-auto bg-panel-2 p-4">
        {view.isPending ? (
          <Skeleton className="aspect-[210/297] w-full rounded-md" />
        ) : view.isError ? (
          <ErrorState error={view.error} onRetry={() => view.refetch()} />
        ) : (
          <Body doc={doc} view={view.data} active={active} />
        )}
      </div>
    </section>
  );
}

function Body({ doc, view, active }: { doc: Doc; view: DocView; active: Segment | undefined }) {
  if (view.kind === "unsupported") {
    return <p className="p-2 text-sm text-ink-2">{view.error ?? "この形式は画面に表示できません。"}原本を保存して開いてください。</p>;
  }
  if (view.kind === "image") {
    return (
      <div className="space-y-3">
        <p className="text-xs text-ink-3">スキャンの原本です。読み取った値の引用を、右の欄で見比べてください。</p>
        {Array.from({ length: view.pages }, (_, i) => (
          <PageImage key={i} documentId={doc.id} page={i + 1} />
        ))}
      </div>
    );
  }
  switch (view.format) {
    case "pdf":
      return <PdfPages segments={view.segments} active={active} />;
    case "xlsx":
      return <SheetGrid segments={view.segments} active={active} />;
    case "csv":
      return <CsvGrid segments={view.segments} active={active} />;
    case "eml":
      return <Mail segments={view.segments} active={active} />;
    default:
      return <Flow segments={view.segments} active={active} />;
  }
}

/** 選ばれた片へ送り、ハイライトする。 */
function useFocus(active: Segment | undefined) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!active) return;
    const el = box.current?.querySelector<HTMLElement>(`[data-loc="${CSS.escape(active.loc)}"]`);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el?.scrollIntoView({ block: "center", inline: "nearest", behavior: reduce ? "auto" : "smooth" });
  }, [active]);
  return box;
}

// 原本は白い紙なので、テーマに依らず紙の上で見える藍で囲む
const HIT = "bg-[#e3eaff] ring-2 ring-[#2f5bd3]/75 text-[#101a3a]";

function Mark({ seg, active, className, children, style }: {
  seg: Segment;
  active: Segment | undefined;
  className?: string;
  children?: ReactNode;
  style?: React.CSSProperties;
}) {
  const hit = active?.loc === seg.loc;
  return (
    <span
      data-loc={seg.loc}
      aria-current={hit || undefined}
      style={style}
      className={cx("rounded-[3px] transition-[background-color,box-shadow] duration-200", hit && HIT, className)}
    >
      {children ?? seg.text}
    </span>
  );
}

// ---- PDF：行を元の位置に置いたページ ----------------------------------------------------

const ZOOMS = [1, 1.5, 2] as const;

function PdfPages({ segments, active }: { segments: Segment[]; active: Segment | undefined }) {
  const box = useFocus(active);
  const pages = [...new Set(segments.map((s) => s.page ?? 1))];
  // 紙の幅に合わせると文字が小さいので、拡大して原本の文字そのものを読めるように（拡大中は縦横に送れる）
  // 見積の PDF は文字が小さいので、1.5 倍から始める（横に送れる）
  const [zoom, setZoom] = useState<(typeof ZOOMS)[number]>(1.5);
  const pdfMore = useMoreToRight(box, [zoom]);
  return (
    <div>
      <div className="sticky top-0 z-[2] mb-2 flex justify-end">
        <div role="group" aria-label="原本の拡大" className="inline-flex rounded-lg bg-panel p-0.5 text-xs shadow-card ring-1 ring-line">
          {ZOOMS.map((z) => (
            <button
              key={z}
              type="button"
              aria-pressed={zoom === z}
              onClick={() => setZoom(z)}
              className={cx("num h-6 rounded-md px-2 transition-colors duration-150", zoom === z ? "bg-sunken font-medium text-ink" : "text-ink-3 hover:text-ink")}
            >
              {z * 100}%
            </button>
          ))}
        </div>
      </div>
    <div ref={box} className={cx("space-y-4 overflow-x-auto pb-1", pdfMore && FADE_RIGHT)}>
      {pages.map((p) => (
        <div
          key={p}
          className="relative mx-auto aspect-[210/297] overflow-hidden rounded-sm bg-white text-[#1b1b1b] shadow-[0_1px_3px_rgb(20_24_36/0.12),0_8px_24px_-12px_rgb(20_24_36/0.18)] [container-type:inline-size]"
          style={zoom === 1 ? { width: "100%", maxWidth: 640 } : { width: 640 * zoom }}
          aria-label={`${p} ページ`}
        >
          {segments
            .filter((s) => (s.page ?? 1) === p && s.bbox)
            .map((s) => {
              const [x0 = 0, top = 0, , bottom = 0] = s.bbox!;
              return (
                <Mark
                  key={s.loc}
                  seg={s}
                  active={active}
                  className="absolute -mx-0.5 px-0.5 leading-none whitespace-nowrap"
                  style={{
                    left: `${x0 * 100}%`,
                    top: `${top * 100}%`,
                    fontSize: `${Math.min(3.4, (bottom - top) * 141.4 * 0.86)}cqw`,
                  }}
                />
              );
            })}
        </div>
      ))}
    </div>
    </div>
  );
}

// ---- Excel：列の記号と行番号の付いた表 ----------------------------------------------------

const colIndex = (letters: string) => [...letters].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0);
const colName = (i: number): string => (i <= 0 ? "" : colName(Math.floor((i - 1) / 26)) + String.fromCharCode(65 + ((i - 1) % 26)));

function SheetGrid({ segments, active }: { segments: Segment[]; active: Segment | undefined }) {
  const box = useFocus(active);
  const sheets = new Map<string, { row: number; col: number; seg: Segment }[]>();
  for (const s of segments) {
    const m = /^(.*)!([A-Z]+)(\d+)$/.exec(s.loc);
    if (!m) continue;
    const list = sheets.get(m[1]!) ?? [];
    list.push({ row: Number(m[3]), col: colIndex(m[2]!), seg: s });
    sheets.set(m[1]!, list);
  }
  return (
    <div ref={box} className="space-y-5">
      {[...sheets].map(([name, cells]) => (
        <Grid key={name} caption={name} cells={cells} active={active} />
      ))}
    </div>
  );
}

function Grid({ caption, cells, active, headerless }: {
  caption?: string;
  cells: { row: number; col: number; seg: Segment; text?: string }[];
  active: Segment | undefined;
  headerless?: boolean;
}) {
  // 列が収まらないときは右端を薄くして、横に送れると示す
  const scroll = useRef<HTMLDivElement>(null);
  const more = useMoreToRight(scroll, [cells.length]);
  const maxCol = Math.max(...cells.map((c) => c.col));
  const rows = [...new Set(cells.map((c) => c.row))].sort((a, b) => a - b);
  const at = new Map(cells.map((c) => [`${c.row}:${c.col}`, c]));
  return (
    <div>
      {caption && <div className="mb-1.5 text-xs font-medium text-ink-2">シート「{caption}」</div>}
      <div ref={scroll} className={cx("overflow-x-auto rounded-md bg-white text-[#1b1b1b] shadow-[0_1px_3px_rgb(20_24_36/0.12)]", more && FADE_RIGHT)}>
        {/* Excel と同じく列幅は固定で、長い文字は右の空いたセルへはみ出して見せる */}
        <table className="num table-fixed border-collapse text-[12.5px] leading-5" style={{ width: `${2.25 + maxCol * 6.5}rem` }}>
          <colgroup>
            <col style={{ width: "2.25rem" }} />
            {Array.from({ length: maxCol }, (_, i) => (
              <col key={i} style={{ width: "6.5rem" }} />
            ))}
          </colgroup>
          {!headerless && (
            <thead>
              <tr className="bg-[#f1f3f6] text-[11px] text-[#6b7180]">
                <th className="w-9 border border-[#e3e6eb]">
                  <span className="sr-only">行</span>
                </th>
                {Array.from({ length: maxCol }, (_, i) => (
                  <th key={i} className="border border-[#e3e6eb] px-1 font-normal">
                    {colName(i + 1)}
                  </th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {rows.map((r) => (
              <tr key={r}>
                <th className="border border-[#e3e6eb] bg-[#f1f3f6] px-1.5 text-right text-[11px] font-normal text-[#6b7180]">{r}</th>
                {Array.from({ length: maxCol }, (_, i) => {
                  const c = at.get(`${r}:${i + 1}`);
                  const numeric = c && /^[-¥$US]*[\d,.]+[-円]?$/.test(c.text ?? c.seg.text);
                  // 右のセルが空いていれば、Excel と同じく文字をはみ出させる。埋まっていれば切る
                  const spill = !at.has(`${r}:${i + 2}`);
                  return (
                    <td
                      key={i}
                      title={c && !spill ? (c.text ?? c.seg.text) : undefined}
                      className={cx(
                        "border border-[#e3e6eb] px-1.5 py-0.5 whitespace-nowrap",
                        spill ? "overflow-visible" : "overflow-hidden text-ellipsis",
                        numeric && "text-right",
                      )}
                    >
                      {c && (
                        <Mark seg={c.seg} active={active} className={cx("-mx-1 px-1", spill && "relative z-[1] bg-white")}>
                          {c.text ?? c.seg.text}
                        </Mark>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** CSV：1 行が 1 片（「a | b | c」）。列に分けて表にし、ハイライトは行ごと。 */
function CsvGrid({ segments, active }: { segments: Segment[]; active: Segment | undefined }) {
  const box = useFocus(active);
  const cells = segments.flatMap((s) => {
    const row = Number(s.loc.replace(/^R/, ""));
    return s.text.split(" | ").map((text, i) => ({ row, col: i + 1, seg: s, text }));
  });
  return (
    <div ref={box}>
      <Grid cells={cells} active={active} headerless />
    </div>
  );
}

// ---- メール・文書 ------------------------------------------------------------------------

function Mail({ segments, active }: { segments: Segment[]; active: Segment | undefined }) {
  const box = useFocus(active);
  const head = segments.filter((s) => s.loc.startsWith("H:"));
  const body = segments.filter((s) => !s.loc.startsWith("H:"));
  return (
    <div ref={box} className="mx-auto max-w-[640px] rounded-md bg-white text-[#1b1b1b] shadow-[0_1px_3px_rgb(20_24_36/0.12)]">
      <dl className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 gap-y-1 border-b border-[#e3e6eb] px-5 py-3 text-[12.5px]">
        {head.map((s) => (
          <div key={s.loc} className="contents">
            <dt className="text-[#6b7180]">{s.loc.slice(2)}</dt>
            <dd className="min-w-0 break-words">
              <Mark seg={s} active={active} />
            </dd>
          </div>
        ))}
      </dl>
      <div className="px-5 py-4 text-[13px] leading-6">
        {body.map((s) => (
          <div key={s.loc} className="min-h-6 whitespace-pre-wrap">
            <Mark seg={s} active={active} className="-mx-0.5 px-0.5" />
          </div>
        ))}
      </div>
    </div>
  );
}

function Flow({ segments, active }: { segments: Segment[]; active: Segment | undefined }) {
  const box = useFocus(active);
  // 表の行（「表1 R2」）は、表ごとに列数をそろえる。空のセルを落とした短い行（小計など）は右に寄せる
  const width = new Map<string, number>();
  for (const s of segments) {
    const t = /^(表\d+) R\d+$/.exec(s.loc)?.[1];
    if (t) width.set(t, Math.max(width.get(t) ?? 0, s.text.split(" | ").length));
  }
  return (
    <div ref={box} className="mx-auto max-w-[640px] space-y-1.5 rounded-md bg-white px-6 py-5 text-[13px] leading-6 text-[#1b1b1b] shadow-[0_1px_3px_rgb(20_24_36/0.12)]">
      {segments.map((s) => {
        const table = /^(表\d+) R\d+$/.exec(s.loc)?.[1];
        if (!table && !s.text.includes(" | ")) {
          return (
            <p key={s.loc}>
              <Mark seg={s} active={active} className="-mx-0.5 px-0.5" />
            </p>
          );
        }
        const cells = s.text.split(" | ");
        const n = table ? (width.get(table) ?? cells.length) : cells.length;
        const hit = active?.loc === s.loc;
        return (
          <div
            key={s.loc}
            data-loc={s.loc}
            className={cx(
              "grid gap-2 rounded-[3px] border-b border-[#e3e6eb] px-1 py-1 text-[12.5px] transition-[background-color,box-shadow] duration-200",
              hit && HIT,
            )}
            style={{ gridTemplateColumns: `2.4fr repeat(${Math.max(0, n - 1)}, minmax(0, 1fr))` }}
          >
            {cells.map((t, i) => (
              <span
                key={i}
                className={cx("min-w-0", /^[\d,.円¥-]+$/.test(t) && "num text-right")}
                style={i === 0 ? { gridColumnStart: n - cells.length + 1 } : undefined}
              >
                {t}
              </span>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function PageImage({ documentId, page }: { documentId: number; page: number }) {
  const src = usePageImage(documentId, page);
  return src ? (
    <img src={src} alt={`原本 ${page} ページ`} className="mx-auto w-full max-w-[720px] rounded-sm shadow-[0_1px_3px_rgb(20_24_36/0.12)]" />
  ) : (
    <Skeleton className="mx-auto aspect-[210/297] w-full max-w-[720px] rounded-sm" />
  );
}
