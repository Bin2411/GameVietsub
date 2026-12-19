"""Toàn bộ quy trình: quét -> trích chữ -> lọc trùng + bộ nhớ dịch -> ước tính -> dịch -> kiểm tra -> ghi file."""
from __future__ import annotations

import re
import shutil
import threading
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from . import common_phrases, optimize, placeholders
from .backup import BackupManager
from .config import Settings
from .cost import THINKING_OVERHEAD, Budget, Estimate, cost_usd, est_output_tokens, est_tokens
from .detect import EngineInfo, Target, detect
from .fonts import check_font_file, replace_font
from .formats.base import TextUnit, classify, reading_vietnamese
from .formats.renpy import RenpyHandler
from .formats.unreal import LocresHandler, find_repak, repak_pack, repak_unpack
from .paths import data_dir, tools_dir
from .tm import TranslationMemory
from .translator import GameContext, Translator, build_request, build_system_prompt


@dataclass
class Item:
    core: str
    kind: str
    context: str
    protected: str
    found: list[str]
    translation: str | None = None
    nums: list[str] = field(default_factory=list)        # số đã thay bằng ⟦i⟧ trong mẫu (optimize.number_template)
    group: list["Item"] = field(default_factory=list)    # chuỗi khác chỉ ở con số, dùng chung bản dịch mẫu
    official: str | None = None                          # bản dịch có sẵn trong file tiếng Việt chính thức của game


@dataclass
class Plan:
    info: EngineInfo
    units: list[TextUnit]
    items: dict[str, Item]
    from_tm: int
    batches: list[tuple[str, list[Item]]]
    estimate: Estimate
    system_prompt: str
    from_dict: int = 0          # câu phổ biến (menu, nút, câu thoại ngắn) dịch bằng từ điển có sẵn, miễn phí
    kept_names: int = 0         # chuỗi chỉ là tên riêng: giữ nguyên tiếng Anh, không gửi AI
    from_official: int = 0      # câu lấy từ bản tiếng Việt chính thức có sẵn trong game (chỉ dịch phần còn thiếu)
    official_terms: int = 0     # thuật ngữ của bản chính thức đưa vào hướng dẫn cho AI


@dataclass
class RunReport:
    translated: int = 0
    failed: int = 0
    skipped_budget: int = 0
    files_written: int = 0
    spent_usd: float = 0.0
    stopped_by_budget: bool = False
    stopped_by_guard: bool = False    # chế độ bảo vệ máy dừng buổi dịch (hết thời gian buổi)
    cancelled: bool = False
    font_problems: list[dict] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


def glossary_path(game_key: str) -> Path:
    d = data_dir() / "glossary"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{game_key}.txt"


def _split_ws(s: str) -> tuple[str, str, str]:
    core = s.strip()
    if not core:
        return "", s, ""
    i = s.index(core)
    return s[:i], core, s[i + len(core):]


RAW_MIN = 500   # đủ chữ từ nguồn chuẩn thì không đọc chuỗi thô trong MonoBehaviour (dễ dính tên sự kiện nội bộ)


def extract_all(targets, log=lambda m: None) -> list[TextUnit]:
    """Đọc mọi đích. Với Unity: đọc nguồn chuẩn trước (TextAsset, I2, bảng dữ liệu); chỉ khi quá ít chữ mới
    bật đọc chuỗi thô trong MonoBehaviour (vd. Ori). Đích nào không dùng chuỗi thô thì khi ghi cũng không đụng tới."""
    raw_handlers = [t for t in targets if getattr(t.handler, "raw", False)]
    for t in raw_handlers:
        t.handler.raw = False

    def run(ts):
        out = []
        for t in ts:
            try:
                out += t.handler.extract(t.path)
            except Exception as e:  # file hỏng hoặc định dạng lạ: bỏ qua, không dừng cả quy trình
                log(f"Không đọc được {t.path.name}: {e}")
        return out
    units = run(targets)
    if raw_handlers and len({u.source for u in units if u.file in {t.path for t in raw_handlers}}) < RAW_MIN:
        for t in raw_handlers:
            t.handler.raw = True
        extra = [u for u in run(raw_handlers) if u.key.startswith("raw:")]
        if extra:
            log(f"Đọc thêm {len(extra)} chuỗi nằm trực tiếp trong dữ liệu Unity (MonoBehaviour).")
        units += extra
    return units


