import { useQuery } from "@tanstack/react-query";
import { CalendarClock, ChevronRight, Clock3, type LucideIcon, MailPlus, Package, Wallet } from "lucide-react";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { startTransition, useDeferredValue, useEffect, useRef, useState, ViewTransition } from "react";
import type { Schemas } from "@/api/client";
import { useCrumbs } from "@/components/shell/crumbs";
import { describeEvent } from "@/lib/events";
import { StatusBadge } from "@/components/ui/Badge";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { dueLabel, formatDateLong, formatDateShort, formatDateTime, formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";
import { useAuth } from "@/lib/auth";
import { useToday } from "@/lib/today";
import { cx } from "@/lib/cx";
import { AdminActions } from "./AdminActions";
import { ApplicationPane } from "./application/ApplicationPane";
import { useApplicationSession } from "./application/useApplicationSession";
import { CaseNo, DueText, isOpen } from "./common";
import { QuoteTable } from "./compare/QuoteTable";
import { Recommendation } from "./compare/Recommendation";
import { canChart, TradeoffChart } from "./compare/TradeoffChart";
import { QuoteInbox } from "./quotes/QuoteInbox";
import { ActionBar, stageOf, Stepper } from "./workspace/ActionBar";
import { CompactCompare } from "./workspace/CompactCompare";
import { HighlightProvider } from "./workspace/highlight";
import { MailPane } from "./mail/MailPane";
import { RfqCandidates } from "./mail/RfqCandidates";
import { useRfq } from "./mail/useRfq";
import { useWorkTimer } from "@/lib/worktime";
import { useMedia, WIDE_QUERY } from "@/lib/media";
import { useInquiry } from "./mail/useInquiry";
import { InquiryResults } from "./mail/InquiryResults";
import type { Composer } from "./mail/MailPane";

type CaseDetail = Schemas["CaseDetailOut"];



// 折り返す幅（スマホ）では区切り点を出さない。行末に点だけ残るのを防ぐ
const Dot = () => <span aria-hidden className="hidden size-[3px] rounded-full bg-line-2 sm:block" />;

function Fact({ icon: Icon, label, value, sub }: { icon: LucideIcon; label: string; value: string; sub?: string }) {
  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-4 px-3.5 py-3 sm:block sm:rounded-lg sm:bg-panel-2">
      <dt className="flex items-center gap-1.5 text-xs text-ink-3">
        <Icon className="size-3.5 shrink-0" aria-hidden />
        {label}
      </dt>
      <dd className="num text-right text-base font-semibold text-ink sm:mt-1 sm:text-left">{value}</dd>
      {sub && <dd className="col-start-2 truncate text-right text-xs text-ink-2 sm:text-left">{sub}</dd>}
    </div>
  );
}

const EXPANDED_KEY = "kobai.workspace.expanded";
function readExpanded(): boolean {
  try {
    return localStorage.getItem(EXPANDED_KEY) === "1";
  } catch {
    return false;
  }
}

/** 案件ワークスペース：比較・選定（左）と申請書（右に固定）を 1 画面で。下の操作バーが次にやることを示す。
 *  /cases/{no}/application は、申請書を広げた状態で開く。 */
