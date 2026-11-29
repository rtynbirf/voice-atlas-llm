#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ПЕНТАДА v1.2 — конечный автомат знания (исполняемое ядро дисциплины).

Эмерджентный синтез: «Немой свидетель» (алфавит: append-only хеш-цепочка),
«Дисциплина мышления» (пробелы/замыкание), «Устройство» (байесовский пересмотр),
ревизия v0.2 (P0-дефекты -> охраны) и план v0.2.2 (раздел 13 ревизии).

Законы v1.2 (добавлены к охранам G1–G5):
  W1. Версии гипотез: H^(v) = (statement, preds, model_h). Испытание привязано
      к версии на момент испытания (снимок) либо явным data.hyp_ver; для ТЕКУЩЕЙ
      версии весит только испытание, привязанное к ней. Правка гипотезы = новое
      событие с новым ver (журнал append-only).
  W2. Статусы испытаний: EXECUTED / TEST_NOT_EXECUTED / MISSING_OBSERVATION /
      INVALID_OBSERVATION / TEST_INCONCLUSIVE. Голосуют только EXECUTED с
      исходом да/нет. «неизвестно» в ПРОГНОЗЕ гипотезы — это не статус наблюдения:
      прогноз просто не различает (0.5/0.5, собственное распределение).
  W3. Граф зависимостей: испытания одного src — одна группа; общая dep
      (data.deps) объединяет источники в одну группу. Внутри группы повтор
      измерения (тот же test + исход) считается один раз; противоречие внутри
      группы (КОНФЛИКТ) глушит весь источник.
  W4. Вороты замыкания по свидетельствам: пересмотр обязан нести data.gates
      со ссылками на существующие события (испытание/наблюдение). Флажок без
      ссылки — не замыкание.
  W5. Информативность = ΔH (снижение энтропии весов), а не экстремальность уверенности.
  W6. Выбор следующего испытания по EIG: исполненные исключаются, EIG >= 0
      (собственные правдоподобия).
  W7. Скаляры измеряются из журнала (доля, бит) с процедурой, не назначаются.
  W8. Граф происхождения строится из журнала: Ledger = история событий,
      Graph = сеть отношений (цепь / проверяет-версию / закрывает / зависит-от).

Совместимость: ledger v1.0 (без ver/статусов/воротов) воспроизводится честно —
вороты v1.2 потребуют нового пересмотра со ссылками на свидетельства.

CLI:
  python3 pentad.py --selftest
  python3 pentad.py --replay dm/ledger.jsonl
  python3 pentad.py --tick dm/ledger.jsonl --observe URL --emit dm/state.json
  python3 pentad.py --graph dm/ledger.jsonl --emit dm/graph.json
  python3 pentad.py --frozen --emit dm/state.json
