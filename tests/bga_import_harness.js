// tests/test_bga_import.py から node で呼ぶ検証用スクリプト（web/bga_import.js）。
//
//   node tests/bga_import_harness.js '{"cmd": "roundtrip", "seeds": [1, 2], "conv": {...}}'
//
// roundtrip: ランダムに指した対局を、BGA の記録の形（playTile・playPartisan・cantPlay・終局の結果）に書き直し、
//            それを読み込んで元の棋譜（山札・指し手・得点）に戻るか。conv は書き直すときの読み方（向き・y 軸・点の番号）
// dump:      ランダムな1局（args.seed）の BGA の記録の形（画面の点検用）
// convert:   args.file の BGA の記録を読み込んだ結果（棋譜・名前の数・得点を確かめたか）、またはエラー文
"use strict";
const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const C = require(path.join(ROOT, "docs", "carcassonne_engine.js"));
const DATA = require(path.join(ROOT, "docs", "play_data.js"));
const B = require(path.join(ROOT, "web", "bga_import.js"));

const eng = new C.Engine(DATA.tables);
const conv = B.makeConverter(C, eng, DATA.tiles);
const args = JSON.parse(process.argv[2]);
const KIND = "CRF";
const rot = (s, k) => { const m = ((k % 4) + 4) % 4; return s.slice(4 - m) + s.slice(0, 4 - m); };
const edgesOf = g => [0, 1, 2, 3].map(s => KIND[eng.edge[g * 4 + s]]).join("");

// ランダムな1局を BGA の記録の形にする
function toBga(seed, cv, meepleProb) {
  const tiByName = {};
  DATA.tiles.forEach((t, i) => { tiByName[t.id] = i; });
  // 種別 → この書き方での ori=1 の辺。11・13 は cv.swap で左右を入れ替え、基準の向きは cv.base11 回
  const typeOf = {}, base = {};
  for (const [t, [names, pref]] of Object.entries(B.BGA_TYPES)) {
    const name = names.length > 1 && cv.swap ? names[1] : names[0];
    const ti = tiByName[name];
    typeOf[ti] = +t;
    base[t] = pref || rot(edgesOf(eng.vbase[ti]), cv.base11 || 0);
  }
  const firstId = {};
  let id = 1;
  B.BGA_TYPE_COUNTS.forEach((n, i) => { firstId[i + 1] = id; id += n; });
  const POS = {
    read1: ([r, c]) => r * 3 + c + 1,
    numpad: ([r, c]) => (2 - r) * 3 + c + 1,
    read0: ([r, c]) => r * 3 + c,
  };
  eng.rng.seed(seed);
  const deck = eng.shuffledDeck(seed), S = eng.newGame(deck);
  const pids = ["111", "222"], names = ["alice", "bob"], logs = [];
  let p = 0;
  const discards = n => { for (let i = 0; i < n; i++) logs.push({ data: [{ type: "cantPlay", args: { tile_id: String(firstId[typeOf[deck[p++]]]) } }] }); };
  discards(S.sc[C.SC_DISC]);
  const moves = [];
  while (!S.sc[C.SC_OVER]) {
    const legal = eng.legalMoves(S);
    let m = legal[eng.rng.randint(0, legal.length)];
    const [cell, g] = m;
    const ti = eng.gTi[g], t = typeOf[ti];
    const k = [0, 1, 2, 3].find(q => rot(base[t], q) === edgesOf(g));
    const ori = ((k * cv.dir) % 4 + 4) % 4 + 1;
    const turn = cv.dir * (ori - 1);
    // ミープル: 読み込み側（piecesAt で最初に合う断片）と同じになる点だけ使う。無ければ置かない
    let pos = null, piece = -1;
    if (m[2] >= 0 && eng.rng.random() < meepleProb) {
      for (let r = 0; r < 3 && pos === null; r++) for (let c = 0; c < 3 && pos === null; c++) {
        const ps = conv.piecesAt(g, r, c).filter(q => legal.some(mv => mv[0] === cell && mv[1] === g && mv[2] === q));
        if (ps[0] === m[2]) {
          let rc = [r, c];
          if (cv.turn) { const q = ((turn % 4) + 4) % 4; for (let i = 0; i < q; i++) rc = [2 - rc[1], rc[0]]; }  // 盤の点 → 絵の点（回す前）
          pos = POS[cv.grid](rc); piece = m[2];
        }
      }
    }
    m = [cell, g, piece];
    const [x, y] = C.xyOf(cell), who = S.sc[C.SC_PL];
    const ev = [{ type: "playTile", args: { player_id: pids[who], player_name: names[who], type: String(t), x: String(x), y: String(cv.ysign * y), ori: String(ori) } }];
    if (pos !== null) ev.push({ type: "playPartisan", args: { piece: "partisan", pos: String(pos) } });
    logs.push({ data: ev });
    const d0 = S.sc[C.SC_DISC];
    eng.applyMove(S, cell, g, piece);
    moves.push([x, y, eng.gVi[g], piece]);
    p++;
    discards(S.sc[C.SC_DISC] - d0);
  }
  const scores = [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]];
  logs.push({ data: [{ type: "gameStateChange", args: { name: "gameEnd", args: { result: pids.map((id, i) => ({ id, score: String(scores[i]) })) } } }] });
  return { bga: { status: 1, data: { logs } }, deck, moves, scores };
}

if (args.cmd === "roundtrip") {
  const out = [];
  for (const seed of args.seeds) {
    const g = toBga(seed, args.conv, args.meeple_prob ?? 0.6);
    let got;
    try { got = conv.convert(args.cut ? { status: 1, data: { logs: g.bga.data.logs.slice(0, args.cut) } } : g.bga); } catch (err) { out.push({ error: err.message }); continue; }
    out.push({
      same: JSON.stringify(got.rec.deck) === JSON.stringify(g.deck) && JSON.stringify(got.rec.moves) === JSON.stringify(g.moves),
      scores: got.rec.scores, want: g.scores, players: got.players, checked: got.checked,
      meeples: g.moves.filter(m => m[3] >= 0).length, record: got.rec, orig: g.moves,
    });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "dump") {
  console.log(JSON.stringify(toBga(args.seed, args.conv, 0.6).bga));
} else if (args.cmd === "convert") {
  try {
    const got = conv.convert(JSON.parse(fs.readFileSync(args.file, "utf8")));
    console.log(JSON.stringify({ rec: got.rec, players: got.players.length, checked: got.checked }));
  } catch (err) { console.log(JSON.stringify({ error: err.message })); }
}