export function CaseDetailPage({ openApplication = false }: { openApplication?: boolean }) {
  const { caseNo } = useParams({ strict: false }) as { caseNo: string };
  useCrumbs([<Link key="l" to="/cases" className="hover:text-ink">案件</Link>, caseNo], caseNo);
  const today = useToday();
  const detail = useQuery(q.case(caseNo));
  const ev = useQuery(q.evaluation(caseNo));
  const quotes = useQuery(q.quotes(caseNo));
  const session = useApplicationSession(caseNo);
  const { user } = useAuth();
  const navigate = useNavigate();
  const canAct = user?.role === "buyer";
  const [expanded, setExpanded] = useState(() => openApplication || readExpanded());
  const [tabPicked, setTab] = useState<"compare" | "application">(openApplication ? "application" : "compare");
  const [paneTab, setPaneTab] = useState<"application" | "mail">("application");
  const inRfq = ["received", "collecting"].includes(detail.data?.status ?? "") && !ev.data?.recommendation.out_of_scope;
  // 比較・選定に進んだ後でも、仕入先を足して依頼できる（左に候補を開く）
  const [adding, setAdding] = useState(false);
  const addRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!adding) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    addRef.current?.scrollIntoView({ block: "nearest", behavior: reduce ? "auto" : "smooth" });
  }, [adding]);
  const comparing = ["comparing", "inquiring"].includes(detail.data?.status ?? "");
  const rfqMode = inRfq || (adding && comparing);
  const rfq = useRfq(caseNo, inRfq || comparing);
  // 作業時間の実測：最後に操作した領域の工程に数える（領域の外なら、いまの段階の工程）
  const stageNow = stageOf(detail.data?.status ?? "", session.app?.status);
  useWorkTimer(caseNo, stageNow === 1 ? "rfq" : stageNow >= 3 ? "write" : "compare", user?.role === "buyer");
  const inq = useInquiry(caseNo, Boolean(detail.data) && !inRfq && ["comparing", "inquiring"].includes(detail.data?.status ?? ""));
  // スマホ：エージェントが書いている間・案を確かめる間は申請書を見せる
  const tab = session.running || session.proposal ? "application" : tabPicked;
  // 広げる・戻すは遷移として：パネルが今の位置から広がり、比較は右の欄へ退く
  const toggle = () =>
    startTransition(() =>
      setExpanded((x) => {
        try {
          localStorage.setItem(EXPANDED_KEY, x ? "0" : "1");
        } catch {
          /* 保存できなくても動く */
        }
        return !x;
      }),
    );
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "." && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // 画面の骨組み（右がメールか申請書か・広げているか）は、データが替わった後に遷移として切り替える。
  // こうすると、見積が届いた・送ったなどで骨組みが変わるときも、パネルが飛ばずに形を変えて移る
  // 広げた申請書（3 列）は広い画面だけ。スマホ・タブレットでは、いつもの 1 列で見せる
  const isWideScreen = useMedia(WIDE_QUERY);
  const hasQuotesNow = Boolean(ev.data?.quotes.length);
  const paneNow = !(ev.data && !ev.data.recommendation.out_of_scope && (inRfq || hasQuotesNow || rfq.mails.length > 0))
    ? "none"
    : inRfq || !hasQuotesNow || (rfqMode && rfq.drafts) || inq.drafts || (paneTab === "mail" && rfq.mails.length > 0)
      ? "mail"
      : expanded && isWideScreen
        ? "wide"
        : "app";
  const paneMode = useDeferredValue(paneNow);

  if (detail.isPending) {
    return (
      <div role="status" aria-label="読み込み中" className="space-y-5">
        <Skeleton className="h-8 w-80" />
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
          <Skeleton className="h-[60vh] w-full rounded-xl" />
          <Skeleton className="h-[60vh] w-full rounded-xl" />
        </div>
      </div>
    );
  }
  if (detail.isError) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  const c = detail.data;
  const canEditQuotes = user?.role === "admin" || (user?.role === "buyer" && c.buyer?.id === user.id);
  // 発注先の選択と申請書を直せるのは、担当の購買担当が、承認待ち・承認済みでないときだけ
  const canEditCase = canEditQuotes && ["comparing", "drafting", "returned"].includes(c.status);
  const inboxFirst = (quotes.data ?? []).some((r) => r.status === "reading" || r.status === "review");
  const stage = stageOf(c.status, session.app?.status);
  const hasQuotes = Boolean(ev.data?.quotes.length);
  const hasPane = Boolean(ev.data && !ev.data.recommendation.out_of_scope && (inRfq || hasQuotes || rfq.mails.length > 0));
  // 比較できる見積がまだないあいだは、右はメール（届いた返信を見られるように）
  const composer: Composer | null = rfqMode && rfq.drafts
    ? {
        title: "依頼メールの確認", reviewing: rfq.reviewing, error: rfq.error,
        drafts: rfq.drafts.map((d) => ({ ...d, key: d.supplier_code })),
        edit: rfq.editDraft,
        warning: (d) => (rfq.dueChanged && d.edited ? "回答期限を変えました。この下書きは直してあるので残しています。本文の期限を直してください。" : null),
      }
    : inq.drafts
      ? { title: "照会メールの確認", reviewing: inq.reviewing, error: inq.error, drafts: inq.drafts.map((d) => ({ ...d, key: d.quote_key })), edit: inq.editDraft }
      : null;
  const showMail = inRfq || !hasQuotes || Boolean(composer) || (paneTab === "mail" && rfq.mails.length > 0);
  // 押した場所のすぐ下に開き、見える所まで送る（押したのに何も起きないように見せない）
  const addPanel =
    adding && comparing ? (
      <div ref={addRef} className="appear scroll-mt-20">
        <RfqCandidates
          r={rfq}
          onClose={() => {
            setAdding(false);
            rfq.setDrafts(null);
          }}
        />
      </div>
    ) : null;
  const openRequests = comparing ? (rfq.state?.requests ?? []).filter((x) => !x.answered_at && !x.declined) : [];
  const addButton =
    comparing && canEditQuotes && !adding ? (
      <button type="button" onClick={() => setAdding(true)} className="press inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-accent-ink hover:bg-accent-soft">
        <MailPlus className="size-3.5" aria-hidden />
        仕入先に依頼
      </button>
    ) : undefined;
  const toReview = (quotes.data ?? []).filter((r) => r.status === "review");
  const reading = (quotes.data ?? []).filter((r) => r.status === "reading").length;
  const review = canEditQuotes && (toReview.length || reading)
    ? {
        count: toReview.length,
        reading,
        open: () => toReview[0] && void navigate({ to: "/cases/$caseNo/quotes/$key", params: { caseNo: c.case_no, key: toReview[0].key } }),
      }
    : null;
  const wide = paneMode === "wide";
  const mailPane = paneMode === "none" ? showMail : paneMode === "mail";

  const compare = ev.isPending ? (
    <Skeleton className="h-36 w-full rounded-xl" />
  ) : ev.isError ? (
    <ErrorState error={ev.error} onRetry={() => ev.refetch()} />
  ) : (
    <div className="appear space-y-5">
      {/* 読み取り中・確認待ちの原本があれば、次にやることとして一番上に */}
      {inRfq && <RfqCandidates r={rfq} />}

      {inboxFirst && <QuoteInbox caseNo={c.case_no} canEdit={canEditQuotes} action={addButton} />}
      {inboxFirst && addPanel}
      {openRequests.length > 0 && !adding && (
        <p className="flex items-center gap-2 rounded-xl bg-panel px-4 py-2.5 text-sm text-ink-2 shadow-card">
          <Clock3 className="size-4 shrink-0 text-ink-3" aria-hidden />
          見積を依頼中：{openRequests.map((x) => `${x.supplier_name.replace(/(株式会社|合同会社)/g, "")}（期限 ${formatDateShort(x.due_on)}）`).join("、")}。回答が届くと見積の原本に入ります
        </p>
      )}
      <InquiryResults inq={inq} canEdit={canEditQuotes} />
      {(ev.data.quotes.length > 0 || ev.data.recommendation.out_of_scope) && (
        // 推薦が替わった（保留から推薦へ・別の会社へ）ときは、結論のカードを入れ直して替わったことを見せる
        <div key={`${ev.data.recommendation.out_of_scope}|${ev.data.recommendation.hold}|${ev.data.recommendation.quote_id}`} className="reveal">
          <Recommendation ev={ev.data} canAct={canAct} compact={hasPane} />
        </div>
      )}
      {ev.data.quotes.length > 0 ? (
        <QuoteTable ev={ev.data} caseNo={c.case_no} canEdit={canEditCase} />
      ) : (
        !ev.data.recommendation.out_of_scope &&
        !inboxFirst &&
        (inRfq ? (
          <RfqFlow
            sent={(rfq.state?.requests.length ?? 0) > 0}
            late={(rfq.state?.requests ?? []).some((x) => !x.answered_at && !x.declined && x.due_on < today)}
          />
        ) : (
          <Panel title="見積の比較">
            <EmptyState title="見積はまだ届いていません">
              仕入先から見積が届いたら、下の「見積の原本」に入れてください。読み取った値で総調達コストと規程の検査を見比べられます。
            </EmptyState>
          </Panel>
        ))
      )}
      {!inboxFirst && <QuoteInbox caseNo={c.case_no} canEdit={canEditQuotes} action={addButton} />}
      {!inboxFirst && addPanel}
      <RequestSection c={c} today={today} />
    </div>
  );

  return (
    <HighlightProvider>
      <div className="flex min-h-[calc(100dvh-6rem)] flex-col gap-4">
        <header className="flex flex-col gap-3 xl:flex-row xl:items-end xl:justify-between">
          <div className="min-w-0">
            <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink sm:text-2xl">{c.title}</h1>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-ink-2 sm:gap-x-2.5">
              <StatusBadge status={c.status} label={c.status_label} />
              <CaseNo value={c.case_no} />
              <Dot />
              <span>{c.department_name}</span>
              <Dot />
              <span>担当 {c.buyer?.name ?? "未割当"}</span>
              <Dot />
              <span className="num whitespace-nowrap">
                希望納期 {formatDateLong(c.desired_date)}
                {isOpen(c.status) && <DueText today={today} date={c.desired_date} />}
              </span>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {user?.role === "admin" && <AdminActions caseNo={c.case_no} />}
            {!ev.data?.recommendation.out_of_scope && <Stepper stage={stage} />}
          </div>
        </header>

        {/* スマホ：比較と申請書を切り替える */}
        {hasPane && (
          <div role="tablist" aria-label="表示" className="relative grid grid-cols-2 rounded-lg bg-sunken p-1 lg:hidden">
            {/* 選んだ側へ下地が滑る */}
            <span
              aria-hidden
              className="absolute inset-y-1 left-1 w-[calc(50%-0.25rem)] rounded-md bg-panel shadow-card transition-transform duration-200 ease-[var(--ease-out)]"
              style={{ transform: tab === "application" ? "translateX(100%)" : undefined }}
            />
            {(["compare", "application"] as const).map((t) => (
              <button
                key={t}
                role="tab"
                type="button"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={cx("relative h-8 rounded-md text-sm font-medium transition-colors duration-150", tab === t ? "text-ink" : "text-ink-2")}
              >
                {t === "compare" ? (inRfq ? "依頼先" : "比較・選定") : showMail ? "メール" : "申請書"}
              </button>
            ))}
          </div>
        )}

        <div className={cx("grid flex-1 items-start gap-5", hasPane && (wide ? "lg:grid-cols-1" : "lg:grid-cols-[minmax(0,1fr)_minmax(400px,36%)]"))}>
          {/* 比較（広げたときは、申請書の右の欄に「比較」として入る） */}
          <ViewTransition name="ws-main">
            {/* スマホで表示を切り替えると、出てきた側がふわりと入る（display が戻るたびに animation が走る） */}
            <div data-work-phase={inRfq ? "rfq" : "compare"} className={cx("appear min-w-0", hasPane && tab !== "compare" && "hidden", hasPane && (wide ? "lg:hidden" : "lg:block"))}>
              {compare}
            </div>
          </ViewTransition>

          {/* 選定と申請書（右に固定） */}
          {hasPane && (
            <ViewTransition name="ws-pane">
            <aside
              data-work-phase={inRfq ? "rfq" : mailPane ? "compare" : "write"}
              aria-label="選定と申請書"
              className={cx(
                "appear min-w-0 overflow-hidden rounded-xl bg-panel shadow-card ring-1 ring-line lg:sticky lg:top-16 lg:h-[calc(100dvh-13.75rem)]",
                tab !== "application" && "hidden lg:block",
              )}
            >
              {mailPane ? (
                <MailPane mails={rfq.mails} composer={composer} canSend={Boolean(rfq.state?.can_send)} header={inRfq || !hasQuotes || composer ? undefined : <PaneTabs value="mail" onChange={setPaneTab} mails={rfq.mails.length} />} />
              ) : (
                <div className="flex h-full min-h-0 flex-col">
                  {rfq.mails.length > 0 && (
                    <div className="border-b border-line px-4 py-1.5">
                      <PaneTabs value="application" onChange={setPaneTab} mails={rfq.mails.length} />
                    </div>
                  )}
                  <div className="min-h-0 flex-1">
                    <ApplicationPane
                      s={session}
                      variant={wide ? "wide" : "docked"}
                      expanded={wide}
                      onToggleExpand={toggle}
                      compare={ev.data && ev.data.quotes.length > 0 ? <CompactCompare ev={ev.data} /> : undefined}
                      chart={ev.data && canChart(ev.data) ? <TradeoffChart ev={ev.data} /> : undefined}
                    />
                  </div>
                </div>
              )}
            </aside>
            </ViewTransition>
          )}
        </div>

        <div className="action-dock sticky z-20 mt-auto">
          <ActionBar
            ev={ev.data}
            s={session}
            isBuyer={canAct}
            rfq={rfqMode ? rfq : null}
            adding={adding && comparing ? () => setAdding(false) : undefined}
            inq={rfqMode ? null : inq}
            fetchNow={rfq.fetchNow}
            review={review}
            extra={
              // 決裁者：自分の番が済んだら、次の承認待ちへ。購買担当：提出した後は、次にやることへ
              user?.role === "approver" && session.app && !session.app.can_approve && session.app.status !== "drafting" ? (
                <Link to="/" className="press inline-flex h-9 items-center gap-1 rounded-lg px-3 text-sm font-medium text-accent-ink hover:bg-accent-soft">
                  承認待ちの一覧へ
                  <ChevronRight className="size-4" aria-hidden />
                </Link>
              ) : canAct && (session.app?.status === "pending" || session.app?.status === "approved") ? (
                <Link to="/" className="press inline-flex h-9 items-center gap-1 rounded-lg px-3 text-sm font-medium text-accent-ink hover:bg-accent-soft">
                  ホームへ（次にやること）
                  <ChevronRight className="size-4" aria-hidden />
                </Link>
              ) : undefined
            }
          />
        </div>
      </div>
    </HighlightProvider>
  );
}

