#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ПЕНТАДА v1.0 — конечный автомат знания.

Эмерджентный синтез трёх прототипов и их ревизии:
  «Немой свидетель»     -> алфавит: append-only хеш-цепочка свидетельств (формат совместим)
  «Дисциплина мышления» -> достаточность: пробелы, замыкание, скаляры
  «Устройство» v0.2     -> байесовский выбор и пересмотр весов
  Ревизия v0.2          -> P0-дефекты превращены в охранные условия (guards)

Состояния (аналог statechart Харела: переход = событие [охрана] / действие):
  РАЗЛИЧИТЬ    — мир подал сигнал: вскрывать пробелы
  ПРЕДПОЛОЖИТЬ — пробелы вскрыты: нужно >=2 конкурирующих гипотез
  ИСПЫТАТЬ     — гипотез достаточно: нужны различающие испытания
  ЗАПИСАТЬ     — испытание совершилось: результат обязан лечь в цепочку
  ПЕРЕСМОТРЕТЬ — веса пересчитаны: судить о достаточности
  ЗАМКНУТО     — достаточное замыкание (терминальное; пробуждается новым наблюдением)
  ОСТАНОВ      — отказ: порванная цепочка, явный останов, нет пробела
  ОКАМЕНЕЛОСТЬ — frozen-состояние (архивные репо; не пробуждается)

Использование:
  python3 pentad.py --selftest
  python3 pentad.py --replay dm/ledger.jsonl
  python3 pentad.py --tick dm/ledger.jsonl --observe URL --emit dm/state.json
  python3 pentad.py --frozen --emit dm/state.json
