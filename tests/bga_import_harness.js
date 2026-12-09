// tests/test_bga_import.py から node で呼ぶ検証用スクリプト（web/bga_import.js）。
//
//   node tests/bga_import_harness.js '{"cmd": "roundtrip", "seeds": [1, 2]}'
//
// roundtrip: ランダムに指した対局を、BGA の記録の形（playTile・playPartisan・cantPlay・終局の結果）に書き直し、
//            それを読み込んで元の棋譜（山札・指し手・得点）に戻るか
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

// ランダムな1局を BGA の記録の形にする（向き・y 軸・pos の番号は本物の BGA と同じ書き方）
function toBga(seed, meepleProb) {
  const tiByName = {};
  DATA.tiles.forEach((t, i) => { tiByName[t.id] = i; });
  const typeOf = {};
  for (const [t, [name]] of Object.entries(B.BGA_TYPES)) typeOf[tiByName[name]] = +t;
  const firstId = {};
  let id = 1;
  B.BGA_TYPE_COUNTS.forEach((n, i) => { firstId[i + 1] = id; id += n; });
  // 断片 → pos。POS_FEATURES に無い断片には、種別ごとに 5 から順に番号を付ける（読む側は探して当てる）
  const posOf = {};
  for (const [key, f] of Object.entries(B.POS_FEATURES)) { const [t, pos] = key.split(":"); posOf[t + ":" + f] = +pos; }
  const nextPos = {};
  const posFor = (t, f) => { const k = t + ":" + f; if (!(k in posOf)) { nextPos[t] = (nextPos[t] || 4) + 1; posOf[k] = nextPos[t]; } return posOf[k]; };
  eng.rng.seed(seed);
  const deck = eng.shuffledDeck(seed), S = eng.newGame(deck);
  const pids = ["111", "222"], names = ["alice", "bob"], logs = [];
  let p = 0;
  const discards = n => { for (let i = 0; i < n; i++) logs.push({ data: [{ type: "cantPlay", args: { tile_id: String(firstId[typeOf[deck[p++]]]) } }] }); };
  discards(S.sc[C.SC_DISC]);
  const moves = [], guessed = [];
  while (!S.sc[C.SC_OVER]) {
    const legal = eng.legalMoves(S);
    let m = legal[eng.rng.randint(0, legal.length)];
    const [cell, g] = m;
    const ti = eng.gTi[g], t = typeOf[ti];
    const turn = [0, 1, 2, 3].find(q => rot(B.BGA_TYPES[t][1], q) === edgesOf(g));
    const ori = turn + 1;
    let pos = null, piece = -1;
    if (m[2] >= 0 && eng.rng.random() < meepleProb) { piece = m[2]; pos = posFor(t, conv.featureOf(g, piece, turn)); }
    m = [cell, g, piece];
    const [x, y] = C.xyOf(cell), who = S.sc[C.SC_PL];
    const ev = [{ type: "playTile", args: { player_id: pids[who], player_name: names[who], type: String(t), x: String(x), y: String(-y), ori: String(ori) } }];
    if (pos !== null) ev.push({ type: "playPartisan", args: { piece: "partisan", pos: String(pos) } });
    logs.push({ data: ev });
    const d0 = S.sc[C.SC_DISC];
    eng.applyMove(S, cell, g, piece);
    moves.push([x, y, eng.gVi[g], piece]);
    guessed.push(pos !== null && pos >= 5);
    p++;
    discards(S.sc[C.SC_DISC] - d0);
  }
  const scores = [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]];
  logs.push({ data: [{ type: "gameStateChange", args: { name: "gameEnd", args: { result: pids.map((id, i) => ({ id, score: String(scores[i]) })) } } }] });
  return { bga: { status: 1, data: { logs } }, deck, moves, scores, guessed };
}

if (args.cmd === "roundtrip") {
  const out = [];
  for (const seed of args.seeds) {
    const g = toBga(seed, args.meeple_prob ?? 0.6);
    let got;
    try { got = conv.convert(args.cut ? { status: 1, data: { logs: g.bga.data.logs.slice(0, args.cut) } } : g.bga); } catch (err) { out.push({ error: err.message }); continue; }
    out.push({
      same: JSON.stringify(got.rec.deck) === JSON.stringify(g.deck) && JSON.stringify(got.rec.moves) === JSON.stringify(g.moves),
      scores: got.rec.scores, want: g.scores, players: got.players, checked: got.checked,
      // 番号の表（POS_FEATURES）にある断片の手は元と同じか（表に無い番号は探して当てるので、得点が同じ別の断片になることがある）
      same_known: JSON.stringify(got.rec.moves.map((m, i) => (g.guessed[i] ? m.slice(0, 3) : m))) === JSON.stringify(g.moves.map((m, i) => (g.guessed[i] ? m.slice(0, 3) : m))),
      guessed: g.guessed.filter(Boolean).length,
      meeples: g.moves.filter(m => m[3] >= 0).length, record: got.rec, orig: g.moves,
    });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "dump") {
  console.log(JSON.stringify(toBga(args.seed, 0.6).bga));
} else if (args.cmd === "convert") {
  try {
    const got = conv.convert(JSON.parse(fs.readFileSync(args.file, "utf8")));
    console.log(JSON.stringify({ rec: got.rec, players: got.players.length, checked: got.checked }));
  } catch (err) { console.log(JSON.stringify({ error: err.message })); }
}