"""
import argparse, hashlib, json, math, os, sys, urllib.request
from datetime import datetime, timezone

EPS = 0.05
GENESIS = "0" * 64
STATES = ("РАЗЛИЧИТЬ", "ПРЕДПОЛОЖИТЬ", "ИСПЫТАТЬ", "ЗАПИСАТЬ",
          "ПЕРЕСМОТРЕТЬ", "ЗАМКНУТО", "ОСТАНОВ", "ОКАМЕНЕЛОСТЬ")
EXEC_STATUSES = ("EXECUTED", "TEST_NOT_EXECUTED", "MISSING_OBSERVATION",
                 "INVALID_OBSERVATION", "TEST_INCONCLUSIVE")
OBSERVE_FIELDS = {
    "/users/": ("login", "public_repos", "updated_at"),
    "/repos/": ("pushed_at", "default_branch", "archived", "size"),
}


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
    prev = GENESIS
    for i, e in enumerate(led, 1):
        if e.get("n") != i or e.get("prev") != prev or e.get("h") != seal(e):
            return False, i, prev
        prev = e["h"]
    return True, len(led), prev


# ------------------------------------------------------------- версии гипотез ---
def collect_versions(led):
    """{id: {ver: preds}} — все версии по порядку появления."""
    versions = {}
    for e in led:
        if e.get("type") != "гипотеза":
            continue
        d = e.get("data", {})
        hid = d.get("id")
        if hid:
            versions.setdefault(hid, {})[d.get("ver", 1)] = d.get("preds", {})
    return versions


def latest_versions(versions):
    return {h: max(v) for h, v in versions.items()}


def _bindings(led):
    """{index: {id: ver}} — версия каждой гипотезы на момент испытания."""
    cur, out = {}, {}
    for i, e in enumerate(led):
        t = e.get("type")
        if t == "гипотеза":
            d = e.get("data", {})
            cur[d.get("id")] = d.get("ver", 1)
        elif t == "испытание":
            explicit = (e.get("data", {}) or {}).get("hyp_ver")
            out[i] = dict(explicit) if explicit else dict(cur)
    return out


# --------------------------------------------------- группы зависимых источников ---
def dependency_groups(led):
    """Группы: один src — одна группа; общая dep объединяет. Повтор измерения
    (тот же test + тот же исход) внутри группы считается один раз; противоречие
    по одному test -> КОНФЛИКТ, группа молчит."""
    raw = []
    for i, e in enumerate(led):
        if e.get("type") != "испытание":
            continue
        d = e.get("data", {})
        # голосуют только исполненные испытания с бинарным исходом (W2):
        # MISSING/INVALID/NOT_EXECUTED/INCONCLUSIVE вообще не образуют голосов
        st = d.get("status") or "EXECUTED"
        if st != "EXECUTED" or d.get("outcome") not in ("да", "нет"):
            continue
        raw.append((i, e.get("src", "?"), d.get("test") or "по-умолчанию",
                    d.get("outcome"), set(d.get("deps") or [])))
    parent = {s: s for _, s, _, _, _ in raw}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    seen = {}
    for _, s, _, _, ds in raw:
        for x in ds:
            if x in seen and find(seen[x]) != find(s):
                parent[find(seen[x])] = find(s)
            seen.setdefault(x, s)

    groups = {}
    for i, s, t, o, ds in raw:
        g = groups.setdefault(find(s), {"srcs": set(), "tests": {},
                                        "indexes": [], "deps": set()})
        g["srcs"].add(s)
        g["indexes"].append(i)
        g["deps"] |= ds
        if o in ("да", "нет"):
            if t in g["tests"] and g["tests"][t] != o:
                g["tests"][t] = "КОНФЛИКТ"
            elif t not in g["tests"]:
                g["tests"][t] = o
    return list(groups.values())


def like(pred, o):
    """Собственное правдоподобие: сумма по исходам = 1. Прогноз совпал -> 1-EPS;
    промах -> EPS; «неизвестно»/нет прогноза -> 0.5/0.5 (не различает — это
    свойство МОДЕЛИ, не статус наблюдения)."""
    if pred == o:
        return 1 - EPS
    return EPS if pred in ("да", "нет") else 0.5


def entropy(w):
    return -sum(p * math.log2(p) for p in w if p > 0)


def posterior(led):
    """Веса ТЕКУЩИХ версий гипотез: голосуют только группы без КОНФЛИКТА,
    только EXECUTED с исходом да/нет, повтор измерения — один голос,
    испытание весит для версии, к которой привязано."""
    versions = collect_versions(led)
    if not versions:
        return {}
    latest = latest_versions(versions)
    order = list(versions.keys())
    w = {h: 1.0 / len(order) for h in order}
    bindings = _bindings(led)
    for g in dependency_groups(led):
        if "КОНФЛИКТ" in g["tests"].values():
            continue
        for t, o in g["tests"].items():
            if o not in ("да", "нет"):
                continue
            i_first = None
            for i in g["indexes"]:
                if (led[i].get("data", {}).get("test") or "по-умолчанию") == t:
                    i_first = i
                    break
            b = bindings.get(i_first, {})
            for h in order:
                bv = b.get(h)
                if bv is None or bv != latest[h]:
                    continue
                w[h] *= like(versions[h][bv].get(t), o)
    s = sum(w.values()) or 1.0
    return {k: round(v / s, 6) for k, v in w.items()}


def eig_table(led, w, exclude_executed=True):
    """EIG по неисполненным испытаниям (W6): EIG = H(w) − Σ_o P(o)·H(w|o) >= 0."""
    versions = collect_versions(led)
    latest = latest_versions(versions)
    executed = set()
    if exclude_executed:
        for e in led:
            if e.get("type") == "испытание" and \
               (e.get("data", {}).get("status") or "EXECUTED") == "EXECUTED":
                executed.add(e.get("data", {}).get("test") or "по-умолчанию")
    candidates = set()
    for h, ver in latest.items():
        candidates |= set(versions[h][ver].keys())
    out = []
    for t in sorted(candidates - executed):
        base = [w[h] for h in w]
        g = entropy(base) if base else 0.0
        for o in ("да", "нет"):
            l = [w[h] * like(versions[h][latest[h]].get(t), o) for h in w]
            s = sum(l)
            if s > 0:
                g -= s * entropy([x / s for x in l])
        out.append({"test": t, "eig": round(max(0.0, g), 6)})
    return sorted(out, key=lambda x: -x["eig"])


# ------------------------------------------------------------- измеримые скаляры ---
def measured_scalars(led, w, chain_ok):
    tests = [e for e in led if e.get("type") == "испытание"]
    executed = [e for e in tests
                if (e.get("data", {}).get("status") or "EXECUTED") == "EXECUTED"
                and e.get("data", {}).get("outcome") in ("да", "нет")]
    groups = dependency_groups(led)
    n_src = len(groups)
    indep = sum(1 for g in groups
                if "КОНФЛИКТ" not in g["tests"].values()
                and any(v in ("да", "нет") for v in g["tests"].values()))
    consistent = sum(1 for g in groups if "КОНФЛИКТ" not in g["tests"].values())
    h0 = math.log2(len(w)) if len(w) > 1 else 0.0
    dh = (h0 - entropy(list(w.values()))) if w and h0 > 0 else 0.0
    return {
        "прослеживаемость": {"value": 1.0 if chain_ok else 0.0,
                             "unit": "доля", "procedure":
                             "доля событий, чья печать h и связь prev сошлись при verify_chain"},
        "проверяемость": {"value": round(len(executed) / len(tests), 4) if tests else None,
                          "unit": "доля", "procedure":
                          "испытания со статусом EXECUTED и исходом да/нет / все испытания"},
        "информативность": {"value": round(max(0.0, dh) / h0, 4) if h0 > 0 else None,
                            "unit": "доля сниженной энтропии", "procedure":
                            "ΔH = log2(k) − H(веса); экстремальность уверенности не считается"},
        "независимость": {"value": round(indep / n_src, 4) if n_src else None,
                          "unit": "доля групп", "procedure":
                          "группы зависимых источников с голосом / все группы"},
        "согласованность": {"value": round(consistent / n_src, 4) if n_src else None,
                            "unit": "доля групп", "procedure":
                            "группы без внутреннего КОНФЛИКТА / все группы"},
    }


# --------------------------------------------------------- граф происхождения (W8) ---
def build_graph(led):
    bindings = _bindings(led)
    hyp_event = {}
    for e in led:
        if e.get("type") == "гипотеза":
            d = e.get("data", {})
            hyp_event.setdefault((d.get("id"), d.get("ver", 1)), e["n"])
    nodes, edges = [], []
    for e in led:
        n = e["n"]
        nodes.append({"id": f"n{n}", "type": e.get("type"), "src": e.get("src"),
                      "label": (e.get("data", {}).get("test")
                                or e.get("data", {}).get("id")
                                or (",".join(e.get("data", {}).get("gaps", []))
                                    or e.get("type")))})
        if n > 1:
            edges.append({"from": f"n{n-1}", "to": f"n{n}", "kind": "цепь"})
        d = e.get("data", {})
        if e.get("type") == "испытание":
            b = bindings.get(n - 1, {})
            for hid, ver in b.items():
                he = hyp_event.get((hid, ver))
                if he:
                    edges.append({"from": f"n{he}", "to": f"n{n}",
                                  "kind": "проверяет-версию",
                                  "ver": ver})
            for gref in d.get("gaps_closed", []):
                for oe in led[:n - 1]:
                    if oe.get("type") == "различение" and \
                       gref in oe.get("data", {}).get("gaps", []):
                        edges.append({"from": f"n{oe['n']}", "to": f"n{n}",
                                      "kind": "закрывает", "gap": gref})
                        break
        for dep in (d.get("deps") or []):
            if isinstance(dep, str) and dep.startswith("n") and dep[1:].isdigit():
                edges.append({"from": dep, "to": f"n{n}", "kind": "зависит-от"})
    counts = {}
    for x in edges:
        counts[x["kind"]] = counts.get(x["kind"], 0) + 1
    return {"nodes": nodes, "edges": edges, "counts": counts}


# ------------------------------------------------------------------- delta ---
def _gate_refs_ok(gates, n, led):
    """Вороты валидны, если каждая ссылка — существующее испытание/наблюдение до n."""
    detail = []
    for k, v in (gates or {}).items():
        num = None
        if isinstance(v, int):
            num = v
        elif isinstance(v, str) and v.startswith("n") and v[1:].isdigit():
            num = int(v[1:])
        if not num or num < 1 or num >= n:
            detail.append(f"{k}->{v}: ссылка не существует")
            continue
        ref = led[num - 1]
        if ref.get("type") not in ("испытание", "наблюдение"):
            detail.append(f"{k}->{v}: событие #{num} не свидетельство")
    return detail


def replay(led):
    state = "РАЗЛИЧИТЬ"
    history, flags, notes = [], [], []
    open_gaps, closed_gaps, hyp_ids = [], [], []
    chain = verify_chain(led)
    if not chain[0]:
        return ("ОСТАНОВ", [{"n": 0, "state": state, "note": "цепочка порвана"}],
                ["TAMPERED"], ["цепочка порвана — автомат остановлен"],
                open_gaps, chain)

    for e in led:
        etype, n = e.get("type"), e.get("n")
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
            state = "ИСПЫТАТЬ" if len(hyp_ids) >= 2 else "ПРЕДПОЛОЖИТЬ"
        elif etype == "испытание":
            d = e.get("data", {})
            status = d.get("status") or "EXECUTED"
            if len(hyp_ids) < 2:
                flags.append("НЕРАЗЛИЧИМО")
                notes.append(f"#{n}: испытание отброшено — гипотез {len(hyp_ids)} < 2")
                state = "ПРЕДПОЛОЖИТЬ"
            elif status not in EXEC_STATUSES:
                flags.append("INVALID_STATUS")
                notes.append(f"#{n}: неизвестный статус {status}")
                state = "ЗАПИСАТЬ"
            elif status == "TEST_NOT_EXECUTED":
                flags.append("TEST_NOT_EXECUTED")
                notes.append(f"#{n}: испытание не исполнено — голоса нет")
                state = "ЗАПИСАТЬ"
            elif status == "MISSING_OBSERVATION":
                flags.append("MISSING_OBSERVATION")
                notes.append(f"#{n}: наблюдение не получено — голоса нет")
                state = "ЗАПИСАТЬ"
            elif status == "INVALID_OBSERVATION":
                flags.append("INVALID_OBSERVATION")
                notes.append(f"#{n}: наблюдение испорчено — голоса нет")
                state = "ЗАПИСАТЬ"
            elif status == "TEST_INCONCLUSIVE" or d.get("outcome") not in ("да", "нет"):
                flags.append("TEST_INCONCLUSIVE")
                notes.append(f"#{n}: испытание неопределённое — голоса нет")
                state = "ЗАПИСАТЬ"
            else:
                for g in d.get("gaps_closed", []):
                    if g in open_gaps and g not in closed_gaps:
                        closed_gaps.append(g)
                state = "ЗАПИСАТЬ"
        elif etype == "пересмотр":
            state = "ПЕРЕСМОТРЕТЬ"
            groups = dependency_groups(led[:n])
            indep = sum(1 for g in groups
                        if "КОНФЛИКТ" not in g["tests"].values()
                        and any(v in ("да", "нет") for v in g["tests"].values()))
            if any("КОНФЛИКТ" in g["tests"].values() for g in groups):
                flags.append("КОНФЛИКТ_ИСТОЧНИКА")
            gates = e.get("data", {}).get("gates")
            if not gates:
                flags.append("ВОРОТЫ_БЕЗ_СВИДЕТЕЛЬСТВ")
                notes.append(f"#{n}: вороты не привязаны к свидетельствам — замыкание запрещено")
            else:
                bad = _gate_refs_ok(gates, n, led)
                if bad:
                    flags.append("ВОРОТЫ_БИТЫЕ")
                    notes.append(f"#{n}: вороты с дефектом: {'; '.join(bad)}")
                elif set(open_gaps) != set(closed_gaps):
                    state = "ИСПЫТАТЬ"
                    notes.append(f"#{n}: пробелы не закрыты: "
                                 f"{sorted(set(open_gaps) - set(closed_gaps))}")
                elif indep < 2:
                    state = "РАЗЛИЧИТЬ"
                    notes.append(f"#{n}: независимых групп {indep} < 2 — нужно ещё")
                else:
                    state = "ЗАМКНУТО"
                    notes.append(f"#{n}: достаточное замыкание "
                                 f"({indep} независимых групп, вороты {sorted(gates)})")
        else:
            notes.append(f"#{n}: неизвестный тип «{etype}» — проигнорировано")
        history.append({"n": n, "state": state, "event": etype})

    if not led:
        history.append({"n": 0, "state": state, "note": "свидетельств нет"})
    return state, history, flags, notes, open_gaps, chain


# ---------------------------------------------------------------- наблюдение/тик ---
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
    snap = snapshot(led)
    if emit:
        d = os.path.dirname(os.path.abspath(emit))
        os.makedirs(d, exist_ok=True)
        with open(emit, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 2 if changed else 0


def snapshot(led):
    state, history, flags, notes, open_gaps, chain = replay(led)
    w = posterior(led)
    et = eig_table(led, w)
    sc = measured_scalars(led, w, chain[0])
    versions = latest_versions(collect_versions(led))
    g = build_graph(led)
    h0 = math.log2(len(w)) if len(w) > 1 else 0.0
    return {
        "spec": "pentad-v1.2",
        "state": state,
        "chain": {"ok": chain[0], "n": chain[1], "head": (chain[2] or "")[:16]},
        "flags": sorted(set(flags)),
        "open_gaps": open_gaps,
        "hypothesis_versions": versions,
        "weights": w,
        "entropy": {"h0_bits": round(h0, 4), "h_bits": round(entropy(list(w.values())), 4) if w else 0.0,
                    "delta_h_bits": round(max(0.0, h0 - entropy(list(w.values()))), 4) if w else 0.0},
        "scalars": sc,
        "next_test": et[:3],
        "sources": [{"srcs": sorted(g["srcs"]), "tests": g["tests"],
                     "deps": sorted(g["deps"])} for g in dependency_groups(led)],
        "graph_counts": g["counts"],
        "history_tail": history[-8:],
        "notes": notes[-10:],
        "ts": now(),
    }


# ------------------------------------------------------------------ испытания ---
def _demo(tmp, scenario):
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
        # 1. полный цикл с ворота -> ЗАМКНУТО
        p = _demo(tmp, [
            {"type": "наблюдение", "src": "мир", "data": {"x": 1}},
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "ver": 1, "preds": {"tA": "да", "tB": "нет"}}},
            {"type": "гипотеза", "data": {"id": "h2", "ver": 1, "preds": {"tA": "нет", "tB": "да"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tB", "outcome": "нет"}},
            {"type": "пересмотр", "data": {"gates": {"falsify": "n5", "independent": "n6"}}},
        ])
        led = read_ledger(p)
        st, *_ , ch = replay(led)[0], *replay(led)[1:5], replay(led)[5]
        st = replay(led)[0]
        check("полный цикл с ворота даёт ЗАМКНУТО", st == "ЗАМКНУТО", st)
        check("цепочка цела", ch[0] and ch[1] == 7)

        # 2. одна гипотеза не испытывается
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tA", "outcome": "да"}},
            {"type": "пересмотр", "data": {"gates": {"a": "n3"}}},
        ])
        st, hist, flags, notes, gaps, ch = replay(read_ledger(p))
        check("одна гипотеза: НЕРАЗЛИЧИМО",
              st != "ЗАМКНУТО" and "НЕРАЗЛИЧИМО" in flags, f"{st}/{flags}")

        # 3. зависимые копии = один голос; ложное ЗАМКНУТО не возникает
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"сенсор": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"сенсор": "нет"}}},
            {"type": "испытание", "src": "датчик", "data": {"test": "сенсор", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "датчик", "data": {"test": "сенсор", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "пересмотр", "data": {"gates": {"a": "n4"}}},
        ])
        led = read_ledger(p)
        st = replay(led)[0]
        w = posterior(led)
        check("копии датчика = один голос", abs(w.get("hA", 0) - 0.95) < 0.01, str(w))
        check("ложное ЗАМКНУТО не возникает (одна группа)", st != "ЗАМКНУТО", st)

        # 4. EIG >= 0 при гипотезе без прогноза (испытание на реальном сценарии)
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t": "неизвестно"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t": "да"}}},
        ])
        led4 = read_ledger(p)
        tab = eig_table(led4, posterior(led4), exclude_executed=False)
        check("EIG нормирован (>= 0, конечен)",
              all(x["eig"] >= 0 for x in tab) and len(tab) == 1, str(tab))

        # 5. незакрытый пробел блокирует замыкание
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1", "g2"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tA", "outcome": "да"}},
            {"type": "пересмотр", "data": {"gates": {"a": "n4"}}},
        ])
        st, *_ = replay(read_ledger(p))
        check("критический пробел блокирует ЗАМКНУТО", st == "ИСПЫТАТЬ", st)

        # 6. подделка записи обнаруживается
        p = _demo(tmp, [
            {"type": "наблюдение", "src": "мир", "data": {"x": 1}},
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
        ])
        led = read_ledger(p)
        led[1]["data"]["gaps"] = ["ПОДМЕНА"]
        check("подделка записи обнаружена", verify_chain(led)[0] is False)

        # 7. детерминизм
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
        ])
        check("детерминизм прогона", replay(read_ledger(p))[0] == replay(read_ledger(p))[0] == "ИСПЫТАТЬ")

        # 8. различение без пробелов = ОСТАНОВ
        p = _demo(tmp, [{"type": "различение", "data": {"gaps": []}}])
        check("различение без пробелов = ОСТАНОВ", replay(read_ledger(p))[0] == "ОСТАНОВ")

        # 9. конфликт источника глушит группу
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"сенсор": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"сенсор": "нет"}}},
            {"type": "испытание", "src": "s", "data": {"test": "сенсор", "outcome": "да"}},
            {"type": "испытание", "src": "s", "data": {"test": "сенсор", "outcome": "нет"}},
        ])
        led9 = read_ledger(p)
        check("конфликт источника виден",
              any("КОНФЛИКТ" in g["tests"].values() for g in dependency_groups(led9)))
        check("конфликтная группа не голосует", posterior(led9) == {"hA": 0.5, "hB": 0.5})

        # 10. вороты отсутствуют -> замыкание запрещено (ревизия 8: флажок без свидетельства)
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tA", "outcome": "да"}},
            {"type": "пересмотр", "data": {}},
        ])
        st, hist, flags, notes, gaps, ch = replay(read_ledger(p))
        check("вороты без свидетельств запрещают ЗАМКНУТО",
              st != "ЗАМКНУТО" and "ВОРОТЫ_БЕЗ_СВИДЕТЕЛЬСТВ" in flags, f"{st}/{flags}")

        # 11. вороты с битой ссылкой
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tA", "outcome": "да"}},
            {"type": "пересмотр", "data": {"gates": {"a": "n99"}}},
        ])
        st, hist, flags, notes, gaps, ch = replay(read_ledger(p))
        check("битые вороты запрещают ЗАМКНУТО",
              st != "ЗАМКНУТО" and "ВОРОТЫ_БИТЫЕ" in flags, f"{st}/{flags}")

        # 12. версия гипотезы: старое испытание не весит для новой версии
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "h1", "ver": 1, "preds": {"t1": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "ver": 1, "preds": {"t1": "нет"}}},
            {"type": "испытание", "src": "s1", "data": {"test": "t1", "outcome": "да"}},
            {"type": "гипотеза", "data": {"id": "h1", "ver": 2, "preds": {"t1": "нет"}}},
        ])
        led = read_ledger(p)
        w = posterior(led)
        check("испытание к v1 перестало весить для v2, но весит для h2 (его версия цела)",
              w.get("h1", 0) > 0.9 and w.get("h2", 1) < 0.1, str(w))
        check("правка гипотезы = новая версия в журнале",
              set(collect_versions(led)["h1"]) == {1, 2})

        # 13. явная привязка hyp_ver к v2 весит для v2
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "h1", "ver": 1, "preds": {"t1": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "ver": 1, "preds": {"t1": "нет"}}},
            {"type": "испытание", "src": "s1", "data": {"test": "t1", "outcome": "да",
                                                        "hyp_ver": {"h1": 1, "h2": 1}}},
            {"type": "гипотеза", "data": {"id": "h1", "ver": 2, "preds": {"t1": "нет"}}},
            {"type": "испытание", "src": "s2", "data": {"test": "t1", "outcome": "нет",
                                                        "hyp_ver": {"h1": 2, "h2": 1}}},
        ])
        w = posterior(read_ledger(p))
        check("испытание с привязкой к v2 весит для v2", w.get("h1", 0) > 0.9, str(w))

        # 14. MISSING_OBSERVATION: голоса нет
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t": "нет"}}},
            {"type": "испытание", "src": "s", "data": {"test": "t", "outcome": "да",
                                                       "status": "MISSING_OBSERVATION"}},
        ])
        led = read_ledger(p)
        w = posterior(led)
        check("MISSING_OBSERVATION не голосует", w == {"hA": 0.5, "hB": 0.5}, str(w))
        check("MISSING_OBSERVATION фиксируется", "MISSING_OBSERVATION" in replay(led)[2])

        # 15. TEST_INCONCLUSIVE (неясно): голоса нет
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t": "нет"}}},
            {"type": "испытание", "src": "s", "data": {"test": "t", "outcome": "неясно"}},
        ])
        led = read_ledger(p)
        check("неясное испытание не голосует",
              posterior(led) == {"hA": 0.5, "hB": 0.5} and "TEST_INCONCLUSIVE" in replay(led)[2])

        # 16. TEST_NOT_EXECUTED: голоса нет
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t": "нет"}}},
            {"type": "испытание", "src": "s", "data": {"test": "t", "outcome": "да",
                                                       "status": "TEST_NOT_EXECUTED"}},
        ])
        led = read_ledger(p)
        check("неисполненное испытание не голосует",
              posterior(led) == {"hA": 0.5, "hB": 0.5} and "TEST_NOT_EXECUTED" in replay(led)[2])

        # 17. «неизвестно» в прогнозе гипотезы: не различает (свойство модели, не наблюдения)
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t": "неизвестно"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t": "да"}}},
            {"type": "испытание", "src": "s", "data": {"test": "t", "outcome": "да"}},
        ])
        w = posterior(read_ledger(p))
        check("неизвестный прогноз нейтрален для hA, честен для hB",
              abs(w.get("hA", 0) - 0.5 / 1.45) < 0.01, str(w))

        # 18. EIG-планировщик: исполненное исключено, рекомендуемое различает
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t1": "да", "t2": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t1": "нет", "t2": "нет"}}},
            {"type": "испытание", "src": "s1", "data": {"test": "t1", "outcome": "да"}},
        ])
        led = read_ledger(p)
        w = posterior(led)
        tab = eig_table(led, w)
        check("исполненный t1 исключён из плана", all(x["test"] != "t1" for x in tab))
        check("план рекомендует различающий t2", tab and tab[0]["test"] == "t2", str(tab))

        # 19. общая dep объединяет источники (W3): зависимость видна
        p = _demo(tmp, [
            {"type": "гипотеза", "data": {"id": "hA", "preds": {"t": "да"}}},
            {"type": "гипотеза", "data": {"id": "hB", "preds": {"t": "нет"}}},
            {"type": "испытание", "src": "s1", "data": {"test": "t", "outcome": "да", "deps": ["лаб-1"]}},
            {"type": "испытание", "src": "s2", "data": {"test": "t", "outcome": "да", "deps": ["лаб-1"]}},
        ])
        led = read_ledger(p)
        groups = dependency_groups(led)
        check("общая dep объединяет источники в группу",
              len(groups) == 1 and len(groups[0]["srcs"]) == 2, str(groups))

        # 20. граф происхождения: рёбра по типам
        p = _demo(tmp, [
            {"type": "наблюдение", "src": "мир", "data": {}},
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
            {"type": "испытание", "src": "s", "data": {"test": "tA", "outcome": "да",
                                                       "gaps_closed": ["g1"], "deps": ["n1"]}},
            {"type": "пересмотр", "data": {"gates": {"a": "n5"}}},
        ])
        g = build_graph(read_ledger(p))
        c = g["counts"]
        check("граф: цепь = n-1 рёбер", c.get("цепь") == 5, str(c))
        check("граф: проверяет-версию = по гипотезам", c.get("проверяет-версию") == 2, str(c))
        check("граф: закрывает + зависит-от", c.get("закрывает") == 1 and c.get("зависит-от") == 1, str(c))

        # 21. скаляры измеряются и в [0,1]
        p = _demo(tmp, [
            {"type": "наблюдение", "src": "мир", "data": {}},
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
            {"type": "испытание", "src": "s1", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "s2", "data": {"test": "tA", "outcome": "да",
                                                        "status": "MISSING_OBSERVATION"}},
        ])
        led = read_ledger(p)
        sc = measured_scalars(led, posterior(led), True)
        vals = [v["value"] for v in sc.values() if v["value"] is not None]
        check("скаляры в [0,1] и прослеживаемость=1",
              all(0 <= v <= 1 for v in vals) and sc["прослеживаемость"]["value"] == 1.0,
              str(sc))
        check("проверяемость = 1 из 2 испытаний", abs(sc["проверяемость"]["value"] - 0.5) < 0.01,
              str(sc["проверяемость"]))

        # 22. совместимость v1.0: пересмотр без воротов воспроизводится честно
        p = _demo(tmp, [
            {"type": "различение", "data": {"gaps": ["g1"]}},
            {"type": "гипотеза", "data": {"id": "h1", "preds": {"tA": "да"}}},
            {"type": "гипотеза", "data": {"id": "h2", "preds": {"tA": "нет"}}},
            {"type": "испытание", "src": "истA", "data": {"test": "tA", "outcome": "да", "gaps_closed": ["g1"]}},
            {"type": "испытание", "src": "истB", "data": {"test": "tA", "outcome": "да"}},
            {"type": "пересмотр", "data": {"note": "v1.0 без воротов"}},
        ])
        st, hist, flags, notes, gaps, ch = replay(read_ledger(p))
        check("v1.0-журнал воспроизводится без падения", ch[0])
        check("v1.0: замыкание честно задержано до воротов", st != "ЗАМКНУТО", st)

    print(f"\nитог: {'ВСЕ ИСПЫТАНИЯ ПРОЙДЕНЫ' if not fails else 'ОТКАЗ: ' + ', '.join(fails)}")
    return 1 if fails else 0


# ------------------------------------------------------------------- CLI ---
def main():
    ap = argparse.ArgumentParser(description="ПЕНТАДА v1.2 — конечный автомат знания")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--replay", metavar="LEDGER")
    ap.add_argument("--tick", metavar="LEDGER")
    ap.add_argument("--observe", metavar="URL")
    ap.add_argument("--emit", metavar="STATE_JSON")
    ap.add_argument("--graph", metavar="LEDGER")
    ap.add_argument("--graph-emit", metavar="GRAPH_JSON")
    ap.add_argument("--frozen", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())
    if args.frozen:
        snap = {"spec": "pentad-v1.2", "state": "ОКАМЕНЕЛОСТЬ",
                "note": "узел заморожен; автомат не пробуждается", "ts": now()}
        if args.emit:
            with open(args.emit, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=2)
                f.write("\n")
        print(json.dumps(snap, ensure_ascii=False))
        return
    if args.replay:
        led = read_ledger(args.replay)
        print(json.dumps({k: v for k, v in snapshot(led).items()
                          if k not in ("history_tail", "notes")}, ensure_ascii=False, indent=2))
        return
    if args.graph:
        g = build_graph(read_ledger(args.graph))
        if args.graph_emit:
            d = os.path.dirname(os.path.abspath(args.graph_emit))
            os.makedirs(d, exist_ok=True)
            with open(args.graph_emit, "w", encoding="utf-8") as f:
                json.dump(g, f, ensure_ascii=False, indent=2)
                f.write("\n")
        print(json.dumps(g["counts"], ensure_ascii=False))
        return
    if args.tick:
        sys.exit(tick(args.tick, args.observe or "https://api.github.com", args.emit))
    ap.print_help()


if __name__ == "__main__":
    main()