/** 見積依頼の段階：比較に進むまでの流れ（いまどこか）。大きな空の表の代わりに */
function RfqFlow({ sent, late }: { sent: boolean; late: boolean }) {
  const steps = [
    { label: "依頼メールを送る", sub: "右で本文を確かめてから" },
    { label: "仕入先が返信", sub: late ? "回答期限を過ぎています。下のバーから催促できます" : "添付の見積を自動で読み取り" },
    { label: "読み取りを確かめる", sub: "原本と並べて確定" },
    { label: "比較・選定", sub: "総額と規程で推薦" },
  ];
  const at = sent ? 1 : 0;
  return (
    <section aria-label="これからの流れ" className="rounded-xl bg-panel px-5 py-4 shadow-card">
      <h2 className="text-sm font-semibold text-ink">見積がそろうまで</h2>
      <ol className="mt-3 grid gap-3 sm:grid-cols-4 sm:gap-2">
        {steps.map((st, i) => (
          <li key={st.label} className="flex gap-2.5 sm:block">
            <div className="flex items-center gap-2">
              {/* 上の段階の印（1〜4）と混ざらないよう、番号ではなく点で */}
              <span
                aria-hidden
                className={cx(
                  "grid size-3 shrink-0 place-items-center rounded-full transition-colors duration-300",
                  i < at
                    ? "bg-accent text-on-accent"
                    : i === at
                      ? late && i === 1
                        ? "bg-warn-soft text-warn-ink ring-1 ring-warn"
                        : "bg-accent-soft text-accent-ink ring-1 ring-accent-line"
                      : "bg-sunken text-ink-3",
                )}
              />
              {i < steps.length - 1 && <span aria-hidden className={cx("hidden h-px flex-1 sm:block", i < at ? "bg-accent" : "bg-line-2")} />}
            </div>
            <div className="sm:mt-2 sm:pr-3">
              <div className={cx("text-sm font-medium", i === at ? "text-ink" : "text-ink-2")}>{st.label}</div>
              <div className={cx("text-xs", late && i === 1 ? "text-warn-ink" : "text-ink-3")}>{st.sub}</div>
            </div>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-xs text-ink-3">メール以外で届いた見積は、下の「見積の原本」に入れると同じように読み取ります。</p>
    </section>
  );
}

function PaneTabs({ value, onChange, mails }: { value: "application" | "mail"; onChange: (v: "application" | "mail") => void; mails: number }) {
  return (
    <div role="tablist" aria-label="右のパネル" className="flex gap-1">
      {(["application", "mail"] as const).map((t) => (
        <button
          key={t}
          role="tab"
          type="button"
          aria-selected={value === t}
          onClick={() => onChange(t)}
          className={cx(
            "h-7 rounded-md px-2.5 text-xs font-medium transition-colors duration-150",
            value === t ? "bg-sunken text-ink" : "text-ink-2 hover:text-ink",
          )}
        >
          {t === "application" ? "申請書" : `メール（${mails}）`}
        </button>
      ))}
    </div>
  );
}

function RequestSection({ c, today }: { c: CaseDetail; today: string }) {
  return (
      <section className="overflow-hidden rounded-xl bg-panel shadow-card lg:grid lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="p-5">
          <h2 className="text-base font-semibold text-ink">購買依頼</h2>
          {/* 判断に効く 3 つの事実は大きく */}
          {/* スマホでは 1 枚の面に行で並べ、広い画面では 3 枚のタイルに */}
          <dl className="mt-3 grid divide-y divide-line rounded-lg bg-panel-2 sm:grid-cols-3 sm:gap-2 sm:divide-y-0 sm:bg-transparent">
            <Fact icon={Wallet} label="予算" value={`${formatNumber(c.budget_amount)}円`} sub={c.budget_account} />
            <Fact
              icon={CalendarClock}
              label="希望納期"
              value={formatDateShort(c.desired_date)}
              sub={isOpen(c.status) ? dueLabel(today, c.desired_date).text : undefined}
            />
            <Fact icon={Package} label="数量" value={`${c.quantity.toLocaleString()} ${c.unit}`} sub={c.delivery_location} />
          </dl>
          <div className="mt-4">
            <div className="text-xs text-ink-3">必須条件</div>
            <ul className="mt-1.5 flex flex-wrap gap-1.5">
              {c.requirements.map((r) => (
                <li key={r.key} className="rounded-md bg-sunken px-2 py-1 text-sm text-ink">
                  {r.text}
                </li>
              ))}
              {c.priorities.map((p) => (
                <li key={p} className="rounded-md bg-accent-soft px-2 py-1 text-sm text-accent-ink">
                  優先：{p}
                </li>
              ))}
            </ul>
          </div>
          <dl className="mt-4 grid grid-cols-[5rem_1fr] gap-x-4 gap-y-1.5 text-sm">
            <dt className="text-ink-3">品目</dt>
            <dd className="text-ink">
              {c.product_name} <span className="font-mono text-xs whitespace-nowrap text-ink-3">{c.product_code}</span>
            </dd>
            <dt className="text-ink-3">依頼者</dt>
            <dd className="text-ink">{c.requester.name}</dd>
            {c.note && (
              <>
                <dt className="text-ink-3">補足</dt>
                <dd className="text-ink">{c.note}</dd>
              </>
            )}
          </dl>
        </div>
        <aside aria-label="経過" className="border-t border-line bg-panel-2 p-5 lg:border-t-0 lg:border-l">
          <h2 className="text-sm font-semibold text-ink">経過</h2>
          <ol className="mt-3">
            {c.events.map((e, i) => (
              <li key={i} className="relative flex gap-3 pb-4 last:pb-0">
                <span aria-hidden className="relative flex w-3 justify-center pt-1.5">
                  <span className="size-2 rounded-full bg-ink-3" />
                  {i < c.events.length - 1 && <span className="absolute top-4 bottom-[-4px] w-px bg-line-2" />}
                </span>
                <div className="min-w-0">
                  <div className="text-sm text-ink">{describeEvent(e)}</div>
                  <div className="num text-xs text-ink-3">
                    {formatDateTime(e.at)}
                    {e.actor && `・${e.actor.name}`}
                  </div>
                </div>
              </li>
            ))}
          </ol>
        </aside>
      </section>
  );
}
