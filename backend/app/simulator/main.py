"""仕入先シミュレータ（docs/m5_mail.md §6）。購買の API とは別のプロセス。

  uv run uvicorn app.simulator.main:app --port 8100

Mailpit を数秒ごとに見て、仕入先あての依頼・照会を受け取る。
- 何を返すか（シナリオ）は案件ごとに前もって選ぶ
- 誰が返すか（モード）は仕入先ごと：自動（既定）なら待ち時間の後に返し、その間に「止めて手で返す」ができる。
  手動なら「返信待ち」に残り、画面から返す・辞退する
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from typing import Literal

import httpx
from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel

from app.core.clock import now
from app.core.config import Settings, get_settings
from app.mail import transport
from app.mail.intake import parse
from app.mail.mailpit import Mailpit
from app.seed.dates import DateMapper
from app.simulator import replies
from app.simulator.store import Item, Store, iso

log = logging.getLogger("kobai.simulator")
POLL_SECONDS = 2.0


class Engine:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = Store(settings.sim_state_path)
        self.mailpit = Mailpit(settings)
        self._shift: DateMapper | None = None
        self.lock = asyncio.Lock()

    # ---- デモの日付 ----------------------------------------------------------------

    async def shift(self) -> DateMapper:
        """基準日の世界 → デモの日付。購買の API に聞く（シードしたときのずらし幅）。"""
        if self._shift is None:
            anchor = replies.world().company.anchor
            days = 0
            try:
                async with httpx.AsyncClient(timeout=5) as c:
                    h = (await c.get(f"{self.settings.api_url}/api/health")).json()
                    if h.get("demo_anchor"):
                        anchor = date.fromisoformat(h["demo_anchor"])
                    days = int(h.get("demo_shift_days") or 0)
            except (httpx.HTTPError, ValueError):
                log.warning("API からデモの日付を取れませんでした。基準日のまま返します")
            self._shift = DateMapper(anchor, anchor + timedelta(days=days))
        return self._shift

    # ---- 受け取る ------------------------------------------------------------------

    def accept(self, mailpit_id: str, msg: EmailMessage) -> Item | None:
        """仕入先あての依頼・照会なら記録する。自動の仕入先は待ち時間の後に返す予定を入れる。"""
        st = self.store.state
        st.seen.append(mailpit_id)
        inc = replies.incoming_of(msg)
        if not inc.from_addr.lower().endswith("@" + self.settings.mail_domain):
            return None  # 仕入先からの返信など、こちらあてでないもの
        s = replies.supplier_by_addr(inc.to_addr)
        if s is None:
            return None
        auto = st.mode(s.code) == "auto"
        item = Item(
            id=0, mailpit_id=mailpit_id, message_id=inc.message_id, received_at=iso(now()),
            supplier=s.code, case_no=inc.case_no, kind=inc.kind, from_name=inc.from_name,
            from_addr=inc.from_addr, subject=inc.subject, body=inc.body,
            status="scheduled" if auto else "waiting",
            reply_at=iso(now() + timedelta(seconds=self.settings.sim_delay_seconds)) if auto else None,
        )  # fmt: skip
        return self.store.add(item)

    async def poll(self) -> int:
        seen = set(self.store.state.seen)
        got = 0
        for s in await self.mailpit.recent(limit=50):
            if s.id in seen or not s.from_addr.lower().endswith("@" + self.settings.mail_domain):
                continue
            msg = parse(await self.mailpit.raw(s.id))
            if self.accept(s.id, msg):
                got += 1
        return got

    # ---- 返す ----------------------------------------------------------------------

    def incoming(self, item: Item) -> replies.Incoming:
        return replies.Incoming(
            message_id=item.message_id, from_name=item.from_name, from_addr=item.from_addr,
            to_addr="", subject=item.subject, body=item.body, case_no=item.case_no, kind=item.kind,
        )  # fmt: skip

    async def draft(self, item: Item) -> replies.Reply:
        s = replies.world().supplier(item.supplier)
        scenario = self.store.state.scenario(item.case_no)
        return replies.auto_reply(self.incoming(item), s, scenario, await self.shift())

    async def send(
        self, item: Item, reply: replies.Reply, *, by: str, declined: bool = False
    ) -> None:
        s = replies.world().supplier(item.supplier)
        await transport.send(self.settings, replies.build(self.incoming(item), s, reply))
        item.status = "declined" if declined else "replied"
        item.reply_note = reply.note
        item.replied_at = iso(now())
        item.reply_at = None
        item.by = by

    async def due(self) -> int:
        n = 0
        t = iso(now())
        for item in self.store.state.items:
            if item.status == "scheduled" and item.reply_at and item.reply_at <= t:
                try:
                    await self.send(item, await self.draft(item), by="auto")
                    n += 1
                except Exception:
                    log.exception("自動の返信に失敗 %s", item.id)
                    item.status = "waiting"  # 手で返せるように残す
                    item.reply_at = None
        return n

    async def follow_seed(self) -> bool:
        """購買のデモデータがシードし直されていたら、前の世界の記録と日付のずらし幅を捨てる。"""
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                seeded = (
                    (await c.get(f"{self.settings.api_url}/api/health"))
                    .json()
                    .get("demo_seeded_at")
                )
        except (httpx.HTTPError, ValueError):
            return False
        st = self.store.state
        if not seeded or seeded == st.seeded_at:
            return False
        if st.items:
            log.info("デモデータがシードし直されたので、仕入先シミュレータの記録を消します")
            st.items = []
        st.seeded_at = seeded
        self._shift = None
        return True

    async def tick(self) -> None:
        async with self.lock:
            changed = int(await self.follow_seed())
            changed += await self.poll()
            changed += await self.due()
            if changed:
                self.store.save()


_engine: Engine | None = None


def engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = Engine(get_settings())
    return _engine


async def _loop() -> None:
    while True:
        try:
            await engine().tick()
        except httpx.HTTPError:
            pass  # Mailpit が起動していない
        except Exception:
            log.exception("シミュレータの処理に失敗")
        await asyncio.sleep(POLL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(_loop())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


# ---- API（画面用） ------------------------------------------------------------------

router = APIRouter(prefix="/sim/api", tags=["simulator"])


class SupplierOut(BaseModel):
    code: str
    name: str
    contact_name: str
    format: str
    mode: str


class ScenarioReply(BaseModel):
    supplier: str
    supplier_name: str
    text: str


class ScenarioOption(BaseModel):
    name: str
    replies: list[ScenarioReply]


class CaseScenarios(BaseModel):
    case_no: str
    title: str
    current: str
    options: list[ScenarioOption]


class ItemOut(BaseModel):
    id: int
    received_at: str
    supplier: str
    supplier_name: str
    case_no: str | None
    kind: str
    subject: str
    body: str
    status: str
    reply_at: str | None
    seconds_left: int | None
    reply_note: str
    replied_at: str | None
    by: str | None


class StateOut(BaseModel):
    delay_seconds: int
    suppliers: list[SupplierOut]
    scenarios: list[CaseScenarios]
    items: list[ItemOut]


class ModeIn(BaseModel):
    mode: Literal["auto", "manual"]


class ScenarioIn(BaseModel):
    name: str


class DraftOut(BaseModel):
    subject: str
    body: str
    attachments: list[str]
    note: str


class ReplyIn(BaseModel):
    body: str | None = None  # 省略すると自動と同じ内容で返す
    attach_quote: bool = True


def _item_out(item: Item) -> ItemOut:
    w = replies.world()
    left = None
    if item.reply_at:
        left = max(0, int((datetime.fromisoformat(item.reply_at) - now()).total_seconds()))
    return ItemOut(
        id=item.id, received_at=item.received_at, supplier=item.supplier,
        supplier_name=w.supplier(item.supplier).name, case_no=item.case_no, kind=item.kind,
        subject=item.subject, body=item.body, status=item.status, reply_at=item.reply_at,
        seconds_left=left, reply_note=item.reply_note, replied_at=item.replied_at, by=item.by,
    )  # fmt: skip


async def _state() -> StateOut:
    e = engine()
    shift = await e.shift()
    st = e.store.state
    w = replies.world()
    names = {s.code: s.name for s in w.suppliers}
    scen = []
    for c in w.cases:
        table = replies.scenarios_of(c)
        if not table:
            continue
        opts = []
        for name in table:
            sups = sorted({q.supplier for q in c.quotes})
            texts = [(x, replies.scenario_text(c, name, x, shift)) for x in sups]
            opts.append(ScenarioOption(name=name, replies=[
                ScenarioReply(supplier=x, supplier_name=names[x], text=t) for x, t in texts if t
            ]))  # fmt: skip
        scen.append(CaseScenarios(case_no=c.case_no, title=c.title, current=st.scenario(c.case_no),
                                  options=opts))  # fmt: skip
    return StateOut(
        delay_seconds=e.settings.sim_delay_seconds,
        suppliers=[
            SupplierOut(
                code=s.code,
                name=s.name,
                contact_name=s.contact.name,
                format=s.quote_format,
                mode=st.mode(s.code),
            )
            for s in w.suppliers
            if s.status == "active"
        ],
        scenarios=scen,
        items=[_item_out(i) for i in reversed(st.items)],
    )


def _get(item_id: int) -> Item:
    item = engine().store.state.item(item_id)
    if item is None:
        raise HTTPException(404, "見つかりません")
    return item


@router.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@router.get("/state", response_model=StateOut)
async def state() -> StateOut:
    return await _state()


@router.put("/suppliers/{code}", response_model=StateOut)
async def set_mode(code: str, body: ModeIn) -> StateOut:
    e = engine()
    async with e.lock:
        e.store.state.modes[code] = body.mode
        e.store.save()
    return await _state()


@router.put("/scenarios/{case_no}", response_model=StateOut)
async def set_scenario(case_no: str, body: ScenarioIn) -> StateOut:
    e = engine()
    async with e.lock:
        e.store.state.scenarios[case_no] = body.name
        e.store.save()
    return await _state()


@router.post("/items/{item_id}/hold", response_model=StateOut)
async def hold(item_id: int) -> StateOut:
    """止めて手で返す：自動の返信を取りやめ、返信待ちに回す。"""
    e = engine()
    async with e.lock:
        item = _get(item_id)
        if item.status != "scheduled":
            raise HTTPException(409, "もう返信しました")
        item.status = "waiting"
        item.reply_at = None
        e.store.save()
    return await _state()


@router.get("/items/{item_id}/draft", response_model=DraftOut)
async def draft(item_id: int) -> DraftOut:
    r = await engine().draft(_get(item_id))
    return DraftOut(subject=r.subject, body=r.body, attachments=[n for n, _ in r.attachments],
                    note=r.note)  # fmt: skip


@router.post("/items/{item_id}/reply", response_model=StateOut)
async def reply(item_id: int, body: ReplyIn) -> StateOut:
    e = engine()
    async with e.lock:
        item = _get(item_id)
        if item.status in ("replied", "declined"):
            raise HTTPException(409, "もう返信しました")
        r = await e.draft(item)
        if body.body is not None:
            r.body = body.body
            r.note = "手で書いた返信"
        if not body.attach_quote:
            r.attachments = []
        await e.send(item, r, by="manual")
        e.store.save()
    return await _state()


@router.post("/items/{item_id}/decline", response_model=StateOut)
async def decline(item_id: int) -> StateOut:
    e = engine()
    async with e.lock:
        item = _get(item_id)
        if item.status in ("replied", "declined"):
            raise HTTPException(409, "もう返信しました")
        s = replies.world().supplier(item.supplier)
        await e.send(item, replies.decline_reply(e.incoming(item), s), by="manual", declined=True)
        e.store.save()
    return await _state()


@router.post("/reset", response_model=StateOut)
async def reset() -> StateOut:
    """届いたものの記録を消す（モードとシナリオは残す）。"""
    e = engine()
    async with e.lock:
        e.store.state.items = []
        e.store.save()
    return await _state()


def create_app() -> FastAPI:
    a = FastAPI(title="仕入先シミュレータ", lifespan=lifespan, docs_url="/sim/api/docs",
                openapi_url="/sim/api/openapi.json")  # fmt: skip
    a.include_router(router)
    return a


app = create_app()