class Pipeline:
    def __init__(self, name: str, root: Path, key: str, settings: Settings, *, tm: TranslationMemory | None = None,
                 translator: Translator | None = None, log=print, progress=None, genres: str = "",
                 description: str = "", backups_base: Path | None = None):
        self.name, self.root, self.key, self.s = name, Path(root), key, settings
        self.tm = tm or TranslationMemory()
        self._translator = translator
        self._guard = None
        self.log = log
        self.progress = progress or (lambda done, total: None)
        self.genres, self.description = genres, description
        self.backup = BackupManager(key, self.root, base=backups_base)
        self._cancel = threading.Event()
        self.work = data_dir() / "work" / key
        self._pak_dirs: list[tuple[Path, Path]] = []  # (pak gốc, thư mục giải nén)

    # ------------------------------------------------------------------ tiện ích
    @property
    def local(self) -> bool:
        """Dịch bằng AI chạy trên máy (Ollama) thay cho Claude API."""
        return getattr(self.s, "engine", "claude") == "ollama"

    def model_for(self, kind: str) -> str:
        if self.local:
            return "ollama:" + self.s.ollama_model
        return self.s.model_short if kind == "short" else self.s.model_long

    @property
    def translator(self) -> Translator:
        if self._translator is None:
            if self.local:
                from .local_llm import OllamaTranslator
                self._translator = OllamaTranslator(self.s.ollama_url, log=self.log)
            else:
                self._translator = Translator(self.s, log=self.log)
        return self._translator

    def cancel(self) -> None:
        self._cancel.set()

    def glossary(self) -> str:
        p = glossary_path(self.key)
        return p.read_text(encoding="utf-8") if p.exists() else ""

    # ------------------------------------------------------------------ 1. quét
    def scan(self) -> tuple[EngineInfo, list[TextUnit]]:
        info = detect(self.root)
        self.log(f"Engine: {info.engine}")
        for n in info.notes:
            self.log("• " + n)
        if info.paks and not info.targets:
            self._unpack_paks(info)
        units = extract_all(info.targets, self.log)
        for t in info.targets:  # ghi chú của bộ đọc: đã giải mã gì, game đã có tiếng Việt chưa...
            for n in getattr(t.handler, "notes", None) or []:
                if n not in info.notes:
                    info.notes.append(n)
                    self.log("• " + n)
                    if "tiếng Việt" in n:
                        info.flags.add("vi")
        files = len({u.file for u in units})
        self.log(f"Tìm thấy {len(units)} chuỗi trong {files} file.")
        self._attach_official(info, units)
        for w in info.warnings:
            self.log("⚠ " + w)
        return info, units

    # ------------------------------------------------------------------ bản tiếng Việt chính thức có sẵn
    @staticmethod
    def _vi_sibling(path: Path) -> Path | None:
        """File tiếng Việt ứng với file tiếng Anh: English.json -> Vietnamese.json, en/ui.json -> vi/ui.json."""
        from .lang import language_of_name
        for q in path.parent.glob("*" + path.suffix):
            if q != path and language_of_name(q.stem, strict=True) == "vi":
                return q
        parts = list(path.parts)
        for i in range(len(parts) - 2, max(len(parts) - 5, 0), -1):
            if language_of_name(parts[i], strict=True) == "en":
                for vi in ("vi", "vn", "vi-VN", "vi_VN", "Vietnamese", "vietnamese"):
                    q = Path(*parts[:i], vi, *parts[i + 1:])
                    if q.exists():
                        return q
        return None

    def _attach_official(self, info: EngineInfo, units: list[TextUnit]) -> None:
        """Gắn bản dịch chính thức (theo đúng mã câu) vào từng chuỗi: app chỉ cần dịch phần game còn thiếu."""
        by_file: dict[Path, list[TextUnit]] = {}
        for u in units:
            by_file.setdefault(u.file, []).append(u)
        handlers = {t.path: t.handler for t in info.targets}
        for f, us in by_file.items():
            h = handlers.get(f)
            vi_path = self._vi_sibling(f) if h else None
            if not vi_path:
                continue
            try:
                with reading_vietnamese():
                    vi = {u.key: u.source for u in h.extract(vi_path)}
            except Exception:
                continue
            got = 0
            for u in us:
                t = vi.get(u.key)
                if t and t.strip() and t.strip() != u.source.strip():   # giống tiếng Anh = bản chính thức còn thiếu
                    u.meta["official_vi"] = t
                    got += 1
            if got and got >= len(us) // 5:                              # khớp mã câu đủ nhiều mới tin
                info.flags.add("official")
                n = f"Dùng {got:,}/{len(us):,} câu của bản tiếng Việt chính thức ({vi_path.name}); chỉ dịch phần còn thiếu."
                info.notes.append(n)
                self.log("• " + n)
            else:
                for u in us:
                    u.meta.pop("official_vi", None)

    @staticmethod
    def _official_glossary(items: dict, todo: list) -> list[str]:
        """Thuật ngữ của bản chính thức (tên vật phẩm, sinh vật, địa danh...) xuất hiện trong các câu còn phải dịch."""
        terms = {}
        for it in items.values():
            off = it.official
            if not off or len(it.core) > 40 or len(it.core.split()) > 4 or "\n" in it.core:
                continue
            if not it.core[:1].isupper() or it.core.rstrip()[-1:] in ".!?:":
                continue
            terms[it.core] = off
        if not terms or not todo:
            return []
        text = "\n".join(it.core for it in todo).lower()
        out = [f"{en} = {vi}" for en, vi in sorted(terms.items(), key=lambda kv: -len(kv[0]))
               if re.search(r"(?<![a-z])" + re.escape(en.lower()) + r"(?![a-z])", text)]
        return out[:200]

    def _unpack_paks(self, info: EngineInfo) -> None:
        repak = find_repak(tools_dir())
        if not repak:
            return
        for pak in info.paks:
            if pak.name.startswith("zz_GameVietsub"):
                continue
            out = self.work / "pak" / pak.stem
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True, exist_ok=True)
            if repak_unpack(repak, pak, out):
                locs = [p for p in out.rglob("*.locres") if "/en/" in p.as_posix().lower() or "\\en\\" in str(p).lower()]
                locs = locs or list(out.rglob("*.locres"))
                if locs:
                    self._pak_dirs.append((pak, out))
                    info.targets += [Target(p, LocresHandler()) for p in locs]
                    self.log(f"Đã giải nén {len(locs)} file .locres từ {pak.name}")

    # ------------------------------------------------------------------ 2. lập kế hoạch + ước tính
    def plan(self, info: EngineInfo, units: list[TextUnit]) -> Plan:
        items: dict[str, Item] = {}
        for u in units:
            _, core, _ = _split_ws(u.source)
            if not core or core in items:
                continue
            kind = u.kind if u.kind in ("short", "long") else classify(core, self.s.short_max_chars)
            prot, found = placeholders.protect(core)
            items[core] = Item(core, kind, u.context, prot, found)
            off = u.meta.get("official_vi")
            if off:
                ol, ocore, _ = _split_ws(off)
                items[core].official = ocore
        from_official = 0
        for it in items.values():
            if it.official:
                it.translation = it.official
                from_official += 1
        from_tm = 0
        for it in items.values():
            if it.translation is not None:
                continue
            t = self.tm.get(it.core, self.key, it.kind)
            if t is not None:
                it.translation = t
                from_tm += 1
        from_dict = 0
        for it in items.values():
            if it.translation is None:
                t = common_phrases.lookup(it.core)
                if t is not None:
                    it.translation = t
                    from_dict += 1
        names = optimize.find_proper_names([it.core for it in items.values()])
        kept = 0
        if self.s.keep_names:                      # tên riêng (quái, nhân vật, địa danh, credits): giữ nguyên
            vocab = optimize.corpus_vocab(it.core for it in items.values())
            nameset = set(names)
            for it in items.values():
                if it.translation is None and optimize.is_proper_name(it.core, nameset, vocab):
                    it.translation = it.core
                    kept += 1
        todo = self._group_numbers([it for it in items.values() if it.translation is None])
        merged = sum(len(it.group) for it in todo)
        batches: list[tuple[str, list[Item]]] = []
        max_items = self.s.local_batch_items if self.local else self.s.batch_max_items
        max_chars = self.s.local_batch_chars if self.local else self.s.batch_max_chars
        for kind in ("short", "long"):
            model = self.model_for(kind)
            cur: list[Item] = []
            chars = 0
            for it in (x for x in todo if x.kind == kind):
                if cur and (len(cur) >= max_items or chars + len(it.protected) > max_chars):
                    batches.append((model, cur))
                    cur, chars = [], 0
                cur.append(it)
                chars += len(it.protected)
            if cur:
                batches.append((model, cur))
        terms = self._official_glossary(items, todo)
        gloss = self.glossary()
        if terms:
            gloss = (gloss.strip() + "\n" if gloss.strip() else "") + "\n".join(terms)
        vi_terms = list(dict.fromkeys(t for tg in info.targets for t in getattr(tg.handler, "terms", None) or []))
        ctx = GameContext(self.name, info.engine, self.genres, self.description, gloss, names, vi_terms[:600])
        system = build_system_prompt(ctx)
        est = self._estimate(batches, system)
        if from_official:
            self.log(f"{from_official:,} chuỗi lấy từ bản tiếng Việt chính thức; {len(terms)} thuật ngữ chính thức "
                     "được đưa vào hướng dẫn cho AI.")
        self.log(f"{len(items)} chuỗi khác nhau; {from_tm} chuỗi đã có trong bộ nhớ dịch, {from_dict} câu phổ "
                 f"biến dịch bằng từ điển, {kept} tên riêng giữ nguyên (miễn phí); "
                 f"còn {len(todo) + merged} chuỗi cần dịch trong {len(batches)} lô"
                 + (f" ({merged} chuỗi chỉ khác con số dùng chung bản dịch)" if merged else "")
                 + (f"; {len(names)} tên riêng được giữ nguyên" if names else "") + ".")
        return Plan(info, units, items, from_tm, batches, est, system, from_dict, kept, from_official, len(terms))

    @staticmethod
    def _group_numbers(todo: list[Item]) -> list[Item]:
        """Chuỗi chỉ khác nhau ở con số ("Level 1", "Level 2") chỉ gửi một mẫu "Level ⟦0⟧" đi dịch."""
        leads: dict[tuple[str, str], Item] = {}
        out = []
        for it in todo:
            tmpl, nums = optimize.number_template(it.protected)
            if not nums:
                out.append(it)
                continue
            it.nums = nums
            key = (it.kind, tmpl)
            if key in leads:
                leads[key].group.append(it)
                continue
            it.protected = tmpl
            leads[key] = it
            out.append(it)
        return out

    def _batch_estimate(self, model: str, batch: list[Item], sys_tokens: int, first: bool) -> tuple[int, int, float]:
        body = sum(est_tokens(it.protected) + est_tokens(it.context) + 15 for it in batch) + 20
        out = sum(est_output_tokens(it.protected) for it in batch)
        out = int(out * (1 + THINKING_OVERHEAD.get(model, 0.25)))
        usd = cost_usd(model, body, out, cache_write=sys_tokens if first else 0,
                       cache_read=0 if first else sys_tokens, batch=self.s.batch_api)
        return body + sys_tokens, out, usd

    def _estimate(self, batches, system: str) -> Estimate:
        sys_tokens = est_tokens(system) + 60
        seen_models: set[str] = set()
        tin = tout = 0
        usd = 0.0
        by_model: dict[str, float] = defaultdict(float)
        n = chars = 0
        for model, b in batches:
            i, o, c = self._batch_estimate(model, b, sys_tokens, model not in seen_models)
            seen_models.add(model)
            tin, tout, usd = tin + i, tout + o, usd + c
            by_model[model] += c
            n += len(b)
            chars += sum(len(it.core) for it in b)
        return Estimate(n, chars, tin, tout, round(usd, 4), dict(by_model))

    # ------------------------------------------------------------------ 3. dịch
    def _accept(self, it: Item, raw: str | None, model: str) -> bool:
        if raw is None:
            return False
        restored = placeholders.restore(raw, it.found + it.nums)
        if restored is None or not restored.strip():
            return False
        it.translation = restored
        self.tm.put(it.core, restored, self.key, it.kind, model)
        for g in it.group:                       # các chuỗi cùng mẫu: điền lại con số của từng chuỗi
            r = placeholders.restore(raw, g.found + g.nums)
            if r and r.strip():
                g.translation = r
                self.tm.put(g.core, r, self.key, g.kind, model)
        return True

    def translate(self, plan: Plan, workers: int = 4) -> RunReport:
        rep = RunReport()
        budget = Budget(self.s.budget_usd)
        if self.s.batch_api and not self.local:
            self._translate_batch_api(plan, budget, rep)
        else:                               # AI trên máy: một lô một lúc (GPU chỉ chạy được một yêu cầu)
            self._translate_realtime(plan, budget, rep, 1 if self.local else workers)
        rep.spent_usd = round(budget.spent, 4)
        rep.failed = sum(1 for it in plan.items.values() if it.translation is None) - rep.skipped_budget
        return rep

    def _translate_realtime(self, plan: Plan, budget: Budget, rep: RunReport, workers: int) -> None:
        sys_tokens = est_tokens(plan.system_prompt) + 60
        queue = list(plan.batches)
        total = sum(len(b) for _, b in queue)
        done = 0
        retry: list[Item] = []
        seen_models: set[str] = set()

        def job(model, batch):
            items = [{"id": str(i), "text": it.protected, **({"note": it.context} if it.context else {})}
                     for i, it in enumerate(batch)]
            return self.translator.translate(model, plan.system_prompt, items)

        guard = None
        if self.local:                      # AI trên máy: nghỉ giữa lô, canh nhiệt độ GPU, giới hạn thời gian buổi
            from .gpu_guard import GpuGuard
            guard = GpuGuard(self.s, self.log, self._cancel.is_set)
        self._guard = guard

        with ThreadPoolExecutor(max_workers=workers) as ex:
            inflight = {}
            while queue or inflight:
                while (queue and len(inflight) < workers and not self._cancel.is_set() and not rep.stopped_by_budget
                       and not rep.stopped_by_guard):
                    if guard and not guard.before_batch():
                        rep.stopped_by_guard = not self._cancel.is_set()
                        break
                    model, batch = queue[0]
                    _, _, est = self._batch_estimate(model, batch, sys_tokens, model not in seen_models)
                    est *= 1.3  # biên an toàn
                    if not budget.try_reserve(est):
                        rep.stopped_by_budget = True
                        break
                    queue.pop(0)
                    seen_models.add(model)
                    inflight[ex.submit(job, model, batch)] = (model, batch, est)
                if not inflight:
                    break
                finished, _ = wait(inflight, return_when=FIRST_COMPLETED)
                for fut in finished:
                    model, batch, est = inflight.pop(fut)
                    try:
                        res = fut.result()
                    except Exception as e:
                        budget.settle(est, 0.0)
                        self.log(f"Lỗi khi gọi API: {e}")
                        if "authentication" in str(e).lower() or "api_key" in str(e).lower():
                            self._cancel.set()
                        retry += batch
                        continue
                    budget.settle(est, res.usd)
                    if res.stop_reason == "max_tokens" and len(batch) > 1:
                        half = len(batch) // 2
                        queue[:0] = [(model, batch[:half]), (model, batch[half:])]
                        continue
                    if res.stop_reason == "refusal":
                        self.log(f"Model từ chối một lô {len(batch)} chuỗi; giữ nguyên bản gốc cho các chuỗi đó.")
                    for i, it in enumerate(batch):
                        if self._accept(it, res.translations.get(str(i)), res.model):
                            rep.translated += 1 + sum(1 for g in it.group if g.translation)
                        elif res.stop_reason != "refusal":
                            retry.append(it)
                    done += len(batch)
                    self.progress(done, total)
                    self.log(f"Đã dịch {done}/{total} chuỗi - chi phí ${budget.spent:.4f} / ${budget.limit:.2f}")
        rep.skipped_budget = sum(1 + len(it.group) for _, b in queue for it in b)
        if self._cancel.is_set():
            rep.cancelled = True
            return
        # Thử lại một lần các chuỗi lỗi (sai ký hiệu bảo vệ, thiếu id...) theo lô nhỏ bằng model dịch thoại.
        if retry and not rep.stopped_by_budget and not rep.stopped_by_guard:
            self.log(f"Thử lại {len(retry)} chuỗi bị lỗi...")
            model = self.model_for("long")
            for k in range(0, len(retry), 10):
                batch = retry[k:k + 10]
                if self._guard and not self._guard.before_batch():
                    rep.stopped_by_guard = not self._cancel.is_set()
                    break
                _, _, est = self._batch_estimate(model, batch, sys_tokens, False)
                if not budget.try_reserve(est * 1.3):
                    rep.stopped_by_budget = True
                    break
                try:
                    res = job(model, batch)
                except Exception as e:
                    budget.settle(est * 1.3, 0.0)
                    self.log(f"Lỗi khi thử lại: {e}")
                    continue
                budget.settle(est * 1.3, res.usd)
                for i, it in enumerate(batch):
                    if self._accept(it, res.translations.get(str(i)), res.model):
                        rep.translated += 1 + sum(1 for g in it.group if g.translation)
        if rep.stopped_by_budget:
            self.log("Đã dừng vì chạm trần chi phí. Phần đã dịch được lưu lại; chạy tiếp sẽ không trả tiền lại.")

    def _translate_batch_api(self, plan: Plan, budget: Budget, rep: RunReport) -> None:
        sys_tokens = est_tokens(plan.system_prompt) + 60
        reqs, models, chosen = [], {}, {}
        first = set()
        for n, (model, batch) in enumerate(plan.batches):
            _, _, est = self._batch_estimate(model, batch, sys_tokens, model not in first)
            if not budget.try_reserve(est * 1.3):
                rep.stopped_by_budget = True
                rep.skipped_budget += sum(1 + len(it.group) for it in batch)
                continue
            first.add(model)
            cid = f"b{n}"
            items = [{"id": str(i), "text": it.protected, **({"note": it.context} if it.context else {})}
                     for i, it in enumerate(batch)]
            reqs.append((cid, build_request(model, plan.system_prompt, items, self.s.effort_long)))
            models[cid], chosen[cid] = model, batch
        if not reqs:
            return
        bid = self.translator.submit_batch(reqs)
        self.log(f"Đã gửi {len(reqs)} lô theo chế độ tiết kiệm (Batch API). Có thể mất tới 24 giờ...")
        self.translator.wait_batch(bid, progress=self.progress, cancelled=self._cancel.is_set)
        budget.reserved = 0.0
        for cid, res in self.translator.batch_results(bid, models):
            budget.spent += res.usd
            for i, it in enumerate(chosen[cid]):
                if self._accept(it, res.translations.get(str(i)), res.model):
                    rep.translated += 1 + sum(1 for g in it.group if g.translation)
        self.log(f"Batch xong: chi phí thực ${budget.spent:.4f}")

    # ------------------------------------------------------------------ 4. ghi file
    def apply(self, plan: Plan, rep: RunReport | None = None) -> RunReport:
        rep = rep or RunReport()
        mapping: dict[str, str] = {}
        for u in plan.units:
            lead, core, trail = _split_ws(u.source)
            it = plan.items.get(core)
            if it and it.translation:
                t = it.translation
                if self.s.strip_diacritics:
                    t = placeholders.strip_vietnamese_diacritics(t)
                mapping[u.source] = lead + t + trail
        by_file: dict[Path, list[TextUnit]] = defaultdict(list)
        for u in plan.units:
            by_file[u.file].append(u)
        handlers = {t.path: t.handler for t in plan.info.targets}
        in_pak = {d for _, d in self._pak_dirs}
        for path, units in by_file.items():
            if not any(u.source in mapping for u in units):
                continue
            handler = handlers[path]
            is_work = any(d in path.parents for d in in_pak)
            # file đi kèm bộ ghi tạo thêm cạnh file đích (vd. .utoc/.ucas của gói vá UE5): sao lưu trước khi ghi
            extras = handler.extra_outputs(path) if hasattr(handler, "extra_outputs") else []
            try:
                own = getattr(handler, "manages_backup", False)   # bộ ghi tự sao lưu (gói lớn chỉ nối thêm)
                if not is_work and not own:
                    self.backup.backup(path)
                    for x in extras:
                        self.backup.backup(x)
                if handler.write(path, units, mapping):
                    rep.files_written += 1
                    if not is_work and not own:
                        self.backup.record_written(path)
                        for x in extras:
                            self.backup.record_written(x)
                    if isinstance(handler, RenpyHandler):
                        for extra in handler.files_to_delete_after_write(path):
                            self.backup.backup(extra)
                            extra.unlink()
                            self.backup.record_written(extra)
            except Exception as e:
                self.log(f"Không ghi được {path.name}: {e}")
        done: set[int] = set()
        for t in plan.info.targets:          # bước hoàn tất của bộ ghi (vd. thêm chữ có dấu vào font của game)
            h = t.handler
            if id(h) in done or not hasattr(h, "finalize"):
                continue
            done.add(id(h))
            try:
                h.finalize(self.backup, self.log)
            except Exception as e:
                self.log(f"Không hoàn tất bước sau khi ghi ({h.name}): {e}")
        self._repack(rep)
        rep.font_problems = self.check_fonts(plan.info)
        self.log(f"Đã ghi {rep.files_written} file. Bản gốc được sao lưu tại {self.backup.dir}")
        return rep

    def _repack(self, rep: RunReport) -> None:
        repak = find_repak(tools_dir())
        for pak, out in self._pak_dirs:
            mod = pak.parent / f"zz_GameVietsub_{pak.stem}_P.pak"
            self.backup.backup(mod)
            if repak and repak_pack(repak, out, mod):
                self.backup.record_written(mod)
                self.log(f"Đã tạo gói {mod.name} (game đọc gói _P sau cùng nên bản dịch được ưu tiên).")
            else:
                self.log(f"Không đóng gói lại được {pak.name}.")

    # ------------------------------------------------------------------ font
    def check_fonts(self, info: EngineInfo) -> list[dict]:
        problems = []
        for f in info.fonts:
            r = check_font_file(f)
            if r["missing"] is None:
                continue
            if r["missing"]:
                problems.append(r)
                self.log(f"⚠ Font {f.name} thiếu {len(r['missing'])} ký tự tiếng Việt (vd. {''.join(r['missing'][:8])}).")
        return problems

    def game_fonts(self, info: EngineInfo):
        """Các font của game để xem trước chữ tiếng Việt (file rời và font trong .assets của Unity)."""
        from .fonts import collect_game_fonts
        data_dir = None
        if info.engine.startswith("Unity"):
            data_dir = next((p for p in self.root.glob("*_Data") if p.is_dir()), None)
        return collect_game_fonts(list(info.fonts), data_dir)

    # ------------------------------------------------------------------ chế độ "Không sửa file game"
    def apply_runtime(self, plan: Plan, rep: RunReport | None = None, live: bool = True) -> RunReport:
        """Không ghi vào file game: cài plugin dịch (BepInEx + XUnity) và ghi bản dịch ra file của plugin."""
        from . import runtime
        rep = rep or RunReport()
        pairs = {it.core: it.translation for it in plan.items.values()
                 if it.translation and it.translation != it.core}
        try:
            added = runtime.install(self.root, live=live, strip_diacritics=self.s.strip_diacritics)
        except runtime.RuntimeError_ as e:
            rep.messages.append(str(e))
            self.log(f"⚠ {e}")
            return rep
        if added:
            self.log(f"Đã cài plugin dịch khi chạy ({len(added)} file, không sửa file nào của game).")
        n = runtime.write_translations(self.root, pairs)
        rep.files_written = 1
        self.log(f"Đã ghi {n:,} câu vào file bản dịch của plugin. Trong game bấm Alt+T để bật/tắt tiếng Việt.")
        return rep

    def translate_texts(self, texts: list[str]) -> tuple[dict[str, str], float]:
        """Dịch các câu gặp khi đang chơi (bộ nhớ dịch -> từ điển -> tên riêng -> AI). Trả về (bản dịch, tiền)."""
        units = [TextUnit(Path("live"), str(i), t) for i, t in enumerate(texts)]
        plan = self.plan(EngineInfo("Unity", self.root), units)
        spent = 0.0
        if plan.batches:
            rep = self.translate(plan, workers=2)
            spent = rep.spent_usd
        out = {}
        for t in texts:
            lead, core, trail = _split_ws(t)
            it = plan.items.get(core)
            if it and it.translation:
                out[t] = lead + it.translation + trail
        return out, spent

    def apply_font(self, game_fonts, new_font: Path) -> int:
        """Thay các font của game bằng `new_font` (sao lưu trước, khôi phục được)."""
        from .formats.unity import replace_embedded_font
        n = 0
        files = [f.path for f in game_fonts if f.kind == "file"]
        if files:
            n += self.replace_fonts(files, new_font)
        by_assets: dict[Path, set[str]] = defaultdict(set)
        for f in game_fonts:
            if f.kind == "unity":
                by_assets[f.path].add(f.name)
        data = new_font.read_bytes()
        for assets, names in by_assets.items():
            try:
                self.backup.backup(assets)
                k = replace_embedded_font(assets, names, data)
                self.backup.record_written(assets)
                n += k
                self.log(f"Đã thay {k} font trong {assets.name}")
            except Exception as e:
                self.log(f"Không thay được font trong {assets.name}: {e}")
        return n

    def replace_fonts(self, fonts: list[Path], new_font: Path) -> int:
        n = 0
        for f in fonts:
            self.backup.backup(f)
            replace_font(f, new_font)
            self.backup.record_written(f)
            n += 1
            self.log(f"Đã thay font {f.name}")
        return n

    # ------------------------------------------------------------------ khôi phục
    def restore(self) -> tuple[int, int]:
        ok, skipped = self.backup.restore(log=self.log)
        self.log(f"Đã khôi phục {ok} file gốc" + (f", bỏ qua {skipped} file đã bị game cập nhật." if skipped else "."))
        return ok, skipped

    def reapply_translation(self) -> int:
        snaps = self.backup.snapshots()
        if not snaps:
            return 0
        return self.backup.reapply(snaps[0], log=self.log)
