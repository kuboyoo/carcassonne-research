// Board Game Arena（BGA）のカルカソンヌの「終局した」対局の記録を、対戦ページの棋譜（play_local.js の gameRecord の形）に直す。
// ブラウザ（docs/play.html）と Node（tests/bga_import_harness.js）で共用。説明は docs/BGA_IMPORT.md。
//
// 受け付けるもの:
//   - BGA のリプレイの記録（/archive/archive/logs.html の答え {status, data: {logs: [...]}}、またはその data・logs だけ）
//   - それを包んだ形 {table, info, log: {...}}（ほかの道具が書き出す形）
//   - 拡張（extension/bga/）が作る短い形 {v: "bga1", moves: [...], players: [...], final: [...]}
// 守ること（2026-12 satou・カンニング対策）:
//   - 終局まで指した対局だけ開く（置いたタイルと捨てたタイルで71枚、エンジンでも終局）。途中の局面は開かない
//   - 基本セットの24種だけ・2人だけ。BGA の最終得点と、こちらで数え直した得点が合わないとき（拡張・草原の古いルールなど）は開かない
//   - 名前は棋譜に入れない（どちらが自分かを選ぶときだけ画面に出す）
//
// BGA の記録の中身（公開の説明が無いので、BGA の画面の作りと公開の道具の振る舞いから分かったこと）:
//   playTile {player_id, player_name, type: 1〜24, x, y, ori: 1〜4} … タイルを置いた
//   playPartisan {pos} … 直前のタイルにミープルを置いた（pos はタイルの上の 3×3 の点）
//   cantPlay {tile_id: 1〜72} … 置けないタイルを捨てた
// 向き（ori）の回る向き・y 軸の向き・pos の番号の振り方・種別 11 と 13 の左右は説明が無いので、
// あり得る読み方を全部試し、全部の手がルールどおりで最終得点も合う読み方だけを使う（下の CONVENTIONS）。
(function (root) {
  "use strict";

  // BGA のタイル種別 → data/tiles.json の id（[候補…]）と、ori=1 の絵の辺 N,E,S,W（C 都市・R 道・F 草原）
  // 種別 11 と 13（都市の端＋曲がった道）は左右どちらかの説明が無いので両方を候補にする
  const BGA_TYPES = {
    1: [["city_bottom_road"], "CCRC"], 2: [["city_bottom_road_shield"], "CCRC"],
    3: [["city_diagonal_top_right"], "CFFC"], 4: [["city_diagonal_top_right_shield"], "CFFC"],
    5: [["city_diagonal_top_left_road"], "CRRC"], 6: [["city_diagonal_top_left_shield_road"], "CRRC"],
    7: [["city_narrow"], "FCFC"], 8: [["city_narrow_shield"], "FCFC"],
    9: [["city_top_right"], "CFFC"], 10: [["city_left_right"], "CFCF"],
    11: [["city_top_road_bend_left", "city_top_road_bend_right"], null], 12: [["city_top"], "CFFF"],
    13: [["city_top_road_bend_right", "city_top_road_bend_left"], null],
    14: [["city_top_crossroads"], "CRRR"], 15: [["city_top_straight_road"], "CRFR"],
    16: [["straight_road"], "RFRF"], 17: [["bent_road"], "FFRR"], 18: [["three_split_road"], "FRRR"],
    19: [["crossroads"], "RRRR"], 20: [["chapel"], "FFFF"], 21: [["chapel_with_road"], "FFRF"],
    22: [["full_city_with_shield"], "CCCC"], 23: [["city_bottom_grass"], "CCFC"], 24: [["city_bottom_grass_shield"], "CCFC"],
  };
  // 捨てたタイル（cantPlay の tile_id 1〜72）の種別: 種別ごとの枚数の順に並んでいる
  const BGA_TYPE_COUNTS = [1, 2, 3, 2, 3, 2, 1, 2, 2, 3, 3, 5, 3, 3, 4, 8, 9, 4, 1, 4, 2, 1, 3, 1];
  function typeOfTileId(id) {
    let n = id;
    for (let t = 0; t < BGA_TYPE_COUNTS.length; t++) { n -= BGA_TYPE_COUNTS[t]; if (n <= 0) return t + 1; }
    return 0;
  }
  // pos（3×3 の点）→ [行, 列]（行 0 が上・列 0 が左）。読み方の候補
  const POS_GRIDS = {
    read1: p => (p >= 1 && p <= 9 ? [Math.floor((p - 1) / 3), (p - 1) % 3] : null),  // 1 2 3 / 4 5 6 / 7 8 9
    numpad: p => (p >= 1 && p <= 9 ? [2 - Math.floor((p - 1) / 3), (p - 1) % 3] : null),  // 7 8 9 / 4 5 6 / 1 2 3
    read0: p => (p >= 0 && p <= 8 ? [Math.floor(p / 3), p % 3] : null),  // 0 1 2 / 3 4 5 / 6 7 8
  };
  const CONVENTIONS = [];
  for (const ysign of [-1, 1]) for (const dir of [1, -1]) for (const swap of [false, true])
    for (const grid of Object.keys(POS_GRIDS)) for (const turn of [false, true]) CONVENTIONS.push({ ysign, dir, swap, grid, turn });

  const KIND = "CRF";
  // 読めなかった理由。文は画面（play.html の BGA_ERR）が言語ごとに出す。code: format（記録の形が違う）・players（2人でない）・
  // expansion（拡張のタイル）・unfinished（終局していない）・score（最終得点が合わない。detail は [BGA, こちら]）・move（ply 手目が読めない）
  function fail(code, ply, detail) { const e = new Error("bga:" + code + (ply ? ":" + ply : "")); e.code = code; e.ply = ply || 0; e.detail = detail || null; return e; }
  const num = v => (v === null || v === undefined || v === "" ? NaN : Number(v));
  const int = v => { const n = num(v); return Number.isInteger(n) ? n : NaN; };

  // ---- BGA の記録 → 短い形 {moves: [{type, x, y, ori, pid, pos}|{discard: type}], players: [{id, name}], final: {id: 点}} ----
  function eventsOf(json) {
    let logs = json;
    if (logs && logs.log) logs = logs.log;  // {table, info, log}
    if (logs && logs.data && !Array.isArray(logs.data)) logs = logs.data;  // {status, data: {logs}}
    if (logs && Array.isArray(logs.logs)) logs = logs.logs;
    if (!Array.isArray(logs)) throw fail("format");
    const out = [];
    for (const line of logs) {
      if (line && Array.isArray(line.data)) out.push(...line.data);
      else if (line && typeof line.type === "string") out.push(line);
    }
    return out;
  }
  function compactOf(json) {
    if (json && json.v === "bga1") return json;
    const ev = eventsOf(json), moves = [], players = [], final = {};
    const seen = new Set();
    for (const e of ev) {
      const a = e && e.args;
      if (!a) continue;
      if (e.type === "playTile") {
        const pid = String(a.player_id ?? "");
        if (pid && !seen.has(pid)) { seen.add(pid); players.push({ id: pid, name: String(a.player_name ?? "") }); }
        moves.push({ type: int(a.type), x: int(a.x), y: int(a.y), ori: int(a.ori), pid, pos: null });
      } else if (e.type === "playPartisan") {
        if (!moves.length || moves[moves.length - 1].discard) throw fail("format");
        moves[moves.length - 1].pos = int(a.pos);
      } else if (e.type === "cantPlay") {
        moves.push({ discard: typeOfTileId(int(a.tile_id ?? a.id)) });
      }
      // 終局の結果（gameStateChange の args.args.result、[{id|player, score}]）
      const res = a.args && Array.isArray(a.args.result) ? a.args.result : Array.isArray(a.result) ? a.result : null;
      if (e.type === "gameStateChange" && res) {
        for (const p of res) { const id = String(p.player ?? p.id ?? ""), s = int(p.score); if (id && Number.isInteger(s)) final[id] = s; }
      }
    }
    return { v: "bga1", moves, players, final };
  }

  // ---- 短い形 → 棋譜（エンジンでルールどおりか確かめる） ----
  function makeConverter(C, eng, tiles) {
    const tiByName = {};
    tiles.forEach((t, i) => { tiByName[t.id] = i; });
    const P = eng.P;
    const rot = (s, k) => { const m = ((k % 4) + 4) % 4; return s.slice(4 - m) + s.slice(0, 4 - m); };  // 時計回りに k 回
    const edgesOf = g => [0, 1, 2, 3].map(s => KIND[eng.edge[g * 4 + s]]).join("");
    // 向き g のタイルの 3×3 の点 (r, c) にある断片の候補（盤の向き。行0が北）
    function piecesAt(g, r, c) {
      const sp = s => eng.sidepc[g * 4 + s], hp = h => eng.halfpc[g * 8 + h];
      if (r === 1 && c === 1) {
        if (eng.mpiece[g] >= 0) return [eng.mpiece[g]];
        const out = [];
        for (let i = 0; i < eng.npc[g]; i++) {
          const k = eng.pkind[g * P + i], sides = eng.psides[g * P + i], n = ((sides & 1) + ((sides >> 1) & 1) + ((sides >> 2) & 1) + ((sides >> 3) & 1));
          if (k === 0 && (n >= 3 || sides === 5 || sides === 10)) out.push(i);
          if (k === 1 && (sides === 5 || sides === 10)) out.push(i);
        }
        if (!out.length) for (let i = 0; i < eng.npc[g]; i++) if (eng.pkind[g * P + i] === 0) out.push(i);
        return out;
      }
      const side = r === 0 && c === 1 ? 0 : r === 1 && c === 2 ? 1 : r === 2 && c === 1 ? 2 : r === 1 && c === 0 ? 3 : -1;
      if (side >= 0) return sp(side) >= 0 ? [sp(side)] : hp(side * 2) >= 0 ? [hp(side * 2)] : [];
      // 角: 接する2つの半辺の草原、無ければ（都市の角）接する辺の都市
      const [h1, h2, s1, s2] = r === 0 ? (c === 0 ? [0, 7, 0, 3] : [1, 2, 0, 1]) : (c === 2 ? [3, 4, 1, 2] : [5, 6, 2, 3]);
      const out = [];
      for (const h of [h1, h2]) if (hp(h) >= 0 && !out.includes(hp(h))) out.push(hp(h));
      if (!out.length) for (const s of [s1, s2]) if (sp(s) >= 0 && !out.includes(sp(s))) out.push(sp(s));
      return out;
    }
    // 1つの読み方で全部の手を並べる。ルールに合わない手があれば Error
    function tryConvention(cm, cv, finals) {
      const seat = {};
      cm.players.slice(0, 2).forEach((p, i) => { seat[p.id] = i; });
      const tiOf = t => { const e = BGA_TYPES[t]; if (!e) throw fail("expansion"); const names = cv.swap && e[0].length > 1 ? [e[0][1], e[0][0]] : e[0]; return tiByName[names[0]]; };
      const deck = cm.moves.map(m => tiOf(m.discard || m.type));
      if (deck.length !== C.NT - 1) throw fail("unfinished");
      const list = cm.moves.filter(m => !m.discard);  // 捨てたタイルはエンジンが引いたときに自分で捨てる（棋譜の手にはならない）
      // i 手目から終局まで並べる。種別ごとの「ori=1 の辺」がまだ決まらず向きが分かれるときは、両方を試す（戻って選び直す）
      function run(i, S, base, moves) {
        if (i === list.length) {
          if (!S.sc[C.SC_OVER]) throw fail("unfinished");
          const scores = [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]];
          if (finals && (scores[0] !== finals[0] || scores[1] !== finals[1])) throw fail("score", 0, [finals, scores]);
          return { deck, moves, scores };
        }
        const m = list[i], k = i + 1;
        if (S.sc[C.SC_OVER]) throw fail("move", k);
        const ti = tiOf(m.type);
        if (S.sc[C.SC_CUR] !== ti) throw fail("move", k);
        if (seat[m.pid] !== S.sc[C.SC_PL]) throw fail("move", k);
        if (![m.x, m.y, m.ori].every(Number.isInteger) || m.ori < 1 || m.ori > 4) throw fail("move", k);
        const x = m.x, y = cv.ysign * m.y, cell = C.cellOf(x, y);
        const legal = eng.legalMoves(S).filter(mv => mv[0] === cell);
        const vars = [];
        for (let vi = 0; vi < eng.nvar[ti]; vi++) vars.push(eng.vbase[ti] + vi);
        let cands = base[m.type];
        if (!cands) {
          cands = [0, 1, 2, 3].map(o => rot(edgesOf(vars[0]), o)).filter((e, j, a) => a.indexOf(e) === j);
          const pref = BGA_TYPES[m.type][1];  // 絵（ori=1）の向きを先に試す
          if (pref) cands = [pref, ...cands.filter(e => e !== pref)];
        }
        const turn = cv.dir * (m.ori - 1);
        const gOf = e => { const want = rot(e, turn); return vars.find(g => edgesOf(g) === want && legal.some(mv => mv[1] === g)); };
        const ok = cands.filter(e => gOf(e) !== undefined);
        if (!ok.length) throw fail("move", k);
        const groups = [];  // 同じ向きになる基準ごとにまとめる
        for (const e of ok) { const g = gOf(e), grp = groups.find(q => q.g === g); if (grp) grp.es.push(e); else groups.push({ g, es: [e] }); }
        let err = null;
        for (const { g, es } of groups) {
          let piece = -1;
          try {
            if (m.pos !== null && m.pos !== undefined && !Number.isNaN(m.pos)) {
              let rc = POS_GRIDS[cv.grid](m.pos);
              if (!rc) throw fail("move", k);
              if (cv.turn) {  // 点の番号がタイルの絵（ori=1）に付いているなら、タイルと一緒に回す
                const q = ((turn % 4) + 4) % 4;
                for (let j = 0; j < q; j++) rc = [rc[1], 2 - rc[0]];
              }
              const ps = piecesAt(g, rc[0], rc[1]).filter(p => legal.some(mv => mv[1] === g && mv[2] === p));
              if (!ps.length) throw fail("move", k);
              piece = ps[0];
            }
            const S2 = groups.length > 1 ? C.copyState(S) : S;
            eng.applyMove(S2, cell, g, piece);
            return run(i + 1, S2, Object.assign({}, base, { [m.type]: es }), moves.concat([[x, y, eng.gVi[g], piece]]));
          } catch (e) { err = err || e; }
        }
        throw err;
      }
      return run(0, eng.newGame(deck), {}, []);
    }
    // 短い形 → {rec, players, checked}。players は [{seat, name}]（選ぶときだけ使う。棋譜には入れない）
    function convert(json) {
      const cm = compactOf(json);
      if (cm.players.length !== 2) throw fail(cm.players.length > 2 ? "players" : "format");
      const finals = cm.players.map(p => cm.final[p.id]);
      const haveFinal = finals.every(Number.isInteger);
      const errs = [];
      let hit = null;
      for (const cv of CONVENTIONS) {
        try { hit = tryConvention(cm, cv, haveFinal ? finals : null); break; } catch (err) { errs.push(err); }
      }
      // 読めなかった理由: 対局そのものの理由（終局していない・拡張）→ 得点が合わない → ルールに合わない手、の順に伝える
      const firstErr = errs.find(e => e.code === "unfinished" || e.code === "expansion") || errs.find(e => e.code === "score") || errs.slice().sort((a, b) => b.ply - a.ply)[0];
      if (!hit) throw firstErr || fail("format");
      const rec = {
        v: 1, deck: hit.deck, moves: hit.moves, human_seat: 0, level: "strong", ai: null, coach: false, hints: 0, undos: 0,
        scores: hit.scores, bga: true, ai_vs_ai: true,
      };
      return { rec, players: cm.players.slice(0, 2).map((p, i) => ({ seat: i, name: p.name })), checked: haveFinal };
    }
    return { convert, tryConvention, piecesAt };
  }

  // 拡張・ファイルの読み込みで共通: 短い形を URL の # に入れる（base64url）
  function compactToHash(cm) {
    const bytes = new TextEncoder().encode(JSON.stringify(cm));
    let bin = ""; for (const b of bytes) bin += String.fromCharCode(b);
    return "bga=" + btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function compactFromHash(s) {
    const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/"));
    return JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, c => c.charCodeAt(0))));
  }

  const api = { BGA_TYPES, BGA_TYPE_COUNTS, CONVENTIONS, typeOfTileId, compactOf, makeConverter, compactToHash, compactFromHash };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.BgaImport = api;
})(typeof self !== "undefined" ? self : this);