"""
import argparse, hashlib, json, math, os, sys, urllib.request
from datetime import datetime, timezone

EPS = 0.05                      # как в device.js: цена несовпадения прогноза
GENESIS = "0" * 64              # генезис цепочки — как у «Немого свидетеля»
STATES = ("РАЗЛИЧИТЬ", "ПРЕДПОЛОЖИТЬ", "ИСПЫТАТЬ", "ЗАПИСАТЬ",
          "ПЕРЕСМОТРЕТЬ", "ЗАМКНУТО", "ОСТАНОВ", "ОКАМЕНЕЛОСТЬ")
TERMINAL = {"ЗАМКНУТО", "ОСТАНОВ", "ОКАМЕНЕЛОСТЬ"}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def seal(entry):
    body = {k: v for k, v in entry.items() if k != "h"}
    return sha(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def read_ledger(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def append(path, entry):
    led = read_ledger(path)
    entry["n"] = len(led) + 1
    entry["prev"] = led[-1]["h"] if led else GENESIS
    entry["h"] = seal(entry)
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
    return entry


def verify_chain(led):
    """Совместимо с verify() Свидетеля: n, prev, h; возвращает (ok, n, head)."""
    prev = GENESIS
    for i, e in enumerate(led, 1):
        if e.get("n") != i or e.get("prev") != prev or e.get("h") != seal(e):
            return False, i, prev
        prev = e["h"]
    return True, len(led), prev


# ---------------------------------------------------------------- алфавит ---
# Свидетельства независимы <=> разные src. Две записи одного src — один голос
# (ревизия v0.2, дефект 7.1: копия измерения не есть второе подтверждение).
# Прогнозы гипотез привязаны к конкретному ИСПЫТАНИЮ (test), а голосование —
# к источнику (src): один датчик даёт один голос, сколько бы раз он ни тикнул.

def evidence_groups(led):
    """{src: {test: [исходы]}} — испытания, сгруппованные по источникам."""
    groups = {}
    for e in led:
        if e.get("type") != "испытание":
            continue
        src = e.get("src", "?")
        t = e.get("data", {}).get("test") or "по-умолчанию"
        o = e.get("data", {}).get("outcome")
        groups.setdefault(src, {}).setdefault(t, []).append(o)
    return groups


def group_verdict(outcomes):
    """Один тест: все исходы одинаковы -> исход; разные -> КОНФЛИКТ."""
    vals = {o for o in outcomes if o in ("да", "нет")}
    if len(vals) > 1:
        return "КОНФЛИКТ"
    return vals.pop() if vals else "неясно"


def source_report(led):
    """{src: {test: вердикт}} — один источник = один голос."""
    rep = {}
    for src, tests in evidence_groups(led).items():
        rep[src] = {t: group_verdict(os_) for t, os_ in tests.items()}
    return rep


def conflicting_sources(rep):
    return [s for s, tests in rep.items() if "КОНФЛИКТ" in tests.values()]


def like(pred, o):
    """Собственное (нормированное) правдоподобие: сумма по исходам всегда 1.
    Прогноз совпал -> 1-EPS; прогнозировал и промахнулся -> EPS;
    без прогноза -> 0.5/0.5 (равномерное: «не различает» = собственное распределение).
    Именно здесь device.js возвращал 1.0 на каждый исход (сумма 2 -> мнимая плотность)
    и получал отрицательный информационный выигрыш (дефект 7.2)."""
    if pred == o:
        return 1 - EPS
    return EPS if pred in ("да", "нет") else 0.5


def posterior(led):
    """Веса гипотез по испытаниям НЕЗАВИСИМЫХ источников (исправление 7.1):
    конфликтный источник не голосует; каждый тест внутри источника учитывается
    по своему прогнозу preds[test]."""
    hyps = [e for e in led if e.get("type") == "гипотеза"]
    if not hyps:
        return {}
    rep = source_report(led)
    w = {h["data"]["id"]: 1.0 / len(hyps) for h in hyps}
    for h in hyps:
        preds = h["data"].get("preds", {})
        for src, tests in rep.items():
            if "КОНФЛИКТ" in tests.values():
                continue  # источник противоречит сам себе — голос не учитывается
            for t, o in tests.items():
                if o in ("да", "нет"):
                    w[h["data"]["id"]] *= like(preds.get(t), o)
    s = sum(w.values()) or 1.0
    return {k: round(v / s, 6) for k, v in w.items()}


def entropy(w):
    return -sum(p * math.log2(p) for p in w if p > 0)


def info_gain(hyps, w, pred_by_id):
    """Ожидаемая информационная выгода испытания (исправление дефекта 7.2:
    вероятности исходов нормируются -> IG >= 0 всегда)."""
    ids = [h["data"]["id"] for h in hyps]
    base = [w[i] for i in ids if i in w]
    g = entropy(base) if base else 0.0
    for o in ("да", "нет"):
        l = [w[i] * like(pred_by_id.get(i), o) for i in ids if i in w]
        s = sum(l)
        if s > 0:
            g -= s * entropy([x / s for x in l])
    return g


# ------------------------------------------------- функция переходов delta ---
def replay(led):
    """Детерминированный прогон: S_{t+1} = delta(S_t, свидетельство)."""
    state = "РАЗЛИЧИТЬ"
    history = []
    flags, notes = [], []
    open_gaps, closed_gaps, hyp_ids = [], [], []
    verdict_chain = verify_chain(led)
    if not verdict_chain[0]:
        state = "ОСТАНОВ"
        flags.append("TAMPERED")
        history.append({"n": 0, "state": state, "note": "цепочка порвана"})
        return state, history, flags, notes, open_gaps, verdict_chain

    for e in led:
        etype = e.get("type")
        n = e.get("n")
        if state == "ОКАМЕНЕЛОСТЬ":
            notes.append(f"#{n}: {etype} проигнорировано — автомат заморожен")
            continue
        if state == "ОСТАНОВ":
            notes.append(f"#{n}: {etype} проигнорировано — автомат остановлен")
            continue
        if etype == "останов":
            state = "ОСТАНОВ"
            notes.append(f"#{n}: явный останов")
        elif etype == "наблюдение":
            if state == "ЗАМКНУТО":
                state = "РАЗЛИЧИТЬ"
                notes.append(f"#{n}: мир изменился — цикл перезапущен")
            # иначе наблюдение — топливо, а не переход
        elif etype == "различение":
            gaps = e.get("data", {}).get("gaps", [])
            for g in gaps:
                if g not in open_gaps:
                    open_gaps.append(g)
            if not open_gaps:
                state = "ОСТАНОВ"
                notes.append(f"#{n}: различение без пробелов — нет движения")
            else:
                state = "ПРЕДПОЛОЖИТЬ"
        elif etype == "гипотеза":
            hid = e.get("data", {}).get("id")
            if hid and hid not in hyp_ids:
                hyp_ids.append(hid)
            if len(hyp_ids) >= 2:
                state = "ИСПЫТАТЬ"
            else:
                state = "ПРЕДПОЛОЖИТЬ"
        elif etype == "испытание":
            data = e.get("data", {})
            # ОХРАНА G1: одна гипотеза не проверяется, а только подтверждается
            if len(hyp_ids) < 2:
                flags.append("НЕРАЗЛИЧИМО")
                notes.append(f"#{n}: испытание отброшено — гипотез {len(hyp_ids)} < 2")
                state = "ПРЕДПОЛОЖИТЬ"
                continue
            for g in data.get("gaps_closed", []):
                if g in open_gaps and g not in closed_gaps:
                    closed_gaps.append(g)
            state = "ЗАПИСАТЬ"
        elif etype == "пересмотр":
            state = "ПЕРЕСМОТРЕТЬ"
            rep = source_report(led[:n])
            conflicts = conflicting_sources(rep)
            indep = len([s for s in rep if s not in conflicts])
            if conflicts:
                flags.append("КОНФЛИКТ_ИСТОЧНИКА")
            # ОХРАНА G3: замыкание запрещено при незакрытых пробелах
            if set(open_gaps) != set(closed_gaps):
                state = "ИСПЫТАТЬ"
                notes.append(f"#{n}: пробелы не закрыты: {sorted(set(open_gaps) - set(closed_gaps))}")
            elif indep < 2:
                state = "РАЗЛИЧИТЬ"
                notes.append(f"#{n}: независимых источников {indep} < 2 — нужно ещё")
            else:
                state = "ЗАМКНУТО"
                notes.append(f"#{n}: достаточное замыкание ({indep} независимых источников)")
        else:
            notes.append(f"#{n}: неизвестный тип «{etype}» — проигнорировано")
        history.append({"n": n, "state": state, "event": etype})

    if not led:
        history.append({"n": 0, "state": state, "note": "свидетельств нет"})
    return state, history, flags, notes, open_gaps, verdict_chain


# --------------------------------------------------------------- наблюдение ---
OBSERVE_FIELDS = {
    "/users/": ("login", "public_repos", "updated_at"),
    "/repos/": ("pushed_at", "default_branch", "archived", "size"),
}


def observe(url):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    fields = None
    rest = url.replace("https://api.github.com", "")
    for prefix, keys in OBSERVE_FIELDS.items():
        if rest.startswith(prefix):
            fields = keys
            break
    if fields:
        return {k: data.get(k) for k in fields}
    return {"head": sha(json.dumps(data, sort_keys=True)[:1024].encode())}


def tick(ledger, observe_url, emit):
    """Шаг автомата: наблюдение мира -> (изменился?) -> событие в цепочку -> состояние."""
    led = read_ledger(ledger)
    fresh = observe(observe_url)
    last = None
    for e in led:
        if e.get("type") == "наблюдение" and e.get("src") == observe_url:
            last = e.get("data")
    changed = last != fresh
    if changed:
        append(ledger, {"type": "наблюдение", "t": now(), "src": observe_url,
                        "data": fresh, "note": "мир изменился — автомат сработал"})
        led = read_ledger(ledger)
    state, history, flags, notes, open_gaps, chain = replay(led)
    rep = source_report(led)
    snap = {
        "spec": "pentad-v1",
        "state": state,
        "chain": {"ok": chain[0], "n": chain[1], "head": (chain[2] or "")[:16]},
        "flags": flags,
        "open_gaps": open_gaps,
        "independent_groups": len([s for s in rep if s not in conflicting_sources(rep)]),
        "sources": rep,
        "weights": posterior(led),
        "history_tail": history[-8:],
        "notes": notes[-8:],
        "ts": now(),
    }
    if emit:
        d = os.path.dirname(os.path.abspath(emit))
        os.makedirs(d, exist_ok=True)
        with open(emit, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 2 if changed else 0


# ------------------------------------------------------------------ испытания ---
def _demo_ledger(tmp, scenario):
    path = os.path.join(tmp, "ledger.jsonl")
    if os.path.exists(path):
        os.remove(path)
    for entry in scenario:
        append(path, dict(t=now(), **entry))
    return path


def selftest():
    import tempfile
    fails = []

    def check(name, cond, detail=""):
        print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
        if not cond:
            fails.append(name)

    with tempfile.TemporaryDirectory() as tmp:
        # 1. полный цикл -> ЗАМКНУТО, цепочка цела
        p = _demo_ledger(tmp, [
            {"type": "наблюдение", "src": "мир", "data": {"x": 1}},
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"истA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"истA": "нет"}}},
            {"type": "испытание", "src": "истA", "data": {"outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"outcome": "да"}},
            {"type": "пересмотр", "data": {"note": "веса пересчитаны"}},
        ])
        st, hist, flags, notes, gaps, chain = replay(read_ledger(p))
        check("полный цикл даёт ЗАМКНУТО", st == "ЗАМКНУТО", st)
        check("цепочка цела", chain[0] and chain[1] == 7)

        # 1b. веса различают гипотезы по прогнозам на испытания
        p = _demo_ledger(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да", "tB": "нет"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет", "tB": "да"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tB", "outcome": "нет"}},
            {"type": "пересмотр", "data": {}},
        ])
        led1 = read_ledger(p)
        w1 = posterior(led1)
        check("прогнозы различают гипотезы (h1 > 0.9)", w1.get("h1", 0) > 0.9, str(w1))

        # 2. одна гипотеза не проверяется (дефект 7.1 / next() device.js)
        p = _demo_ledger(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"истA": "да"}}},
            {"type": "испытание", "src": "истA", "data": {"outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"outcome": "да"}},
            {"type": "пересмотр", "data": {}},
        ])
        st, hist, flags, notes, gaps, chain = replay(read_ledger(p))
        check("одна гипотеза: испытание отброшено, НЕРАЗЛИЧИМО",
              st != "ЗАМКНУТО" and "НЕРАЗЛИЧИМО" in flags, f"{st}/{flags}")

        # 3. зависимые свидетельства не дают ложной уверенности (контрпример ревизии 7.1)
        p = _demo_ledger(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"сенсор": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"сенсор": "нет"}}},
            {"type": "испытание", "src": "один-датчик", "data": {"test": "сенсор", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "один-датчик", "data": {"test": "сенсор", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "пересмотр", "data": {}},
        ])
        led = read_ledger(p)
        st, *_ = replay(led)
        rep = source_report(led)
        w = posterior(led)
        check("две копии одного датчика = один голос",
              rep.get("один-датчик") == {"сенсор": "да"} and len(rep) == 1, str(rep))
        check("ложное ЗАМКНУТО не возникает", st != "ЗАМКНУТО", st)
        check("вес не раздувается повтором датчика", abs(w.get("hA", 0) - 0.95) < 0.01, str(w))

        # 4. выигрыш с гипотезой без прогноза >= 0 (дефект 7.2: отрицательный IG)
        w = {"hA": 0.5, "hB": 0.5}
        ig = info_gain([{"data": {"id": "hA"}}, {"data": {"id": "hB"}}], w, {"hA": "да", "hB": None})
        check("информационный выигрыш нормирован (IG >= 0)", ig >= 0.0, f"IG={ig}")

        # 5. незакрытый пробел запрещает замыкание (дефект 5.4 ревизии)
        p = _demo_ledger(tmp, [
            {"type": "различение", "data": {"gaps": ["g1", "g2"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"истA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"истA": "нет"}}},
            {"type": "испытание", "src": "истA", "data": {"outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"outcome": "да"}},
            {"type": "пересмотр", "data": {}},
        ])
        st, hist, flags, notes, gaps, chain = replay(read_ledger(p))
        check("критический пробел блокирует ЗАМКНУТО", st == "ИСПЫТАТЬ", st)

        # 6. подделка середины цепочки обнаруживается (наследие Свидетеля: TAMPERED)
        p = _demo_ledger(tmp, [
            {"type": "наблюдение", "src": "мир", "data": {"x": 1}},
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"истA": "да"}}},
        ])
        led = read_ledger(p)
        led[1]["data"]["gaps"] = ["ПОДМЕНА"]
        check("подделка записи обнаружена", verify_chain(led)[0] is False)

        # 7. детерминизм: два прогона дают одно состояние
        p = _demo_ledger(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"истA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"истA": "нет"}}},
        ])
        a = replay(read_ledger(p))[0]
        b = replay(read_ledger(p))[0]
        check("детерминизм прогона", a == b == "ИСПЫТАТЬ", f"{a}/{b}")

        # 8. различение без пробелов = ОСТАНОВ (нет движения без неизвестного)
        p = _demo_ledger(tmp, [{"type": "различение", "data": {"gaps": []}}])
        st3, *_ = replay(read_ledger(p))
        check("различение без пробелов = ОСТАНОВ", st3 == "ОСТАНОВ", st3)

        # 9. противоречивый источник: голос не учитывается, веса не трогаются
        p = _demo_ledger(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"сенсор": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"сенсор": "нет"}}},
            {"type": "испытание", "src": "s", "data": {"test": "сенсор", "outcome": "да"}},
            {"type": "испытание", "src": "s", "data": {"test": "сенсор", "outcome": "нет"}},
        ])
        led9 = read_ledger(p)
        rep9 = source_report(led9)
        w9 = posterior(led9)
        check("конфликт источника виден",
              rep9.get("s", {}).get("сенсор") == "КОНФЛИКТ", str(rep9))
        check("конфликтный источник не голосует", w9 == {"hA": 0.5, "hB": 0.5}, str(w9))

    print(f"\nитог: {'ВСЕ ИСПЫТАНИЯ ПРОЙДЕНЫ' if not fails else 'ОТКАЗ: ' + ', '.join(fails)}")
    return 1 if fails else 0


# ------------------------------------------------------------------- CLI ---
def main():
    ap = argparse.ArgumentParser(description="ПЕНТАДА — конечный автомат знания")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--replay", metavar="LEDGER")
    ap.add_argument("--tick", metavar="LEDGER")
    ap.add_argument("--observe", metavar="URL")
    ap.add_argument("--emit", metavar="STATE_JSON")
    ap.add_argument("--frozen", action="store_true", help="пометить узел окаменелостью")
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())
    if args.frozen:
        snap = {"spec": "pentad-v1", "state": "ОКАМЕНЕЛОСТЬ",
                "chain": {"ok": None, "n": None, "head": None},
                "note": "узел заморожен; автомат не пробуждается", "ts": now()}
        if args.emit:
            with open(args.emit, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=2)
                f.write("\n")
        print(json.dumps(snap, ensure_ascii=False))
        return
    if args.replay:
        led = read_ledger(args.replay)
        state, hist, flags, notes, gaps, chain = replay(led)
        rep = source_report(led)
        print(json.dumps({"state": state, "chain_ok": chain[0], "events": chain[1],
                          "flags": flags, "open_gaps": gaps,
                          "independent_groups": len([s for s in rep if s not in conflicting_sources(rep)]),
                          "sources": rep,
                          "weights": posterior(led)}, ensure_ascii=False, indent=2))
        return
    if args.tick:
        sys.exit(tick(args.tick, args.observe or "https://api.github.com", args.emit))
    ap.print_help()


if __name__ == "__main__":
    main()
