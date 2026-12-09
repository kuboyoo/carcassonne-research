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
// BGA の記録の中身（公開の説明が無いので、本物の終局した対局（2026-12-09、最終得点 88-90）で確かめた）:
//   playTile {player_id, player_name, type: 1〜24, x, y, ori: 1〜4} … タイルを置いた。y は下向き（こちらの北が y-1）、
//     ori は絵（ori=1）から時計回りに (ori-1) 回まわした向き
//   playPartisan {pos} … 直前のタイルにミープルを置いた。pos は盤の点ではなく、種別ごとに決まった「断片の番号」（POS_FEATURES）
//   cantPlay {tile_id: 1〜72} … 置けないタイルを捨てた
// POS_FEATURES に無い (種別, pos) は、同じ対局の中では同じ断片を指すとして候補を全部試し、
// 全部の手がルールどおりで最終得点も合うものを使う。
(function (root) {
  "use strict";

  // BGA のタイル種別 → data/tiles.json の id と、ori=1 の絵の辺 N,E,S,W（C 都市・R 道・F 草原）
  const BGA_TYPES = {
    1: ["city_bottom_road", "CCRC"], 2: ["city_bottom_road_shield", "CCRC"],
    3: ["city_diagonal_top_right", "CFFC"], 4: ["city_diagonal_top_right_shield", "CFFC"],
    5: ["city_diagonal_top_left_road", "CRRC"], 6: ["city_diagonal_top_left_shield_road", "CRRC"],
    7: ["city_narrow", "FCFC"], 8: ["city_narrow_shield", "FCFC"],
    9: ["city_top_right", "CFFC"], 10: ["city_left_right", "CFCF"],
    11: ["city_top", "CFFF"], 12: ["city_top_road_bend_left", "CFRR"], 13: ["city_top_road_bend_right", "CRRF"],
    14: ["city_top_crossroads", "CRRR"], 15: ["city_top_straight_road", "CRFR"],
    16: ["straight_road", "RFRF"], 17: ["bent_road", "FFRR"], 18: ["three_split_road", "FRRR"],
    19: ["crossroads", "RRRR"], 20: ["chapel", "FFFF"], 21: ["chapel_with_road", "FFRF"],
    22: ["full_city_with_shield", "CCCC"], 23: ["city_bottom_grass", "CCFC"], 24: ["city_bottom_grass_shield", "CCFC"],
  };
  // 捨てたタイル（cantPlay の tile_id 1〜72）の種別: 種別ごとの枚数の順に並んでいる
  const BGA_TYPE_COUNTS = [1, 2, 3, 2, 3, 2, 1, 2, 2, 3, 5, 3, 3, 3, 4, 8, 9, 4, 1, 4, 2, 1, 3, 1];
  function typeOfTileId(id) {
    let n = id;
    for (let t = 0; t < BGA_TYPE_COUNTS.length; t++) { n -= BGA_TYPE_COUNTS[t]; if (n <= 0) return t + 1; }
    return 0;
  }
  // 「種別:pos」→ 絵（ori=1）の上の断片。C/R + 接する辺（0北 1東 2南 3西）、F + 接する半辺（辺×2＋時計回りの前後）、M 修道院。
  // 本物の対局で確かめたものだけ。無いものは読むときに探す
  const POS_FEATURES = {
    "1:1": "R2", "2:2": "C013", "3:1": "C03", "4:1": "C03", "5:2": "C03", "6:2": "C03", "7:1": "C13",
    "10:1": "C0", "11:1": "C0", "11:2": "F234567", "12:2": "C0", "13:2": "C0", "15:2": "C0",
    "16:1": "R02", "16:4": "F1234", "17:1": "R23", "17:2": "F012347",
    "18:1": "R3", "18:3": "R2", "19:1": "R3", "20:1": "M", "21:1": "M", "21:2": "R2",
  };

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
    // 向き g のタイルの断片 i を、絵（turn 回まわす前）の上の名前で（POS_FEATURES と同じ書き方）
    function featureOf(g, i, turn) {
      const k = eng.pkind[g * P + i], back = s => (((s - turn) % 4) + 4) % 4;
      if (k === 3) return "M";
      if (k === 2) {
        const hs = [];
        for (let h = 0; h < 8; h++) if ((eng.phalves[g * P + i] >> h) & 1) hs.push(back(h >> 1) * 2 + (h & 1));
        return "F" + hs.sort((a, b) => a - b).join("");
      }
      const ss = [];
      for (let s = 0; s < 4; s++) if ((eng.psides[g * P + i] >> s) & 1) ss.push(back(s));
      return KIND[k] + ss.sort((a, b) => a - b).join("");
    }
    const tiOf = t => { const e = BGA_TYPES[t]; if (!e) throw fail("expansion"); return tiByName[e[0]]; };
    // 全部の手を並べる。POS_FEATURES に無い pos は候補を順に試す（戻って選び直す）。ルールに合わなければ Error
    function readGame(cm, finals) {
      const seat = {};
      cm.players.slice(0, 2).forEach((p, i) => { seat[p.id] = i; });
      const deck = cm.moves.map(m => tiOf(m.discard || m.type));
      if (deck.length !== C.NT - 1) throw fail("unfinished");
      const list = cm.moves.filter(m => !m.discard);  // 捨てたタイルはエンジンが引いたときに自分で捨てる（棋譜の手にはならない）
      let budget = 20000;  // 探しすぎない（手を並べる回数の上限）
      function run(i, S, known, moves) {
        if (i === list.length) {
          if (!S.sc[C.SC_OVER]) throw fail("unfinished");
          const scores = [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]];
          if (finals && (scores[0] !== finals[0] || scores[1] !== finals[1])) throw fail("score", 0, [finals, scores]);
          return { deck, moves, scores, known };
        }
        const m = list[i], k = i + 1;
        if (S.sc[C.SC_OVER]) throw fail("move", k);
        const ti = tiOf(m.type);
        if (S.sc[C.SC_CUR] !== ti) throw fail("move", k);
        if (seat[m.pid] !== S.sc[C.SC_PL]) throw fail("move", k);
        if (![m.x, m.y, m.ori].every(Number.isInteger) || m.ori < 1 || m.ori > 4) throw fail("move", k);
        const x = m.x, y = -m.y, cell = C.cellOf(x, y), turn = m.ori - 1;
        const want = rot(BGA_TYPES[m.type][1], turn);
        const legal = eng.legalMoves(S).filter(mv => mv[0] === cell);
        const tries = [];  // [g, piece, 新しく決めた「種別:pos」]
        for (let vi = 0; vi < eng.nvar[ti]; vi++) {
          const g = eng.vbase[ti] + vi;
          if (edgesOf(g) !== want || !legal.some(mv => mv[1] === g)) continue;
          if (m.pos === null || m.pos === undefined) { tries.push([g, -1, null]); continue; }
          if (!Number.isInteger(m.pos)) throw fail("move", k);
          const key = m.type + ":" + m.pos, name = known[key];
          for (let p = 0; p < eng.npc[g]; p++) {
            if (!legal.some(mv => mv[1] === g && mv[2] === p)) continue;
            const f = featureOf(g, p, turn);
            if (name) { if (f === name) tries.push([g, p, null]); continue; }
            // まだ決まっていない番号: 同じ種別の別の番号に決まった断片は除く
            if (Object.keys(known).some(q => q.split(":")[0] === String(m.type) && known[q] === f)) continue;
            tries.push([g, p, [key, f]]);
          }
        }
        if (!tries.length) throw fail("move", k);
        let err = null;
        for (const [g, piece, add] of tries) {
          if (--budget < 0) throw err || fail("move", k);
          try {
            const S2 = tries.length > 1 ? C.copyState(S) : S;
            eng.applyMove(S2, cell, g, piece);
            const known2 = add ? Object.assign({}, known, { [add[0]]: add[1] }) : known;
            return run(i + 1, S2, known2, moves.concat([[x, y, eng.gVi[g], piece]]));
          } catch (e) { if (!err || (e.code === "move" && err.code === "move" && e.ply > err.ply)) err = e; }
        }
        throw err;
      }
      return run(0, eng.newGame(deck), Object.assign({}, POS_FEATURES), []);
    }
    // 短い形 → {rec, players, checked}。players は [{seat, name}]（選ぶときだけ使う。棋譜には入れない）
    function convert(json) {
      const cm = compactOf(json);
      if (cm.players.length !== 2) throw fail(cm.players.length > 2 ? "players" : "format");
      const finals = cm.players.map(p => cm.final[p.id]);
      const haveFinal = finals.every(Number.isInteger);
      const hit = readGame(cm, haveFinal ? finals : null);
      const rec = {
        v: 1, deck: hit.deck, moves: hit.moves, human_seat: 0, level: "strong", ai: null, coach: false, hints: 0, undos: 0,
        scores: hit.scores, bga: true, ai_vs_ai: true,
      };
      return { rec, players: cm.players.slice(0, 2).map((p, i) => ({ seat: i, name: p.name })), checked: haveFinal };
    }
    return { convert, readGame, featureOf };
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

  const api = { BGA_TYPES, BGA_TYPE_COUNTS, POS_FEATURES, typeOfTileId, compactOf, makeConverter, compactToHash, compactFromHash };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.BgaImport = api;
})(typeof self !== "undefined" ? self : this);
